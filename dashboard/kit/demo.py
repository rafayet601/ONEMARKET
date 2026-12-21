"""Replay an interruption or select an exact recorded request offline."""
import json
import os
from pathlib import Path
import sys
from urllib.parse import parse_qsl

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "sdk/python"))
from onemarket import ReplayClient, ReplayError


def _fixture():
    """Read only the JSON block. No browser, server or JavaScript is involved."""
    if os.environ.get("ONEMARKET_ENV") != "SIM":
        raise ReplayError("sim_required")
    page = (ROOT / "Developer.html").read_text(encoding="utf-8")
    marker = '<script id="api-data" type="application/json">'
    raw = page.partition(marker)[2].partition("</script>")[0]
    responses = json.loads(raw)
    if (not isinstance(responses, dict) or len(responses) != 31
            or raw != json.dumps(responses, sort_keys=True, separators=(",", ":"), allow_nan=False)):
        raise ValueError("Expected 31 recorded SIM responses.")

    def recorded(path):
        # The SDK calls /api/v1 and the explorer stores the short /v1 alias.
        key = path.removeprefix("/api")
        if key not in responses:
            return 404, dict(label="SYNTHETIC_REFERENCE", source="SIM", error="unknown_route")
        return 200, responses[key]

    return ReplayClient(recorded), responses.keys()


def offline_client():
    """A Python SDK client restricted to the 31 bundled responses."""
    return _fixture()[0]


def query(path):
    client, paths = _fixture()
    key = path.removeprefix("/api")
    # Match before parsing. Parameter order and spelling are part of the example.
    if key not in paths:
        raise ValueError("Unrecorded request")
    route, _, raw = key.partition("?")
    if route == "/v1/instruments":
        return client.instruments()
    args = dict(parse_qsl(raw, strict_parsing=True))
    if route == "/v1/quotes":
        return client.quotes(args["symbols"].split(","), at=int(args["at"]))
    if route == "/v1/candles":
        return client.candles(args["symbol"], args["interval"], at=int(args["at"]))
    if route == "/v1/updates":
        return client.updates(args["symbols"].split(","), args["cursor"], limit=int(args["limit"]))
    raise ValueError("Unknown operation")


def bdt(minor):
    return f"BDT {minor // 100}.{minor % 100:02d}"


def recover(client, symbols):
    """Check one ordered watchlist before displaying its recovered trades."""
    snapshot = client.quotes(symbols, at=255)
    page = client.updates(symbols, snapshot["cursor"], limit=2)
    expected = client.quotes(symbols, at=257)
    if ([row["sequence"] for row in page["updates"]] != [256, 257]
            or page["cursor"] != expected["cursor"] or page["complete"]):
        raise ValueError("Expected two consecutive updates matching the new cursor.")
    for i, symbol in enumerate(symbols):
        quote = snapshot["quotes"][i].copy()
        bars = [c.copy() for c in client.candles(symbol, "1m", at=255)["candles"]]
        for row in page["updates"]:
            trade = row["trades"][i]
            qty, price = trade["quantity"], trade["price_minor"]
            quote["last_minor"] = price
            quote["volume"] += qty
            quote["turnover_minor"] += price * qty
            start = row["event_time"][:16] + ":00+06:00"
            if bars[-1]["start"] == start:
                bar = bars[-1]
                bar.update(high_minor=max(bar["high_minor"], price), low_minor=min(bar["low_minor"], price),
                           close_minor=price, volume=bar["volume"] + qty, partial=False)
            else:
                bars.append(dict(start=start, open_minor=price, high_minor=price, low_minor=price,
                                 close_minor=price, volume=qty, partial=True))
        if quote != expected["quotes"][i] or bars != client.candles(symbol, "1m", at=257)["candles"]:
            sys.exit("Recovered values differ from the recorded snapshot.")
    return snapshot, page


def main():
    if os.environ.get("ONEMARKET_ENV") != "SIM":
        sys.exit("Run this example with ONEMARKET_ENV=SIM.")
    if len(sys.argv) > 2:
        sys.exit("Expected at most one recorded request path.")
    if len(sys.argv) == 2:
        print(json.dumps(query(sys.argv[1]), indent=2, sort_keys=True))
        return
    client = offline_client()
    groups = [recover(client, symbols) for symbols in (["NEXA", "ORBT"], ["FLUX", "VELA", "AXIS"])]
    print("OneMarket | SYNTHETIC_REFERENCE | Offline SIM")
    print("Snapshot 255", groups[0][0]["event_time"])
    for snapshot, _ in groups:
        for quote in snapshot["quotes"]:
            print(f'  {quote["symbol"]}  {bdt(quote["last_minor"])}  {quote["volume"]:,} shares')
    for i, row in enumerate(groups[0][1]["updates"]):
        print("Recovered", row["sequence"], row["event_time"])
        for _, page in groups:
            for trade in page["updates"][i]["trades"]:
                print(f'  {trade["symbol"]}  {trade["side"]} {trade["quantity"]:,} at {bdt(trade["price_minor"])}')
    print("Matched snapshot 257 on prices, volumes, turnover, candles and cursor for both watchlists.")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError, ReplayError):
        sys.exit("Could not replay this request. Copy a recorded path from Developer.html.")
