"""Execute an admitted SIM journey twice and verify its independent projections."""
import argparse
import calendar
from datetime import datetime, timezone
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from policy import BIN, FIX, LABEL, PROFILE, ROOT, admit, call, digest, encode, identity, parse, read, require

PACK = FIX / "sim/syn-book.r1.json"
ACCESS = FIX / "access"
FILES = FIX / "disclosure"
GOLDEN = FIX / "mvp/expected.json"


def write(path, obj):
    with path.open("xb") as f:
        f.write(encode(obj))
        f.flush()
        os.fsync(f.fileno())


def instant(text):
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%S.000000000Z").replace(tzinfo=timezone.utc)


def metrics(status, submitted):
    stages = [r for r in status["requests"] if r["stage"] not in ("FX", "REPATRIATION")]
    tracking = [r for r in status["requests"] if r not in stages]
    visible = [r for r in tracking if r["owner"] and r["status"] and r["requested_at"] <= r["updated_at"]]
    require(len(stages) == 5 and all(r["status"] == "APPROVED" and r["evidence_hash"] for r in stages)
            and len(visible) == len(tracking) == 2, "incomplete access trail")
    elapsed = instant(stages[-1]["updated_at"]) - instant(submitted)
    return dict(applications=1, approved_stages=len(stages), tracking_requests=len(tracking),
                visible_requests=len(visible), onboarding_seconds=elapsed.days * 86400 + elapsed.seconds)


def access(root, profile):
    vault = root / "vault"
    pins = read(ACCESS / "expected.json")["hashes"]
    for name in ("application", "verified", "journey"):
        data = call("access", ACCESS / (name + ".json"), vault)
        require(digest(data) == pins[name], "access fixture drift")
    return verify_access(vault, profile["trade_at"])


def verify_access(vault, at):
    # Check the independently retained last-known status before changing clocks.
    j = read(ACCESS / "journey.json")
    old = call("access", "status", vault, j["as_of"])
    require(digest(old) == read(ACCESS / "expected.json")["hashes"]["journey"], "stale vault")
    current = parse(call("access", "status", vault, at))
    require(current["status"] == "APPROVED" and current == dict(parse(old), as_of=at),
            "application is not approved at order entry")
    return dict(status_hash=identity(current), analytics=metrics(current, j["application"]["submitted_at"]))


def disclosures(root):
    series = root / "series"
    for name in ("original", "amendment"):
        path = FILES / (name + ".json")
        require(call("filing", "validate", path) == call("filing", "publish", path, series)
                == identity(read(path)).encode(), "issuer source mismatch")
    return verify_publications(series)


def verify_publications(series):
    pins = read(FILES / "expected.json")["hashes"]
    previous = ""
    for version in ("1", "2"):
        for lang in ("en", "bn"):
            data = call("reader", "read", series, version, lang)
            view = parse(data)
            require(digest(data) == pins[version + "-" + lang] and view["previous_hash"] == previous
                    and view["language"] == lang, "issuer history mismatch")
            if lang == "en":
                current = view["source_hash"]
            require(current == view["source_hash"], "bilingual sources differ")
            if version == "2":
                require(data == call("reader", "read", series, "latest", lang), "stale publication")
        previous = current
    return dict(source_hash=previous, versions=2, languages=["en", "bn"])


def batch_for(p, seed):
    b = read(FIX / "posttrade/activity.json")
    start = instant(p["trade_at"])
    b.update(Date=start.date().isoformat(), Seed=seed, Start=calendar.timegm(start.utctimetuple()) * 1000000000)
    buy = b["Requests"][1]
    require(buy["Account"] == p["client_account"] and buy["Account"] in b["Entitled"]
            and b["Rules"]["label"] == LABEL, "wrong client or market")
    # Duplicate the actual client order and submit a fresh unfunded request.
    b["Requests"].extend([buy, dict(buy, Key="unfunded")])
    return b


def broker(root, batch):
    session = root / "broker"
    session.mkdir(exist_ok=True)
    path = root / "batch.json"
    write(path, batch)
    data = call("broker", path, session)
    require(call("broker", path, session) == data, "OMS recovery mismatch")
    report = parse(data)
    ds = report["Decisions"]
    require(len(ds) == len(batch["Requests"]) and len(report["Orders"]) == len(ds)-2
            and ds[1] == ds[-2] and ds[-1]["Status"] == "INSUFFICIENT_CASH"
            and ds[-1]["Order"] == 0 and all(d["Status"] == "ROUTED" for d in ds[:-1])
            and len({d["RuleID"] for d in ds}) == 1, "wrong reservation, retry or risk result")
    return report


def files(directory):
    return {p.name: digest(p.read_bytes()) for p in sorted(directory.iterdir()) if p.is_file()}


