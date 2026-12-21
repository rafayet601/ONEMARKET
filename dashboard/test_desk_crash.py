"""Kill only a private test desk at a known publication boundary, then recover it."""
from contextlib import suppress
from hashlib import sha256
import os
from pathlib import Path
import select
import signal
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

if __package__:
    from . import practice
    from .storage import Store
    from .test_practice import market, ticket
else:
    import practice
    from storage import Store
    from test_practice import market, ticket


def buy(state):
    # Exactly one execution for 350 and a live remainder of 10.
    return ticket(state, "partial", price_ticks=1005, qty_units=360)


def halt(state):
    return dict(action="HALT", head=state["head"])


def amend(state):
    return ticket(state, "reprice", action="AMEND", side="BUY", target_order=17, qty_units=20)


def _child(root, operation, boundary):
    spawn = subprocess.Popen

    def with_exit_pipe(command, **kwargs):
        # Keep the child's stderr pipe open until sessionctl has handled EOF
        # and reaped its private workers. The parent waits for this EOF too.
        if command[-1] == "--stream":
            kwargs["stderr"] = sys.stderr
        return spawn(command, **kwargs)

    def pause_at(point):
        if point == boundary:
            os.write(1, b"!")
            os.read(0, 1)
            raise AssertionError("test desk continued past crash boundary")

    with patch.object(subprocess, "Popen", with_exit_pipe), Store(root) as store, \
            practice.Practice(market(), streaming=True, store=store) as desk:
        state = desk.start()
        request = buy(state)
        if operation == "halt":
            request = halt(desk.order(request))
        elif operation == "amend":
            request = amend(desk.order(request))
        worker = desk._worker
        persist, run = desk._persist, desk._run

        def save(folder, session_id, sequence, head, last, pending):
            persist(folder, session_id, sequence, head, last, pending)
            pause_at("intent" if pending is not None else "confirmed")

        def submit(*args):
            result = run(*args)
            if worker is None or worker is not desk._worker:
                raise AssertionError("unexpected fallback outside the SIM stream")
            pause_at("appended")
            return result

        with patch.object(desk, "_persist", save), patch.object(desk, "_run", submit):
            desk.order(request)
        raise AssertionError("missing publication boundary")


