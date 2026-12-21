"""Opt-in Chrome test of an interrupted SYNTHETIC_REFERENCE Markets socket."""
import asyncio
import json
import os
from pathlib import Path
import secrets
import shutil
import sys
import tempfile
from unittest.mock import patch
from urllib.parse import unquote

from . import markets_server as server


# Install a read-only DOM observer before the test listener computes CSP hashes.
# No controller hooks, WebSocket replacement, synthetic clicks or virtual time.
# A final same-origin navigation delivers the observations. The ordinary HTTP
# router still rejects the unknown path, including on the test listener.
_OBSERVER = """
<script>
(()=>{
 const el=id=>document.getElementById(id), text=id=>el(id).textContent;
 const rows=[];
 const observer=new MutationObserver(()=>{
  const n=el('marketProgress').value;
  if(!n)return;
  const recover=el('marketRecover');
  const row=[n,text('marketStatus'),text('marketRecoveries'),
    recover.hidden?'':recover.textContent,
    !el('marketReason').hidden&&text('marketReason').startsWith('Frozen at '),
    text('marketVolume'),text('marketTurnover'),text('marketLast'),
    document.querySelector('#marketOhlc [title="Volume"] b')?.textContent];
  rows.push(row);
  if(n>=242||rows.length>6){
   observer.disconnect();
   location.replace('__RESULT__'+encodeURIComponent(JSON.stringify(rows)));
  }
 });
 observer.observe(el('marketControls'),{subtree:true,childList:true,characterData:true});
})();
</script>
"""


def expected(tape):
    """Sum the uninterrupted tape independently of the browser's book."""
    def amount(minor):
        return f"{minor // 100:,}.{minor % 100:02d}"

    def row(n, status, recoveries="", button=""):
        frames = tape["frames"][:n]
        trades = [trade for frame in frames for trade in frame[1:]]
        volume = sum(qty for _, qty, _ in trades)
        turnover = sum(price * qty for price, qty, _ in trades)
        minute = frames[-1][0] // 60
        candle = sum(frame[1][1] for frame in frames if frame[0] // 60 == minute)
        return [n, status, recoveries, button, status == "Stale", f"{volume:,}",
                amount(turnover), amount(frames[-1][1][0]), f"{candle:,}"]

    return [row(240, "Waiting"), row(241, "Playing"),
            row(241, "Stale", button="Recover"), row(241, "Stale", button="Verifying…"),
            row(241, "Waiting", "Recoveries 1"), row(242, "Playing", "Recoveries 1")]


def check(tape, paths, rows):
    if paths != ["/stream", "/stream?after=241"]:
        raise ValueError(f"Expected exactly one reconnect at 241, observed {paths!r}")
    if rows != expected(tape):
        raise ValueError(f"Unexpected browser transitions or market totals: {rows!r}")


def probe(result):
    class Restart(Exception):
        pass

    class Viewer(server._Viewer):
        def __init__(self, port, tape, page):
            self.paths = []
            self.prefix = "/observation-" + secrets.token_hex(16) + "?"
            script = _OBSERVER.replace("__RESULT__", self.prefix).encode()
            # Register before the controller runs, even with a fast local snapshot.
            super().__init__(port, tape, page.replace(b"<script>", script + b"<script>", 1))

        def request(self, conn, request):
            reply = super().request(conn, request)
            if (request.path.startswith(self.prefix) and reply.status_code == 404 and not result.done()):
                result.set_result((self.tape, self.paths, unquote(request.path[len(self.prefix):])))
            return reply

        async def _play(self, conn, start, messages):
            self.paths.append(conn.request.path)
            if len(self.paths) != 1:
                return await super()._play(conn, start, messages)

            def interrupted():
                yield next(messages)
                raise Restart

            try:
                await super()._play(conn, start, interrupted())
            except Restart:
                await conn.close(1012, "SIM service restart")

    return Viewer


async def run():
    server._sim()
    if os.getenv("ONEMARKET_TEST_LOOPBACK") != "1":
        raise ValueError("Explicit ONEMARKET_TEST_LOOPBACK=1 required.")
    chrome = shutil.which("google-chrome") or shutil.which("chromium")
    mac = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
    if chrome is None and sys.platform == "darwin" and mac.is_file():
        chrome = str(mac)
    if not chrome:
        raise RuntimeError("Chrome or Chromium required for the Markets reconnect check.")

    result = asyncio.get_running_loop().create_future()
    with patch.object(server, "_Viewer", probe(result)), tempfile.TemporaryDirectory() as profile:
        async with server._listen(0) as (origin, _):
            browser = await asyncio.create_subprocess_exec(
                chrome, "--headless", "--disable-background-networking", "--no-first-run",
                "--disable-extensions", "--no-proxy-server", "--user-data-dir=" + profile, origin + "/")
            exited = asyncio.create_task(browser.wait())
            try:
                done, _ = await asyncio.wait([exited, result], timeout=30, return_when=asyncio.FIRST_COMPLETED)
                if exited in done:
                    raise RuntimeError(f"Chrome exited before completing the check ({exited.result()}).")
                if result not in done:
                    raise RuntimeError("Timed out waiting for the Markets browser to resume at 241.")
                tape, paths, payload = result.result()
                check(tape, paths, json.loads(payload))
            finally:
                if browser.returncode is None:
                    browser.terminate()
                    try:
                        await asyncio.wait_for(asyncio.shield(exited), timeout=5)
                    except asyncio.TimeoutError:
                        browser.kill()
                await exited
    print("PASS Markets WebSocket · stale at 241 · verified resume · totals match at 242")


if __name__ == "__main__":
    try:
        asyncio.run(run())
    except (ImportError, OSError, RuntimeError, ValueError) as error:
        sys.exit(f"Markets browser reconnect failed: {error}")
