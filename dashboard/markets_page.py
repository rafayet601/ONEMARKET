"""Build the isolated, read-only Markets viewer from the verified SIM session."""
from hashlib import sha256
import json
import os
from pathlib import Path

if __package__:
    from . import market_stream
else:
    import market_stream


HERE = Path(__file__).resolve().parent
TAPE_SHA256 = "95f15b6a083fe041fe83e296a8bfec0531d634fb289b1c71e4b1ba000ea5f4f4"


def _encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).replace("<", "\\u003c")


def _digest(value):
    return sha256(_encode(value).encode()).hexdigest()


def _render(tape, port=None):
    if os.getenv("ONEMARKET_ENV") != "SIM" or _digest(tape) != TAPE_SHA256:
        raise ValueError("expected the verified synthetic Markets recording")
    pin = {key: tape[key] for key in ("schema", "label", "head", "symbols", "date")}
    endpoint = None
    if port is not None:
        endpoint = f"ws://127.0.0.1:{port}/stream"
        # No future prices or depth in the socket viewer. Each message must
        # match this independently rendered fixture, even after reconnecting.
        pin["frames"] = [_digest(frame) for frame in tape["frames"]]
        pin["depth"] = _digest(tape["depth"])
        model = dict(mode="socket", pin=pin, endpoint=endpoint)
    else:
        model = dict(mode="offline", pin=pin, tape=tape, digest=TAPE_SHA256)

    template = HERE.joinpath("markets.html").read_text()
    for key, value in [
        ("__MARKETS_CSP__", endpoint or "'none'"),
        ("/*__MARKETS_CSS__*/", HERE.joinpath("markets.css").read_text()),
        ("/*__MARKETS_VIEW__*/", HERE.joinpath("markets_view.js").read_text()),
        ("/*__MARKETS_CONTROLLER__*/", HERE.joinpath("markets_controller.js").read_text()),
        ("__MARKETS_DATA__", _encode(model)),
    ]:
        if template.count(key) != 1:
            raise ValueError(f"invalid Markets template marker {key}")
        template = template.replace(key, value)
    return template.encode()


def render_offline(market):
    return _render(market_stream.project(market))


def render_socket(port, tape):
    if type(port) is not int or not 1024 <= port <= 65535:
        raise ValueError("invalid local Markets port")
    return _render(tape, port)
