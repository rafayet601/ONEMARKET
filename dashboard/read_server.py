"""Bounded, one-request connections for the local SIM replay API."""
from concurrent.futures import ThreadPoolExecutor
from http.server import HTTPServer as _HTTPServer
from io import BufferedReader, RawIOBase
import socket
from threading import Event, Lock
from time import monotonic_ns


MAX_READERS = 4
DEADLINE_SECONDS = 3
_SECOND = 1_000_000_000


class _Deadline(Exception):
    # BaseHTTPRequestHandler consumes socket.timeout. Keep the deadline visible
    # to the server so that even a partially received request is counted.
    pass


class _Connection(RawIOBase):
    """Adapt the handler's buffered reads and unbuffered sends to one deadline.

    A socket timeout by itself restarts on every recv, even inside readline.
    The server owns the socket and closes it after the handler closes its files.
    """
    def __init__(self, peer, deadline):
        self._peer, self._deadline = peer, deadline
        self._idle = None

    def settimeout(self, timeout):
        self._idle = timeout

    def readable(self):
        return True

    def makefile(self, mode, buffering):
        if mode != "rb" or buffering != -1:
            raise ValueError("Expected the replay handler's buffered request reader.")
        return BufferedReader(self)

    def remaining_ns(self):
        remaining = self._deadline - monotonic_ns()
        if remaining <= 0:
            raise _Deadline()
        return remaining

    def _io(self, operation, data):
        timeout = self.remaining_ns() / _SECOND
        self._peer.settimeout(timeout if self._idle is None else min(timeout, self._idle))
        try:
            result = operation(data)
        except socket.timeout:
            raise _Deadline() from None
        self.remaining_ns()
        return result

    def readinto(self, buffer):
        count = self._io(self._peer.recv_into, buffer)
        if not count:
            # The standard header parser treats EOF like a blank line. Do not
            # authorize a request whose terminating line was never received.
            raise ConnectionAbortedError()
        return count

    def sendall(self, data):
        self._io(self._peer.sendall, data)


def check_deadline(connection):
    """Buffered HTTP parsing can complete after the last successful recv."""
    if isinstance(connection, _Connection):
        connection.remaining_ns()


class HTTPServer(_HTTPServer):
    """Run bounded requests against a shared recording and admission policy."""

    def __init__(self, server_address, RequestHandlerClass, bind_and_activate=True):
        # TCPServer can call server_close during construction on a bind failure.
        self._lock = Lock()
        self._active = set()
        self._stopping = self._serving = False
        self._counts = dict(admitted=0, refused=0, peak=0, completed=0, timed_out=0,
                            disconnected=0, interrupted=0, errors=0)
        self._pool = ThreadPoolExecutor(max_workers=MAX_READERS, thread_name_prefix="sim-reader")
        super().__init__(server_address, RequestHandlerClass, bind_and_activate)
        # submit() can enqueue a job before the OS refuses to start a thread.
        # Reserve all workers before accepting peers, so repeated start failures
        # cannot retain arbitrarily many closed sockets in the executor queue.
        gate = Event()
        try:
            try:
                ready = [self._pool.submit(gate.wait) for _ in range(MAX_READERS)]
            finally:
                gate.set()
            for worker in ready:
                worker.result()
        except BaseException:
            self.server_close()
            raise

    def stats(self):
        """Connection counts only. A completed exchange can include an HTTP refusal."""
        with self._lock:
            return dict(self._counts, active=len(self._active))

    def _retire(self, peer, outcome):
        # Called under the admission lock, including failed submissions.
        try:
            self.shutdown_request(peer)
        except OSError:
            outcome = "errors"
        finally:
            self._active.remove(peer)
            self._counts[outcome] += 1

    def process_request(self, request, client_address):
        with self._lock:
            # The executor's own work queue has no capacity limit.
            if self._stopping or len(self._active) >= MAX_READERS:
                self._counts["refused"] += 1
                self.shutdown_request(request)
                return
            deadline = monotonic_ns() + int(DEADLINE_SECONDS * _SECOND)
            self._active.add(request)
            self._counts["admitted"] += 1
            self._counts["peak"] = max(self._counts["peak"], len(self._active))
            try:
                self._pool.submit(self._dispatch, request, client_address, deadline)
            except BaseException as error:
                self._retire(request, "errors")
                if not isinstance(error, Exception):
                    raise

    def _dispatch(self, peer, address, deadline):
        with self._lock:
            # Starting an executor thread can fail after queuing its work.
            if peer not in self._active:
                return
            if self._stopping:
                self._retire(peer, "interrupted")
                return
        outcome = "errors"
        try:
            with _Connection(peer, deadline) as connection:
                self.finish_request(connection, address)
            outcome = "completed"
        except _Deadline:
            outcome = "timed_out"
        except ConnectionError:
            outcome = "disconnected"
        except Exception:
            # Do not expose private request contents through exception logs.
            pass
        finally:
            with self._lock:
                if self._stopping and outcome == "disconnected":
                    outcome = "interrupted"
                self._retire(peer, outcome)

    def serve_forever(self, poll_interval=0.5):
        with self._lock:
            if self._stopping:
                return
            self._serving = True
        try:
            super().serve_forever(poll_interval)
        finally:
            with self._lock:
                self._serving = False

    def shutdown(self):
        with self._lock:
            self._stopping = True
            serving = self._serving
            for peer in self._active:
                try:
                    peer.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
        # A live serve_forever must be stopped from a different thread.
        # An unbound test server has no serving loop to signal.
        if serving:
            super().shutdown()
        self._pool.shutdown(wait=True)

    def server_close(self):
        self.shutdown()
        super().server_close()
