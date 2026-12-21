"""Exercise verify.sh control flow without a daemon or a scanner."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1]


class VerifyDependencies(unittest.TestCase):
    def test_scan_needs_a_successful_new_sbom(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            shutil.copy(SCRIPTS / "verify.sh", root)
            (root / "common.sh").write_text('set -eu\nSCRIPTS="$PWD"\ndie() { exit 1; }\n')
            # A previous output must never substitute for a failed SBOM build.
            (root / "build/sbom").mkdir(parents=True)
            (root / "build/sbom/onemarket.cdx.json").write_text("{}")
            for cmd in ("python3", "make", "ctest"):
                binary = root.joinpath(cmd)
                binary.write_text("#!/bin/sh\nexit 0\n")
                binary.chmod(0o700)
            for name in ("bootstrap", "lint", "gen_contracts", "seed_synthetic", "run_sim", "test",
                         "build", "secret_scan", "sbom", "vuln_scan"):
                root.joinpath(name + ".sh").write_text(
                    'echo "$0" >> calls\n' + ('exit "$SBOM_RESULT"\n' if name == "sbom" else 'exit 0\n'))
            for code in (1, 3, 0):
                with self.subTest(code=code):
                    (root / "calls").write_text("")
                    env = dict(PATH=temp + os.pathsep + "/usr/bin:/bin", SBOM_RESULT=str(code))
                    run = subprocess.run(["bash", "verify.sh"], cwd=root, env=env,
                                         capture_output=True, text=True, check=False)
                    self.assertEqual(run.returncode, code, run.stderr)
                    calls = (root / "calls").read_text()
                    self.assertIn("secret_scan.sh", calls)
                    self.assertIn("sbom.sh", calls)
                    self.assertEqual("vuln_scan.sh" in calls, code == 0)
                    self.assertEqual("fresh SBOM required" in run.stdout, code != 0)
