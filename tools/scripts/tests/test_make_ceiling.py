"""Every Make target and every script must refuse to run above DEV or SIM."""
import glob
import os
import re
import shutil
import subprocess
import tempfile
import unittest

SCRIPTS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.dirname(os.path.dirname(SCRIPTS))
FORBIDDEN = ("PROD", "PREPROD", "STAGING", "BROKER-PILOT", "VENDOR-CERT", "sim", "")


def make_targets():
    with open(os.path.join(ROOT, "Makefile"), encoding="utf-8") as handle:
        text = handle.read().replace("\\\n", " ")
    phony = set(re.search(r"^\.PHONY:(.*)$", text, re.M).group(1).split())
    rules = set(re.findall(r"^([a-z][\w-]*):", text, re.M))
    assert phony == rules, "undeclared or missing targets: %s" % (phony ^ rules)
    return sorted(rules)


class Ceiling(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="ceiling test ")
        self.addCleanup(folder.cleanup)
        self.root = folder.name
        # No sources are copied, so a target that gets past the check does no harm.
        shutil.copytree(SCRIPTS, os.path.join(self.root, "tools", "scripts"), ignore=shutil.ignore_patterns("tests", "__pycache__"))
        for name in ("Makefile", ".env.example"):
            shutil.copy(os.path.join(ROOT, name), self.root)

    def run_it(self, *command, value=None, in_file=None):
        env = {k: v for k, v in os.environ.items() if k not in ("ONEMARKET_ENV", "MAKEFLAGS", "MFLAGS", "MAKELEVEL")}
        if value is not None:
            env["ONEMARKET_ENV"] = value
        local = os.path.join(self.root, ".env.local")
        if in_file is not None:
            with open(local, "w", encoding="utf-8") as handle:
                handle.write("ONEMARKET_ENV=%s\n" % in_file)
        elif os.path.exists(local):
            os.remove(local)
        return subprocess.run(command, cwd=self.root, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)

    def refused(self, result):
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "", "the target did something before it was refused")
        self.assertIn("not permitted", result.stderr)
        self.assertNotIn("NOT_IMPLEMENTED", result.stderr)

    def test_every_target_is_refused(self):
        targets = make_targets()
        self.assertIn("down", targets)
        for target in targets:
            for value in FORBIDDEN:
                with self.subTest(target=target, value=value, source="environment"):
                    self.refused(self.run_it("make", target, value=value))
            with self.subTest(target=target, source="command line"):
                self.refused(self.run_it("make", target, "ONEMARKET_ENV=" + FORBIDDEN[0]))
            with self.subTest(target=target, source="env file"):
                self.refused(self.run_it("make", target, in_file=FORBIDDEN[0]))
            with self.subTest(target=target, source="env file behind a permitted environment"):
                self.refused(self.run_it("make", target, value="SIM", in_file=FORBIDDEN[0]))

    def test_permitted_values_reach_the_target(self):
        for value in ("DEV", "SIM", None):
            with self.subTest(value=value):
                self.assertEqual(self.run_it("make", "help", value=value).returncode, 0)
                for target, script in (("run-mvp", "cert-harness/journey.py"),
                                       ("test-crash", "cert-harness/campaign.py"),
                                       ("test-cert", "unittest discover -v -s tools/cert-harness"),
                                       ("certify", "certify.sh"), ("traceability", "cert-harness/matrix.py"),
                                       ("run-continuous", "run_continuous.py"),
                                       ("bench-local", "bench_local.py"), ("run-multi", "run_multi.py"),
                                       ("test-recovery", "unittest discover -s tools/recovery")):
                    plan = self.run_it("make", "-n", target, value=value)
                    self.assertEqual(plan.returncode, 0)
                    self.assertIn(script, plan.stdout)
                    self.assertNotIn("NOT_IMPLEMENTED", plan.stdout)

    def test_scripts_refuse_when_called_directly(self):
        scripts = sorted(glob.glob(os.path.join(self.root, "tools", "scripts", "*.sh")))
        self.assertGreater(len(scripts), 10)
        for script in scripts:
            with self.subTest(script=os.path.basename(script)):
                result = self.run_it("bash", script, value=FORBIDDEN[0])
                self.refused(result)
                self.assertEqual(result.returncode, 4)


if __name__ == "__main__":
    unittest.main()
