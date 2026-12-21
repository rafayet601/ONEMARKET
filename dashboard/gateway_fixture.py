"""Serve the same practice handler over stdio or a disposable local listener."""
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace

from .build import OUT, render
from .markets_page import render_offline
from .practice import Practice, _handler, serve
from .storage import Store
from .test_practice import MemorySocket


def main():
    html = (OUT / "OneMarket.html").read_text()
    model = json.loads(html.split('id="dataset">', 1)[1].split("</script>", 1)[0])
    with tempfile.TemporaryDirectory(prefix="desk-gateway-") as directory:
        exercise(model, Path(directory).resolve() / "sessions")


def exercise(model, root):
    if sys.argv[1:] == ["--loopback"]:
        page = render(dict(model, choices={}, standalone=False))
        try:
            serve(page, model["market"], 0, retained=root, markets_html=render_offline(model["market"]))
        except KeyboardInterrupt:
            return
    if sys.argv[1:]:
        raise ValueError("unexpected gateway arguments")
    with Store(root) as store, Practice(model["market"], streaming=True, store=store) as client:
        client.start()
        handle = _handler(b"", client, render_offline(model["market"]))
        for line in sys.stdin.buffer:
            message = json.loads(line)
            body = message["body"].encode()
            generation = message.get("generation")
            header = f'X-Practice-Session: {generation}\r\n' if generation is not None else ''
            if message.get("idempotency"):
                header += f'Idempotency-Key: {message["idempotency"]}\r\n'
            request = (f'POST {message["route"]} HTTP/1.1\r\nHost: 127.0.0.1:8765\r\n'
                       f'Origin: http://127.0.0.1:8765\r\nContent-Type: application/json\r\n'
                       f'{header}Content-Length: {len(body)}\r\n\r\n')
            socket = MemorySocket(request.encode()+body)
            handle(socket, ("127.0.0.1", 52000), SimpleNamespace(server_port=8765))
            header, result = bytes(socket.sent).split(b"\r\n\r\n", 1)
            print(json.dumps(dict(code=int(header.split()[1]), data=json.loads(result))), flush=True)


if __name__ == "__main__":
    main()
