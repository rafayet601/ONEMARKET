"""SYNTHETIC_REFERENCE. Exercise real local writers, lost replies and gross settlement."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import tempfile
import threading
from typing import NamedTuple
import unittest

ROOT = Path(__file__).resolve().parents[2]
FIX = ROOT / "tests/fixtures"
OPENING = FIX / "sim/portfolio.json"
SESSION = ROOT / "build/tools/sessionctl"
SETTLE = ROOT / "build/tools/settleportfolio"
ENV = dict(os.environ, ONEMARKET_ENV="SIM")
X, Y = 123456, 123457


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def request(account, key, symbol, action, quantity, target=0):
    return dict(account=account, key=key, instrument_id=symbol, automated=False, action=action,
                price_ticks=0 if target else 1000, qty_units=quantity, target_order=target)


def balances(quantity, held):
    def account(name, cash, x, y, hold=0):
        return dict(account=name, cash_minor=cash, held_minor=hold, shares=[x, y], reserved=[0, 0])

    return [account("A", 80000 - 1000 * quantity, 20, quantity, held), account("B", 20000, 40, 0),
            account("C", 1000 * quantity, 0, 60 - quantity)]


def archive_bytes(directory):
    return {path.name: path.read_bytes() for path in directory.iterdir()}


def invoke(binary, archive, *args):
    return subprocess.check_output([binary, OPENING, archive, *args], cwd=ROOT, env=ENV, timeout=15)


class Reference(NamedTuple):
    replies: list
    files: dict
    receipts: Path
    report: bytes


class PortfolioRecovery(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="portfolio recovery ")
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.archive = self.base / "interrupted"
        buy = request("A", "buy-a", X, "BUY", 60)
        self.partial = self.wave("partial", False, [
            buy, request("A", "double-spend", Y, "BUY", 60),
            request("B", "wrong-symbol", Y, "SELL", 20), request("B", "partial", X, "SELL", 20)])
        self.close = {qty: self.wave(f"close-{qty}", True, [
            buy, request("A", "cancel-a", X, "CANCEL", 0, 1),
            request("A", "buy-b", Y, "BUY", qty), request("C", "sell-b", Y, "SELL", qty)])
            for qty in (40, 60)}

    def wave(self, name, close, requests):
        path = self.base / (name + ".json")
        path.write_bytes(canonical(dict(kill=False, close=close, requests=requests)))
        return path

    def reference(self, qty):
        # Both alternate closes must be valid in isolation. Independently check
        # the economics before treating the uncontested bytes as the oracle.
        archive = self.base / f"reference-{qty}"
        replies = invoke(SESSION, archive, "GENESIS", self.partial, self.close[qty]).splitlines(keepends=True)
        self.assertEqual(len(replies), 2)
        previous = "GENESIS"
        rules = json.loads((FIX / "sim/risk.json").read_bytes())
        decisions = [[("ROUTED", 1), ("INSUFFICIENT_CASH", 0), ("INSUFFICIENT_SHARES", 0), ("ROUTED", 2)],
                     [("ROUTED", 1), ("CANCELED", 1), ("ROUTED", 1), ("ROUTED", 2)]]
        files = {}
        for i, reply in enumerate(replies):
            ack = json.loads(reply)
            record = ack["record"]
            wave = json.loads((self.partial, self.close[qty])[i].read_bytes())
            self.assertEqual(record["wave"], wave)
            self.assertEqual(record["label"], "SYNTHETIC_REFERENCE")
            self.assertEqual((record["sequence"], record["previous"], record["live_orders"], record["killed"]),
                             (i + 1, previous, 1 - i, False))
            self.assertEqual(record["accounts"], balances(0, 40000) if i == 0 else balances(qty, 0))
            self.assertEqual(record["decisions"], [
                dict(status=status, order_id=order, retry=(i == 1 and j == 0),
                     rule_set_id="sha256:" + digest(canonical(dict(rules, instrument_id=req["instrument_id"]))))
                for j, (req, (status, order)) in enumerate(zip(wave["requests"], decisions[i]))])
            symbol = (X, Y)[i]
            self.assertEqual(record["trades"], [dict(id=f"C-{symbol}-2-1", instrument_id=symbol,
                             buy_order_id=1, sell_order_id=2, price_ticks=1000, qty_units=(20, qty)[i])])
            raw = canonical(record)
            files[f"{i+1:08d}.json"] = raw
            previous = digest(raw)
            self.assertEqual(ack["head"], previous)
        self.assertEqual(archive_bytes(archive), files)
        receipts, report = self.settlement_reference(archive, previous, qty)
        self.assertEqual(archive_bytes(archive), files)
        return Reference(replies, files, receipts, report)

    def settlement_reference(self, archive, head, qty):
        scenario = json.loads((FIX / "posttrade/continuous.json").read_bytes())
        if qty == 60:
            self.assertEqual(head, scenario["head"])
        else:
            scenario["head"] = head
            for receipt in scenario["receipts"]:
                if receipt["trade_id"] == f"C-{Y}-2-1":
                    if receipt["leg"] == "CASH":
                        receipt["cash_minor"] = 1000 * qty
                    else:
                        receipt["qty_units"] = qty
        path = self.base / f"receipts-{qty}.json"
        path.write_bytes(canonical(scenario))
        report = invoke(SETTLE, archive, head, path)
        result = json.loads(report)
        state = result["state"]
        self.assertEqual(result["state_hash"], digest(canonical(state)))
        if qty == 60:
            self.assertEqual(result["state_hash"], "dd5e0fb001ca6f2abaecd14b8d5df2ea7d7fd44d143cce542153b3cb50c06998")
        self.assertEqual((state["head"], state["scenario_hash"]), (head, digest(path.read_bytes())))
        obligations = []
        for symbol, quantity, seller, due in ((X, 20, "B", "2026-12-15"), (Y, qty, "C", "2026-12-16")):
            trade_id = f"C-{symbol}-2-1"
            trade = dict(source="exchange-sim", business_date="2026-12-12", trade_id=trade_id,
                         instrument_id=symbol, buy_order_id=1, sell_order_id=2, price_ticks=1000, qty_units=quantity)
            obligations.append(dict(obligation_id=f"{head}/exchange-sim/2026-12-12/{trade_id}", trade=trade,
                                    status="SETTLED", buyer="A", seller=seller, currency="BDT", due_date=due,
                                    bank_stub="READY", depository_stub="READY", cash_minor=1000 * quantity))
        positions = [dict(account=row["account"], trade_cash_minor=row["cash_minor"],
                          settled_cash_minor=row["cash_minor"], holdings=[
                              dict(instrument_id=symbol, trade_qty_units=q, settled_qty_units=q)
                              for symbol, q in zip((X, Y), row["shares"])]) for row in balances(qty, 0)]
        self.assertEqual(state["ledger"], dict(obligations=obligations, positions=positions,
                                               reconciled=True, settled=2, pending=0, exceptions=[]))
        return path, report

    def verify_closed(self, qty, reference):
        head = json.loads(reference.replies[1])["head"]
        self.assertEqual(archive_bytes(self.archive), reference.files)
        self.assertEqual(invoke(SESSION, self.archive, head), reference.replies[1])
        retry = invoke(SESSION, self.archive, "GENESIS", self.partial, self.close[qty])
        self.assertEqual(retry, b"".join(reference.replies))
        self.assertEqual(invoke(SETTLE, self.archive, head, reference.receipts), reference.report)
        self.assertEqual(archive_bytes(self.archive), reference.files)

    def compete(self, quantities):
        references = {qty: self.reference(qty) for qty in sorted(set(quantities))}
        first = invoke(SESSION, self.archive, "GENESIS", self.partial)
        for reference in references.values():
            self.assertEqual(first, reference.replies[0])
        prior = json.loads(first)["head"]
        # Both processes must be live against the same pinned prefix before
        # either can commit. No sleep, scheduling assumption or preferred winner.
        writers = []
        try:
            gate = os.open(self.archive, os.O_RDONLY | os.O_DIRECTORY)
            try:
                fcntl.flock(gate, fcntl.LOCK_EX)
                for qty in quantities:
                    writers.append(subprocess.Popen([SESSION, OPENING, self.archive, prior, self.close[qty]],
                                                    cwd=ROOT, env=ENV, stdout=subprocess.PIPE, stderr=subprocess.PIPE))
                self.assertTrue(all(p.poll() is None for p in writers))
            finally:
                os.close(gate)
            results = [p.communicate(timeout=15) for p in writers]
        finally:
            for p in writers:
                if p.poll() is None:
                    p.kill()
                    p.communicate(timeout=15)
        codes = [p.returncode for p in writers]
        self.assertEqual(sorted(codes), [0, 1] if len(references) == 2 else [0, 0], results)
        for qty, code, (out, err) in zip(quantities, codes, results):
            if code:
                self.assertEqual(out, b"")
                self.assertIn(b"stale head or conflicting retry", err)
            else:
                self.assertEqual(out, references[qty].replies[1])
        winner = quantities[codes.index(0)]
        self.verify_closed(winner, references[winner])

    def test_conflicting_writers_only_one_suffix_commits(self):
        self.compete((40, 60))

    def test_identical_writers_share_one_commit_and_receipt(self):
        self.compete((60, 60))

    def lose_ack(self, *args):
        # The reply channel has no reader before exec. The first write is
        # guaranteed to fail after publication, regardless of process speed.
        reader, writer = os.pipe()
        os.close(reader)
        with os.fdopen(writer, "wb") as closed_peer:
            proc = subprocess.run([SESSION, OPENING, self.archive, *args], cwd=ROOT, env=ENV,
                                  stdout=closed_peer, stderr=subprocess.PIPE, timeout=15)
        if proc.returncode != -signal.SIGPIPE:
            self.assertEqual(proc.returncode, 1)
            self.assertIn(b"broken pipe", proc.stderr)

    def test_reply_loss_interrupts_batch_and_restart_recovers_exactly_once(self):
        reference = self.reference(60)
        self.lose_ack("GENESIS", self.partial, self.close[60])
        self.assertEqual(archive_bytes(self.archive), {"00000001.json": reference.files["00000001.json"]})
        first = invoke(SESSION, self.archive, "GENESIS", self.partial)
        self.assertEqual(first, reference.replies[0])
        prior = json.loads(first)["head"]
        self.lose_ack(prior, self.close[60])
        self.assertEqual(archive_bytes(self.archive), reference.files)
        # A retry with a matching first wave and divergent second wave cannot
        # acknowledge even the matched prefix.
        conflict = subprocess.run([SESSION, OPENING, self.archive, "GENESIS", self.partial, self.close[40]],
                                  cwd=ROOT, env=ENV, capture_output=True, timeout=15)
        self.assertEqual((conflict.returncode, conflict.stdout), (1, b""))
        self.assertIn(b"stale head or conflicting retry", conflict.stderr)
        self.assertEqual(archive_bytes(self.archive), reference.files)
        self.assertEqual(invoke(SESSION, self.archive, prior, self.close[60]), reference.replies[1])
        self.verify_closed(60, reference)

    def test_stream_close_releases_writer_with_input_open(self):
        reference = self.reference(60)
        head = "GENESIS"
        with subprocess.Popen([SESSION, OPENING, self.archive, head, "--stream"], cwd=ROOT, env=ENV,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
            watchdog = threading.Timer(15, proc.kill)
            watchdog.start()
            try:
                self.assertEqual(json.loads(proc.stdout.readline()), {"ready": head})
                for path, expected in zip((self.partial, self.close[60]), reference.replies):
                    proc.stdin.write(canonical(dict(previous=head, wave=json.loads(path.read_bytes()))) + b"\n")
                    proc.stdin.flush()
                    response = json.loads(proc.stdout.readline())
                    self.assertEqual(response["ack"], json.loads(expected))
                    head = response["ack"]["head"]
                # Do not send EOF. Closure must release the writer independently.
                self.assertEqual(proc.wait(timeout=10), 0)
                self.assertEqual(proc.stdout.read(), b"")
            finally:
                watchdog.cancel()
                if proc.poll() is None:
                    proc.kill()
                watchdog.join()
        self.verify_closed(60, reference)
