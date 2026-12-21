"""Read-only projection of one checked-in M6 SYNTHETIC_REFERENCE journey.

Trust the repository's golden state, never a run's own witness alone. Access
and publication summaries come only from that state. The onboarding vault,
filing series and embedded database are never opened.
"""
from datetime import datetime, timezone
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path

# Reuse the SIM harness's strict integer parser and canonical SHA-256 encoding.
# The harness lives in a hyphenated directory and is not installed as a package.
_ROOT = Path(__file__).resolve().parents[1]
_spec = spec_from_file_location("m6_policy", _ROOT / "tools/cert-harness/policy.py")
policy = module_from_spec(_spec)
_spec.loader.exec_module(policy)
require = policy.require


class _Pair:
    """Read each referenced artifact once per run and compare the exact bytes."""

    def __init__(self, path):
        self.root = Path(path)
        require(not self.root.is_symlink() and self.root.is_dir(), "invalid journey directory")

    def file(self, relative):
        path = self.root
        for name in Path(relative).parts:
            path = path / name
            require(not path.is_symlink(), "linked journey evidence")
        require(path.is_file() and path.stat().st_size <= 8 << 20, "missing or oversized journey evidence")
        return path.read_bytes()

    def both(self, relative):
        first = self.file("first/" + relative)
        require(first == self.file("repeat/" + relative), "first and repeat journeys disagree")
        return first

    def pinned(self, relative, pin):
        raw = self.both(relative)
        require(policy.digest(raw) == pin, "journey evidence digest mismatch")
        return raw


def _market(pair, golden, trades):
    market = golden["market"]
    for name, pin in market["journal_files"].items():
        pair.pinned("broker/journal/" + name, pin)
    for run in ("first", "repeat"):
        journal = pair.root / run / "broker/journal"
        require({p.name for p in journal.iterdir()} == set(market["journal_files"]), "unexpected journal files")
    meta = policy.parse(pair.pinned("history/manifest.json", market["manifest_hash"]))
    require(meta["journal_hash"] == golden["journal_hash"] and meta["state_hash"] == market["feed_hash"]
            and meta["business_date"] == golden["business_date"] and meta["label"] == policy.LABEL,
            "market manifest disagreement")
    pair.pinned("history/snapshot.json", meta["snapshot_hash"])
    data = pair.pinned("history/ticks.ndjson", meta["history_hash"])
    ticks = []
    for seq, raw in enumerate(data.splitlines(), 1):
        tick = policy.parse(raw)
        payload = tick["payload"]
        require(tick["source_seq"] == seq and tick["source"] == meta["source"]
                and payload["instrument_id"] == meta["instrument_id"] and payload["label"] == policy.LABEL,
                "market tape sequence mismatch")
        ticks.append(dict(seq=seq, time=tick["occurred_at"][11:23], kind=payload["kind"], side=payload["side"],
                          price_ticks=payload["price_ticks"], qty_units=payload["qty_units"]))
    require(len(ticks) == market["ticks"] == meta["ticks"] and ticks[-1]["kind"] == "CLOSE",
            "incomplete market tape")
    require([(t["price_ticks"], t["qty_units"]) for t in ticks if t["kind"] == "TRADE"] ==
            [(t["price_ticks"], t["qty_units"]) for t in trades], "tape and executions disagree")
    return meta["instrument_id"], ticks


