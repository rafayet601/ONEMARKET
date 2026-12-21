"""Resume a verified SIM watchlist from the last complete, durable page."""
import argparse
from getpass import GetPassWarning, getpass
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import warnings

if __package__:
    from . import developer_api, market, market_stream, markets_page
    from .storage import WatchlistStore
else:
    # The script can also be launched directly in isolated Python mode.
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from dashboard import developer_api, market, market_stream, markets_page
    from dashboard.storage import WatchlistStore

from sdk.python.onemarket import APIError, ReplayClient, ReplayError


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def _sim():
    _require(os.getenv("ONEMARKET_ENV") == "SIM", "SIM required")


def _digest(obj):
    return sha256(developer_api.encode(obj)).hexdigest()


def _instant(day, second):
    minute, sec = divmod(second, 60)
    return f"{day}T{minute//60:02d}:{minute%60:02d}:{sec:02d}+06:00"


class _View:
    """Accumulate the verified prefix locally. Never publish a partial page."""

    def __init__(self, tape, symbols):
        # Both readers may outlive the object supplied by the caller. Pin a
        # private copy before using any sequence or symbol from that object.
        raw = developer_api.encode(tape)
        _require(sha256(raw).hexdigest() == markets_page.TAPE_SHA256, "recording changed")
        recording = json.loads(raw)
        catalog = {item["symbol"]: (i, item["previous"]) for i, item in enumerate(recording["symbols"], 1)}
        _require(type(symbols) in (list, tuple) and 1 <= len(symbols) <= len(catalog)
                 and all(type(s) is str and s in catalog for s in symbols)
                 and len(set(symbols)) == len(symbols), "invalid symbol selection")
        self.symbols = tuple(symbols)
        self.columns = [catalog[s][0] for s in symbols]
        self.frames, self.date = recording["frames"], recording["date"]
        self.sequence = 0
        self.quotes = [dict(symbol=s, previous_minor=catalog[s][1], volume=0, turnover_minor=0) for s in symbols]
        self.bars = {s: [] for s in symbols}

    def append(self, update=None):
        # Before the saved cursor, reconstruct from the pinned tape. Beyond
        # that cursor, require every incoming trade, including side, to agree.
        frame = self.frames[self.sequence]
        self.sequence += 1
        self.time = _instant(self.date, frame[0])
        start = _instant(self.date, frame[0] // 60 * 60)
        if update is not None:
            _require(update["sequence"] == self.sequence and update["event_time"] == self.time,
                     "unexpected update position")
        for i, (quote, col) in enumerate(zip(self.quotes, self.columns)):
            symbol = quote["symbol"]
            price, qty, side = frame[col]
            if update is not None:
                trade = update["trades"][i]
                _require((trade["symbol"], trade["price_minor"], trade["quantity"], trade["side"]) ==
                         (symbol, price, qty, side), "execution differs from recording")
            quote["last_minor"] = price
            quote["volume"] += qty
            quote["turnover_minor"] += price * qty
            bars = self.bars[symbol]
            if not bars or bars[-1]["start"] != start:
                bars.append(dict(start=start, open_minor=price, high_minor=price, low_minor=price, volume=0))
            bar = bars[-1]
            bar.update(close_minor=price, high_minor=max(price, bar["high_minor"]),
                       low_minor=min(price, bar["low_minor"]), volume=bar["volume"] + qty,
                       partial=self.sequence % len(market_stream.SECONDS) != 0)

    def snapshot(self):
        session = markets_page.TAPE_SHA256[:24]
        scope = ["v1", session, self.symbols, self.sequence]
        return dict(label=market.LABEL, source="SIM", session=session, currency="BDT", price_scale=100,
                    sequence=self.sequence, event_time=self.time, received_at=None, health="UNKNOWN",
                    cursor=f"{self.sequence}." + _digest(scope)[:32], quotes=self.quotes)

    def checkpoint(self):
        return developer_api.encode(dict(schema="onemarket.sim.watchlist.v1", tape_sha256=markets_page.TAPE_SHA256,
                                         snapshot=self.snapshot(), candles_sha256=_digest(self.bars)))

    def reconcile(self, client, token, final):
        expected = self.snapshot()
        actual = client.quotes(self.symbols, at=self.sequence, token=token)
        _require(developer_api.encode(expected) == developer_api.encode(actual), "quote reconciliation failed")
        if final:
            for symbol in self.symbols:
                response = client.candles(symbol, "1m", at=self.sequence, token=token)
                _require(response["session"] == expected["session"]
                         and developer_api.encode(response["candles"]) == developer_api.encode(self.bars[symbol]),
                         "candle reconciliation failed")


def _position(raw, after, until):
    try:
        n = json.loads(raw)["snapshot"]["sequence"]
    except (ValueError, KeyError, TypeError, RecursionError):
        raise ValueError("invalid watchlist checkpoint") from None
    _require(type(n) is int and max(after, 1) <= n <= until, "checkpoint outside acknowledged range")
    return n


def resume(client, tape, root, symbols, after, until, *, token=None):
    """Check the retained prefix and commit complete pages through inclusive until.

    The caller keeps the acknowledged sequence outside this directory. After
    an ambiguous failure, retry the original range with its original floor.
    """
    _sim()
    _require(type(after) is int and type(until) is int and 0 <= after <= until <= market_stream.FRAMES
             and until > 0, "invalid replay range")
    view = _View(tape, symbols)
    with WatchlistStore(root) as store:
        raw = store.read()
        if raw is None:
            _require(after == 0, "acknowledged checkpoint missing")
            position = 1
        else:
            position = _position(raw, after, until)
        for _ in range(position):
            view.append()
        if raw is not None:
            _require(view.checkpoint() == raw, "watchlist checkpoint differs from recording")
        view.reconcile(client, token, view.sequence == until)
        if raw is None:
            _sim()
            store.commit(view.checkpoint())

        while view.sequence < until:
            limit = min(developer_api.PAGE_SIZE, until - view.sequence)
            page = client.updates(view.symbols, view.snapshot()["cursor"], limit=limit, token=token)
            _require(len(page["updates"]) == limit, "incomplete replay page")
            for row in page["updates"]:
                view.append(row)
            _require(page["cursor"] == view.snapshot()["cursor"], "replay cursor changed")
            view.reconcile(client, token, view.sequence == until)
            _sim()
            store.commit(view.checkpoint())
        _sim()
        store.verify_pointer()
    return dict(snapshot=view.snapshot(), candles=view.bars)


def _key():
    # A terminal can still lose echo control between isatty() and the read.
    # Refuse the fallback before it reads the key in plain sight.
    _require(sys.stdin.isatty() and sys.stderr.isatty(), "private terminal required")
    with warnings.catch_warnings():
        warnings.simplefilter("error", GetPassWarning)
        try:
            return getpass("Temporary SIM key: ")
        except GetPassWarning:
            raise ValueError("hidden input unavailable") from None


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--state", required=True, type=Path, help="private checkpoint directory")
    parser.add_argument("--after", required=True, type=int, help="last acknowledged sequence, initially zero")
    parser.add_argument("--until", type=int, default=market_stream.FRAMES)
    parser.add_argument("--symbols", default=",".join(row[0] for row in market.ISSUERS))
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--http", action="store_true", help="read from the local SIM API on port 8767")
    mode.add_argument("--keyed", action="store_true", help="read from that API with a temporary key")
    args = parser.parse_args()
    try:
        _sim()
        token = _key() if args.keyed else None
        tape = market_stream.project(market.build_market())
        client = ReplayClient() if args.http or args.keyed else ReplayClient(developer_api.Replay(tape).respond)
        result = resume(client, tape, Path.cwd() / args.state, args.symbols.split(","), args.after, args.until,
                        token=token)
    except APIError as error:
        message = f"SIM API refused the request ({error.code})."
        if error.retry_after:
            message += f" Retry the same range after {error.retry_after} seconds."
        parser.exit(1, message + "\n")
    except (OSError, ValueError, EOFError, ReplayError, subprocess.SubprocessError):
        parser.exit(1, "Watchlist not confirmed. Preserve the directory and check the original range and source.\n")
    snapshot = result["snapshot"]
    print(f'{market.LABEL} · SIM · Verified through {snapshot["sequence"]} · {snapshot["event_time"]}')
    for quote in snapshot["quotes"]:
        price = quote["last_minor"]
        bars = result["candles"][quote["symbol"]]
        status = "last bar partial" if bars[-1]["partial"] else "last bar complete"
        print(f'{quote["symbol"]:5}  BDT {price//100}.{price%100:02d}  {quote["volume"]:,} shares  '
              f'{len(bars)} minutes, {status}')


if __name__ == "__main__":
    main()