def history(root, report):
    journal = root / "broker/journal"
    archive = root / "history"
    exchange = parse(call("exchange", "replay", "-", PACK, journal, "--events"))
    pin = call("history", "capture", journal, archive, "--clickhouse").decode()
    meta = read(archive / "manifest.json")
    args = ("replay", archive, pin, "sim-mvp-audit")
    book = parse(call("history", *args))
    for flags in (("--clickhouse",), ("--recover", "--clickhouse")):
        require(book == parse(call("history", *args, *flags)), "ClickHouse replay differs")
    require(exchange["journal_hash"] == report["JournalHash"] == meta["journal_hash"]
            and identity(meta) == pin and book["live_valid"] is False
            and book["book"]["asks"] == book["book"]["bids"] == []
            and book["book"]["trades"] == len(report["Trades"]) == exchange["trades"] == 2,
            "exchange, OMS and feed disagree")
    return dict(exchange_hash=exchange["state_hash"], manifest_hash=pin,
                feed_hash=book["state_hash"], ticks=meta["ticks"], records=exchange["records"],
                journal_files=files(journal))


def governance(cases, model, journal):
    labels = read(FIX / "posttrade/labels.json")
    actual = [dict(participant=c["participant"], pattern=c["pattern"]) for c in cases]
    require(labels["label"] == LABEL and actual == labels["expected"] and
            all(c["rule_set_id"] == model["rule_set_id"] and c["status"] == "REVIEW"
                and c["journal_hash"] == journal and c["evidence"] for c in cases),
            "surveillance label, evidence or review policy mismatch")
    return dict(model, labels_hash=identity(labels), cases_hash=identity(cases),
                patterns=[c["pattern"] for c in cases])


def clearing(root, report, p):
    session = root / "broker"
    scenario = read(FIX / "posttrade/review.json")
    date = p["settlement_date"]
    scenario.update(intent_hash=digest((session / "intent.json").read_bytes()),
                    journal_hash=report["JournalHash"], as_of=date)
    # Keep the independent counterparties' fixed terms and trade IDs.
    for receipt in scenario["receipts"]:
        receipt["date"] = date
    write(root / "scenario.json", scenario)
    args = (session, root / "scenario.json", root / "settlement.json")
    data = call("settlement", *args)
    require(call("settlement", *args) == data, "settlement retry mismatch")
    result = parse(data)
    state = result["state"]
    ledger = state["ledger"]
    require(identity(state) == result["state_hash"] and ledger["reconciled"] and not ledger["exceptions"]
            and ledger["settled"] == len(ledger["obligations"]) == len(report["Trades"])
            and state["journal_hash"] == report["JournalHash"], "invalid disposition count or hash")
    for item, trade in zip(ledger["obligations"], report["Trades"]):
        fill = item["trade"]
        require(item["status"] == "SETTLED" and item["due_date"] == date and
                (fill["trade_id"], fill["price_ticks"], fill["qty_units"], fill["instrument_id"]) ==
                (trade["ID"], trade["Price"], trade["Qty"], trade["Instrument"]), "wrong disposition")
    model = governance(state["review_cases"], p["model"], report["JournalHash"])
    return dict(state_hash=result["state_hash"], settled=ledger["settled"], review=model)


def execute(root, profile, seed, prepare=None):
    admit(profile)
    root.mkdir(mode=0o700)
    access_state = access(root, profile)
    publication = disclosures(root)
    batch = batch_for(profile, seed)
    if prepare:
        prepare(root)
    report = broker(root, batch)
    feed = history(root, report)
    post = clearing(root, report, profile)
    state = dict(label=LABEL, seed=seed, profile_hash=identity(profile), business_date=batch["Date"],
                 access=access_state, publication=publication, broker_hash=identity(report),
                 risk_rule=report["Decisions"][0]["RuleID"], client=report["Balances"][profile["client_account"]],
                 journal_hash=report["JournalHash"], market=feed, posttrade=post)
    require(state["client"]["HeldCash"] == state["client"]["HeldShares"] == 0, "unreleased holds")
    write(root / "state.json", state)
    return state


def terminal(state, role):
    c = state["client"]
    if role == "client":
        return f"Client A | settled shares {c['Shares']} | available cash {c['Cash']} minor BDT | holds 0"
    require(role == "admin", "unknown terminal")
    post = state["posttrade"]
    return (f"SIM {state['business_date']} | {state['market']['ticks']} ticks | {post['settled']} settlements"
            f" | {len(post['review']['patterns'])} review cases | {state['publication']['versions']} filings")


def compare(a, b):
    require(encode(a) == encode(b), "divergent end-to-end state")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int)
    args = parser.parse_args()
    profile = admit(read(PROFILE))
    seed = profile["master_seed"] if args.seed is None else args.seed
    require(0 <= seed < 2**64, "invalid seed")
    os.umask(0o077)
    base = ROOT / "build/mvp"
    base.mkdir(exist_ok=True)
    run = Path(tempfile.mkdtemp(dir=base, prefix="journey."))
    first = execute(run / "first", profile, seed)
    compare(first, execute(run / "repeat", profile, seed))
    if seed == profile["master_seed"]:
        compare(first, read(GOLDEN))
    witness = dict(label=LABEL, state_hash=identity(first), journal_hash=first["journal_hash"], seed=seed)
    write(run / "verified.json", witness)
    print(terminal(first, "admin"))
    print(terminal(first, "client"))
    print("Verified", encode(witness).decode(), "in", run.relative_to(ROOT))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        sys.exit(f"Journey refused: {exc}")