def _broker(pair, golden, state, client):
    intent = policy.parse(pair.pinned("broker/intent.json", state["intent_hash"]))
    raw = pair.both("broker/result.json")
    report = policy.parse(raw)
    require(policy.identity(report) == golden["broker_hash"] and report["JournalHash"] == golden["journal_hash"]
            and report["Balances"][client] == golden["client"], "broker result disagreement")
    # The Go broker preserves struct field order, unlike the sorted M6 files.
    require(json.dumps(report, separators=(",", ":")).encode() == raw, "invalid broker result encoding")
    decisions, orders = report["Decisions"], report["Orders"]
    require(pair.both("broker/receipts.json") == json.dumps(decisions, separators=(",", ":")).encode()
            and pair.both("broker/dispatched") == b"true", "broker receipt mismatch")
    # The source batch omits typed zero values written by the broker.
    batch_bytes = pair.both("batch.json")
    batch = policy.parse(batch_bytes)
    require(batch_bytes == policy.encode(batch), "invalid batch encoding")
    for account in batch["Accounts"].values():
        require(set(account) <= {"Cash", "Shares"} and all(account.values()), "unexpected opening overrides")
        account.update({k: 0 for k in ("Cash", "Shares", "HeldCash", "HeldShares") if k not in account})
    for request in batch["Requests"]:
        require("Automated" not in request, "unexpected automation override")
        request["Automated"] = False
    require("Killed" not in batch["Controls"], "unexpected control override")
    batch["Controls"]["Killed"] = False
    require(policy.encode(batch) == policy.encode(intent), "batch and accepted intent disagree")
    commands = [dict(command_id=o["ID"], order_id=o["ID"], action=o["Side"], price_ticks=o["Price"],
                     qty_units=o["Qty"]) for o in orders]
    commands += [dict(command_id=len(orders) + o["ID"], order_id=o["ID"], action="CANCEL",
                      price_ticks=0, qty_units=0) for o in orders]
    dispatch = dict(business_date=intent["Date"], commands=commands, instrument_id=intent["Rules"]["instrument_id"],
                    label=policy.LABEL, master_seed=golden["seed"], rule_set_id=state["market_rule_set_id"],
                    start_time_ns=intent["Start"], step_ns=intent["Step"])
    require(pair.both("broker/orders.json") == json.dumps(dispatch, separators=(",", ":")).encode(),
            "order dispatch mismatch")
    requests = intent["Requests"]
    require(len(requests) == len(decisions) == len(orders) + 2 and requests[1] == requests[-2]
            and decisions[1] == decisions[-2] and requests[-1]["Account"] == client
            and decisions[-1]["Status"] == "INSUFFICIENT_CASH" and decisions[-1]["Order"] == 0
            and all(d["Status"] == "ROUTED" for d in decisions[:-1])
            and all(d["RuleID"] == golden["risk_rule"] for d in decisions), "retry or denial mismatch")
    balance = golden["client"]
    broker = dict(opening_cash_minor=intent["Accounts"][client]["Cash"], cash_minor=balance["Cash"],
                  held_minor=balance["HeldCash"], buying_power_minor=balance["Cash"] - balance["HeldCash"],
                  shares=balance["Shares"], reserved_shares=balance["HeldShares"], requests=len(requests),
                  routed=len(orders), retries=1, rejected=1, reason=decisions[-1]["Status"], risk_rule=golden["risk_rule"])
    minor = intent["Rules"]["tick_value_minor"]
    trades = [dict(trade_id=t["ID"], buy_order_id=t["Buy"], sell_order_id=t["Sell"],
                   price_ticks=t["Price"], qty_units=t["Qty"], cash_minor=t["Price"] * t["Qty"] * minor)
              for t in report["Trades"]]
    return broker, trades, report["Balances"]


def _summaries(golden):
    """Allow only the aggregates verified by the M6 reference journey."""
    analytics = golden["access"]["analytics"]
    access = {key: analytics[key] for key in ("applications", "approved_stages", "onboarding_seconds",
                                               "tracking_requests", "visible_requests")}
    # The harness counts five approved stub stages. FX and repatriation are tracking only.
    require(all(type(value) is int for value in access.values())
            and access["applications"] == 1 and access["approved_stages"] == 5
            and access["visible_requests"] == access["tracking_requests"] == 2
            and 0 <= access["onboarding_seconds"] < 2**53, "invalid M6 access metrics")
    publication = golden["publication"]
    versions, languages = publication["versions"], publication["languages"]
    require(type(versions) is int and versions == 2 and languages == ["en", "bn"],
            "invalid M6 publication summary")
    return access, dict(versions=versions, languages=languages.copy())


def _reviews(golden, state):
    model = golden["posttrade"]["review"]
    cases = state["review_cases"]
    require(model["action"] == "REVIEW_ONLY" and model["review"] == "PENDING_HUMAN"
            and policy.identity(cases) == model["cases_hash"]
            and policy.identity(policy.read(policy.FIX / "posttrade/labels.json")) == model["labels_hash"]
            and [c["pattern"] for c in cases] == model["patterns"], "unbound review cases")
    rows = []
    for case in cases:
        require(case["journal_hash"] == golden["journal_hash"] and case["rule_set_id"] == model["rule_set_id"]
                and case["status"] == "REVIEW" and case["evidence"], "unsupported review action")
        # Review sequence numbers belong to exchange events, not tape ticks.
        evidence = []
        for event in case["evidence"]:
            seconds, subsecond = divmod(event["time_ns"], 1_000_000_000)
            clock = datetime.fromtimestamp(seconds, timezone.utc).strftime("%H:%M:%S")
            evidence.append(dict(seq=event["source_seq"], time=f"{clock}.{subsecond // 1_000_000:03d}"))
        rows.append(dict(pattern=case["pattern"], status=case["status"], reason=case["reason"], evidence=evidence))
    return dict(action=model["action"], review=model["review"], cases=rows)