def crash(root, operation, boundary):
    cmd = [sys.executable, "-B", str(Path(__file__).resolve()), "--desk-child", str(root), operation, boundary]
    with subprocess.Popen(cmd, cwd=practice.ROOT, env={"ONEMARKET_ENV": "SIM"}, start_new_session=True,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as child:
        try:
            if not select.select([child.stdout], [], [], 30)[0]:
                raise TimeoutError("test desk did not reach the requested boundary")
            marker = os.read(child.stdout.fileno(), 1)
            if marker == b"!":
                child.kill()
            rest, err = child.communicate(timeout=20)
        except BaseException:
            # A failed assertion or timeout must not leak a test controller.
            with suppress(ProcessLookupError):
                os.killpg(child.pid, signal.SIGKILL)
            child.communicate(timeout=5)
            raise
        if marker != b"!" or rest or child.returncode != -signal.SIGKILL:
            raise AssertionError(f"desk did not die at {boundary}: {err.decode(errors='replace')}")


class DeskCrash(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, ONEMARKET_ENV="SIM")
        env.start()
        self.addCleanup(env.stop)

    def check_pointer(self, root, sequence, head, last, pending):
        # Inspect the external receipt directly, independently of reopen().
        pointer = practice._decode((root / "session.json").read_bytes())
        data = pointer["data"]
        self.assertEqual(sha256(practice._encode(data)).hexdigest(), pointer["sha256"])
        self.assertEqual((data["sequence"], data["head"]), (sequence, head))
        self.assertEqual((data["last"], data["pending"]), (last, pending))
        return data

    def check_archive(self, folder, records):
        archive = folder / "archive"
        observed = {f.name: f.read_bytes() for f in archive.iterdir()}
        expected = {f"{n:08d}.json": practice._encode(r) for n, r in enumerate(records, 1)}
        self.assertEqual(observed, expected)

    def exercise(self, operation, boundary):
        # Independent no-crash file-mode reference, including canonical records.
        with practice.Practice(market()) as reference:
            state = reference.start()
            prior = None
            if operation in ("halt", "amend"):
                prior = buy(state)
                state = reference.order(prior)
            request = {"buy": buy, "halt": halt, "amend": amend}[operation](state)
            final = reference.order(request)
            records = reference._records
        self.assertEqual(len(final["trades"]), 1)
        self.assertEqual(final["trades"][0]["qty_units"], 350)
        expected_hold = {"buy": 10050, "halt": 0, "amend": 20000}[operation]
        if operation == "amend":
            self.assertEqual(final["orders"][0]["replaces"], 17)
            self.assertEqual(final["orders"][1]["replaced_by"], 19)
        self.assertEqual(final["account"], dict(cash_minor=2148250, held_minor=expected_hold,
                                                shares=[450, 100, 100, 100, 100], reserved=[0]*5))

        with tempfile.TemporaryDirectory(prefix="desk-crash-") as tmp:
            root = Path(tmp).resolve() / "desk"
            crash(root, operation, boundary)
            committed = boundary != "intent"
            n = len(records)
            if boundary == "confirmed":
                durable = self.check_pointer(root, n, final["head"], request, None)
            else:
                durable = self.check_pointer(root, n-1, state["head"], prior, request)
            folder = root / durable["generation"]
            existing = records if committed else records[:-1]
            self.check_archive(folder, existing)

            with Store(root) as store, practice.Practice(market(), streaming=True, store=store) as desk:
                with patch.object(desk, "_run", side_effect=AssertionError("implicit order on reopen")):
                    restored = desk.start()
                self.assertEqual(desk.session_id, durable["session_id"])
                self.check_archive(folder, existing)
                if committed:
                    self.assertEqual(restored, final)
                    self.check_pointer(root, n, final["head"], request, None)
                else:
                    self.assertEqual(restored, dict(state, pending=request))
                    self.check_pointer(root, n-1, state["head"], prior, request)
                    with self.assertRaises(practice.PracticeError) as err:
                        desk.order(ticket(state, "different"))
                    self.assertEqual(err.exception.status, 409)
                    self.check_archive(folder, existing)
                # The first retry commits only if submission never happened.
                # A second identical client delivery must never append again.
                self.assertEqual(desk.order(request), final)
                self.assertEqual(desk.order(request), final)
                self.assertEqual(desk.current(), final)
            self.check_archive(folder, records)
            self.check_pointer(root, n, final["head"], request, None)
            replay = subprocess.check_output([practice.CONTROLLER, folder / "opening.json", folder / "archive",
                                              final["head"]], cwd=practice.ROOT, env={"ONEMARKET_ENV": "SIM"},
                                             stdin=subprocess.DEVNULL, timeout=20)
            self.assertEqual(practice._decode(replay), dict(head=final["head"], record=records[-1]))
            if operation == "halt":
                with Store(root) as store, practice.Practice(market(), streaming=True, store=store) as desk:
                    self.assertEqual(desk.start(), final)
                    self.assertTrue(final["halted"])
                    self.assertIsNone(desk._worker)
                    with self.assertRaises(practice.PracticeError) as err:
                        desk.order(ticket(final, "blocked"))
                    self.assertEqual(err.exception.status, 409)
                self.check_archive(folder, records)

    def test_partial_fill_at_each_publication_boundary(self):
        for boundary in ("intent", "appended", "confirmed"):
            with self.subTest(boundary=boundary):
                self.exercise("buy", boundary)

    def test_amendment_at_each_publication_boundary(self):
        for boundary in ("intent", "appended", "confirmed"):
            with self.subTest(boundary=boundary):
                self.exercise("amend", boundary)

    def test_halt_at_each_publication_boundary(self):
        for boundary in ("intent", "appended", "confirmed"):
            with self.subTest(boundary=boundary):
                self.exercise("halt", boundary)


if __name__ == "__main__":
    if len(sys.argv) == 5 and sys.argv[1] == "--desk-child":
        _child(Path(sys.argv[2]), sys.argv[3], sys.argv[4])
    else:
        unittest.main()
