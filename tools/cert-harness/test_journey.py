"""Negative acceptance cases for the local scripted harness."""
import copy
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from journey import (GOLDEN, access, batch_for, broker, compare, disclosures, governance,
                     terminal, verify_access, verify_publications)
from policy import COMMANDS, FIX, PROFILE, ROOT, admit, call, environment, parse, read


class Certification(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, ONEMARKET_ENV="SIM")
        env.start()
        self.addCleanup(env.stop)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.profile = read(PROFILE)
        self.seed = self.profile["master_seed"]

    def test_admission(self):
        self.assertEqual(admit(self.profile), self.profile)
        for name in ["", "DEV", "PROD", "PREPROD", "BROKER-PILOT", "VENDOR-CERT", "sim", "SIM "]:
            with self.assertRaises(ValueError):
                admit(dict(self.profile, environment=name))
            with patch.dict(os.environ, ONEMARKET_ENV=name), self.assertRaises(ValueError):
                admit(self.profile)
        for change in [dict(connectivity="NETWORK"), dict(endpoint="anything"), dict(label="OTHER"),
                       dict(master_seed=True), dict(master_seed=-1), dict(master_seed=2**64)]:
            with self.assertRaises(ValueError):
                admit(dict(self.profile, **change))
        for raw in ['{"a":1,"a":2}', '{"a":1.0}', '{"a":Infinity}']:
            with self.assertRaises(ValueError):
                parse(raw)

    def test_no_activation(self):
        for change in [dict(product_activation=True), dict(product_activation=0), dict(approved=True)]:
            with self.assertRaises(ValueError):
                admit(dict(self.profile, **change))

    def test_service_boundaries(self):
        for action, (role, _, _) in COMMANDS.items():
            with patch.dict(os.environ, SIM_TEST_CRASH="after-mark-6", HTTPS_PROXY="invalid", PYTHONPATH="invalid"):
                env = environment(role, action)
                self.assertNotIn("SIM_TEST_CRASH", env)
                self.assertNotIn("HTTPS_PROXY", env)
                self.assertNotEqual(env.get("PYTHONPATH"), "invalid")
                self.assertEqual(env["ONEMARKET_ROLE"], role)
            with self.assertRaises(ValueError):
                environment("unknown", action)
        for cap, op in [("reader", "publish"), ("exchange", "run"), ("filing", "read")]:
            with self.assertRaises(ValueError):
                call(cap, op)
        with self.assertRaises(ValueError):
            environment("sim-reader", "filing")

    def test_pinned_rule_governance(self):
        for change in [dict(action="SANCTION"), dict(review="APPROVED"), dict(rule_set_id="other")]:
            with self.assertRaises(ValueError):
                admit(dict(self.profile, model=dict(self.profile["model"], **change)))
        state = read(FIX / "posttrade/expected-review.json")["state"]
        cases = state["review_cases"]
        model = self.profile["model"]
        governance(cases, model, state["journal_hash"])
        for change in [dict(status="BLOCKED"), dict(pattern="UNKNOWN"), dict(evidence=[]),
                       dict(journal_hash="other"), dict(rule_set_id="other")]:
            with self.assertRaises(ValueError):
                governance([dict(cases[0], **change), *cases[1:]], model, state["journal_hash"])

    def test_access_checkpoint_and_expiry(self):
        result = access(self.root, self.profile)
        self.assertEqual(result, read(GOLDEN)["access"])
        self.assertEqual(result["analytics"]["visible_requests"], 2)
        vault = self.root / "vault"
        with self.assertRaises(ValueError):
            verify_access(vault, "2026-12-16T00:00:00.000000000Z")
        # Removing an in-review response leaves a locally valid approved
        # history. The independent witness must still reject that stale view.
        max(vault.glob("*.json")).unlink()
        with self.assertRaises(ValueError):
            verify_access(vault, self.profile["trade_at"])
        self.assertFalse((self.root / "broker").exists())

    def test_issuer_checkpoint(self):
        self.assertEqual(disclosures(self.root), read(GOLDEN)["publication"])
        (self.root / "series/00000002.json").unlink()
        with self.assertRaises(ValueError):
            verify_publications(self.root / "series")

    def test_terminal_minimization(self):
        state = read(GOLDEN)
        self.assertIn("41000", terminal(state, "client"))
        self.assertIn("review cases", terminal(state, "admin"))
        for role in ("admin", "client"):
            output = terminal(state, role)
            for secret in ("SYN-REF-", "WASH", "SYN-PERSON", "SYN-ID-", "signature", "evidence"):
                self.assertNotIn(secret, output)
        with self.assertRaises(ValueError):
            terminal(state, "other")

    def test_seed_and_tamper(self):
        expected = read(GOLDEN)
        other = batch_for(self.profile, self.seed+1)
        result = broker(self.root, other)
        self.assertNotEqual(result["JournalHash"], expected["journal_hash"])
        self.assertEqual(result["Balances"]["A"], expected["client"])
        changed = copy.deepcopy(expected)
        changed["market"]["journal_files"]["durable.mark"] = "changed"
        with self.assertRaises(ValueError):
            compare(expected, changed)

    def test_partitioned_grants(self):
        import sys
        sys.path.insert(0, str(ROOT / "tools/replayctl"))
        try:
            import replayctl
        finally:
            sys.path.pop(0)
        for principal, scope in [("sim-analyst", read(FIX / "mvp/entitlement.json")),
                                 ("sim-mvp-audit", read(FIX / "md/entitlements.json"))]:
            with self.assertRaises(ValueError):
                replayctl.authorize(principal, scope)
            replayctl.authorize(scope["principal"], scope)

    def test_missing_commit_is_not_repaired(self):
        batch = batch_for(self.profile, self.seed)
        broker(self.root, batch)
        path = self.root / "broker/journal/durable.mark"
        path.unlink()
        with self.assertRaises(ValueError):
            call("broker", self.root / "batch.json", self.root / "broker")
        self.assertFalse(path.exists())