def _settlement(state, pin, scenario, trades, balances):
    ledger = state["ledger"]
    require(ledger["reconciled"] and not ledger["exceptions"] and ledger["pending"] == 0
            and ledger["settled"] == pin["settled"] == len(ledger["obligations"]) == len(trades)
            and len({t["trade_id"] for t in trades}) == len(trades), "unreconciled ledger")
    obligations = []
    for item, trade in zip(ledger["obligations"], trades):
        require(item["status"] == "SETTLED" and item["cash_minor"] == trade["cash_minor"]
                and all(item["trade"][k] == v for k, v in trade.items() if k != "cash_minor"),
                "settlement and execution disagree")
        receipts = [r for r in scenario["receipts"] if r["trade_id"] == trade["trade_id"]]
        require(len(receipts) == 2 and
                {(r["leg"], r["cash_minor"], r["qty_units"], r["result"], r["date"]) for r in receipts} ==
                {("CASH", trade["cash_minor"], 0, "READY", item["due_date"]),
                 ("SECURITIES", 0, trade["qty_units"], "READY", item["due_date"])}, "unpaired settlement receipts")
        obligations.append(dict(trade_id=trade["trade_id"], price_ticks=trade["price_ticks"],
                                qty_units=trade["qty_units"], cash_minor=item["cash_minor"], status=item["status"],
                                due_date=item["due_date"], bank_stub=item["bank_stub"],
                                depository_stub=item["depository_stub"]))
    require(ledger["positions"] == [dict(account=k, settled_cash_minor=b["Cash"], trade_cash_minor=b["Cash"],
                                         settled_qty_units=b["Shares"], trade_qty_units=b["Shares"])
                                    for k, b in sorted(balances.items())], "settled positions disagree")
    return dict(as_of=state["as_of"], reconciled=ledger["reconciled"], settled=ledger["settled"],
                pending=ledger["pending"], exceptions=len(ledger["exceptions"]), state_hash=pin["state_hash"],
                cash_minor=sum(o["cash_minor"] for o in obligations), qty_units=sum(o["qty_units"] for o in obligations),
                obligations=obligations)


def load_journey(path):
    """Return a redacted model for the golden run or raise ValueError."""
    try:
        pair = _Pair(path)
        golden = policy.read(policy.FIX / "mvp/expected.json")
        profile = policy.read(policy.PROFILE)
        require(profile["environment"] == "SIM" and profile["connectivity"] == "OFFLINE"
                and profile["product_activation"] is False and policy.identity(profile) == golden["profile_hash"]
                and profile["label"] == golden["label"] == policy.LABEL and profile["master_seed"] == golden["seed"],
                "expected the pinned offline synthetic profile")
        raw = pair.both("state.json")
        require(raw == policy.encode(golden), "journey differs from the M6 reference")
        witness = dict(label=golden["label"], seed=golden["seed"], state_hash=policy.digest(raw),
                       journal_hash=golden["journal_hash"])
        require(pair.file("verified.json") == policy.encode(witness), "invalid verification witness")
        access, publication = _summaries(golden)
        pin = golden["posttrade"]
        settlement_raw = pair.both("settlement.json")
        state = policy.parse(settlement_raw)["state"]
        require(policy.identity(state) == pin["state_hash"]
                and settlement_raw == policy.encode(dict(state=state, state_hash=pin["state_hash"]))
                and state["journal_hash"] == golden["journal_hash"] and state["business_date"] == golden["business_date"],
                "settlement evidence mismatch")
        scenario = policy.parse(pair.pinned("scenario.json", state["scenario_hash"]))
        broker, trades, balances = _broker(pair, golden, state, profile["client_account"])
        symbol, ticks = _market(pair, golden, trades)
        trading = dict(ticks=ticks, trades=trades, volume=sum(t["qty_units"] for t in trades),
                       turnover_minor=sum(t["cash_minor"] for t in trades))
        exchange = {k: golden["market"][k] for k in ("records", "ticks", "exchange_hash", "feed_hash", "manifest_hash")}
        exchange.update(orders=broker["routed"], executions=len(trades))
        return dict(witness, business_date=golden["business_date"], instrument_id=symbol, trading=trading,
                    access=access, publication=publication, exchange=exchange, broker=broker,
                    surveillance=_reviews(golden, state),
                    settlement=_settlement(state, pin, scenario, trades, balances))
    except (OSError, KeyError, TypeError, IndexError, RecursionError) as exc:
        raise ValueError("missing or malformed journey evidence") from exc
