"""gen-contracts must run both checks and fail if either one fails."""
import os
import shutil
import subprocess
import tempfile
import unittest

SCRIPTS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.dirname(os.path.dirname(SCRIPTS))


class GenContracts(unittest.TestCase):
    def run_it(self, schemactl, generator):
        with tempfile.TemporaryDirectory(prefix="contracts test ") as root:
            shutil.copytree(SCRIPTS, os.path.join(root, "tools", "scripts"), ignore=shutil.ignore_patterns("tests", "__pycache__"))
            shutil.copy(os.path.join(ROOT, ".env.example"), root)
            os.makedirs(os.path.join(root, "tools", "schemactl", "testdata"))
            go = os.path.join(root, "go")
            for path, text in (
                ("tools/schemactl/main.go", ""),
                ("tools/schemactl/testdata/gen_vectors.py", "import sys\nprint('generator', sys.argv[1:])\nsys.exit(%d)\n" % generator),
                ("go", '#!/bin/bash\nif [ "$1" = env ]; then echo go9.9; else echo "schemactl $*"; exit %d; fi\n' % schemactl),
            ):
                with open(os.path.join(root, path), "w", encoding="utf-8") as handle:
                    handle.write(text)
            os.chmod(go, 0o755)
            env = {k: v for k, v in os.environ.items() if k != "ONEMARKET_ENV"}
            result = subprocess.run(["bash", os.path.join(root, "tools", "scripts", "gen_contracts.sh")], env=dict(env, GO=go),
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)
            self.assertIn("schemactl run ./tools/schemactl check", result.stdout)
            self.assertIn("generator ['--check']", result.stdout)
            return result.returncode

    def test_exit_code(self):
        self.assertEqual(self.run_it(0, 0), 0)
        for codes in ((1, 0), (0, 1), (1, 1)):
            with self.subTest(codes=codes):
                self.assertNotEqual(self.run_it(*codes), 0)


if __name__ == "__main__":
    unittest.main()
