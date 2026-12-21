"""Measure warmed SIM Replay.get and JSON encoding on the verified five-symbol tape."""
import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import sys
from time import monotonic_ns
from types import ModuleType

if __package__:
    from . import developer_api, market, market_stream, markets_page
else:
    import developer_api
    import market
    import market_stream
    import markets_page
    sys.path.insert(0, str(market.ROOT))

from tools.scripts.assess_scale import NS, digest, host, quantiles, require

# e524d64 dashboard/developer_api.py and its length-prefixed reply batches.
REFERENCE = "fdb055297a23beb0277ebe56bb39423a58c81854d20b3c487f440086b3126aea"
EXPECTED = {
    "quotes5": "91c7673cc4f4faf54a71f5fafee9f088c9b6da37ac4ac3620fdbf08c9b60eafe",
    "candles_1m": "5885f86cb30d50dbcf16e042f57186c18fa45545d0c9e9edec014d694c847d3e",
    "candles_5m": "d1bf99bfbc7cc253f4c8e6bbe199cdcb98f375b1885b321f44d892b22db46075",
    "candles_15m": "828ac0cee224aa65ddf30f9b5918c638371e362d128ceec620d0e559d156851a",
    "updates5_limit1": "5052c381c7ddcd500c9fd3553746934a9f271d5162e92bd15722497a33711e99",
}


def _reference(path):
    require(path.is_file() and not path.is_symlink(), "expected a regular reference file")
    with path.open("rb") as src:
        raw = src.read(16385)
    require(digest(raw) == REFERENCE, "expected developer_api.py from e524d64")
    # Compile only the authenticated bytes. Never search the supplied directory
    # for imports, consult its bytecode cache or reopen its path for execution.
    module = ModuleType("_reference_api")
    module.__package__ = __package__
    module.__file__ = developer_api.__file__
    exec(compile(raw, "<e524d64 developer_api.py>", "exec"), vars(module))
    return module


def _queries():
    symbols = [s[0] for s in market.ISSUERS]
    scope = ",".join(symbols)
    # Coprime step visits each prefix once without favoring sequential lookups.
    order = [1 + (31 + i * 137) % 720 for i in range(720)]

    def cursor(n):
        data = ["v1", markets_page.TAPE_SHA256[:24], symbols, n]
        return f"{n}." + digest(json.dumps(data, separators=(",", ":")).encode())[:32]

    yield "quotes5", [f"/api/v1/quotes?symbols={scope}&at={n}" for n in order]
    for width in ("1m", "5m", "15m"):
        yield "candles_" + width, [
            f"/api/v1/candles?symbol={symbols[i % 5]}&interval={width}&at={n}" for i, n in enumerate(order)]
    yield "updates5_limit1", [f"/api/v1/updates?symbols={scope}&cursor={cursor(n)}&limit=1" for n in order]


def _batch_hash(rows):
    h = sha256()
    for row in rows:
        h.update(len(row).to_bytes(4, "big"))
        h.update(row)
    return h.hexdigest()


def _batch(api, encode, paths, expected):
    for path in paths[::11]:
        encode(api.get(path))
    replies = [None] * len(paths)
    service, response = [0] * len(paths), [0] * len(paths)
    start = monotonic_ns()
    for i, path in enumerate(paths):
        sent = monotonic_ns()
        replies[i] = encode(api.get(path))
        stop = monotonic_ns()
        service[i], response[i] = stop - sent, stop - start
    require(_batch_hash(replies) == expected, "encoded replies differ from the verified reference")
    return service, response


def _summary(batches):
    service = [v for times, _ in batches for v in times]
    response = [v for _, times in batches for v in times]
    elapsed = [times[-1] for _, times in batches]
    return dict(offered=720 * len(batches), completed=len(response), achieved_per_s=len(response) * NS // sum(elapsed),
                elapsed_ns=elapsed, median_elapsed_ns=quantiles(elapsed)["p50"],
                service_ns=quantiles(service), response_ns=quantiles(response))


def run(pairs=5, *, reference=None):
    require(os.environ.get("ONEMARKET_ENV") == "SIM", "SIM required")
    require(type(pairs) is int and 1 <= pairs <= 11 and pairs % 2 == 1, "expected an odd count from 1 to 11")
    readers = {"current": developer_api}
    paths = {"current": Path(developer_api.__file__), "benchmark": Path(__file__)}
    if reference is not None:
        readers["reference"] = _reference(Path(reference))
    pins = {k: digest(path.read_bytes()) for k, path in paths.items()}
    if reference is not None:
        pins["reference"] = REFERENCE
    machine = host()
    machine.pop("compile_command", None)
    machine.update(python=platform.python_version(), python_compiler=platform.python_compiler(),
                   topology="Single local Python reader, no HTTP or socket")
    tape = market_stream.project(market.build_market())
    queries = dict(_queries())
    trials = {name: {mode: [] for mode in readers} for name in queries}
    starts = []
    for i in range(pairs):
        for mode in (readers if i % 2 == 0 else reversed(readers)):
            code = readers[mode]
            start = monotonic_ns()
            api = code.Replay(tape)
            starts.append(dict(pair=i+1, mode=mode, constructor_ns=monotonic_ns() - start))
            for name, batch in queries.items():
                trials[name][mode].append(_batch(api, code.encode, batch, EXPECTED[name]))
            del api  # Exclude destruction of this reader from the next constructor.
    require(all(digest(path.read_bytes()) == pins[k] for k, path in paths.items()), "source changed during trial")
    cases = {name: dict(requests_sha256=_batch_hash(p.encode() for p in batch),
                        responses_sha256=EXPECTED[name], offered_per_trial=len(batch),
                        summary={mode: _summary(trials[name][mode]) for mode in readers})
             for name, batch in queries.items()}
    return dict(schema="onemarket.sim.api-benchmark.v1", environment="SIM", label=market.LABEL,
                timestamp=datetime.now(timezone.utc).isoformat(), host=machine, informational=True,
                pairs=pairs, source_sha256=pins, tape_sha256=markets_page.TAPE_SHA256, market_head=tape["head"],
                starts=starts, cases=cases,
                method="Reverse reader order each pair. Separate Replay construction on one verified recording. "
                       "Warm every eleventh request, then offer all 720 at once. Service spans get and encode. "
                       "Response includes waiting from batch start. Nearest-rank tails pool all trials per reader. "
                       "Hash 4-byte big-endian length-prefixed replies outside the timer. No live capacity claim.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--pairs", type=int, default=5)
    parser.add_argument("--reference", type=Path, help="exact dashboard/developer_api.py from e524d64")
    args = parser.parse_args()
    print(json.dumps(run(args.pairs, reference=args.reference), sort_keys=True, indent=2))
