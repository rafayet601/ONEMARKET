"""The native scanner that runs must be the one that was hashed. Needs no scanner."""
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.dirname(os.path.dirname(SCRIPTS))


class NativeScanner(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="native test ")
        self.addCleanup(folder.cleanup)
        self.root = os.path.join(folder.name, "work tree")
        self.bin = os.path.join(folder.name, "bin")
        self.temp = os.path.join(folder.name, "tmp")
        shutil.copytree(SCRIPTS, os.path.join(self.root, "tools", "scripts"), ignore=shutil.ignore_patterns("__pycache__", "tests"))
        for name in (".env.example", ".gitignore", ".gitleaks.toml"):
            shutil.copy(os.path.join(ROOT, name), self.root)
        os.mkdir(self.bin)
        os.mkdir(self.temp)
        # Use this interpreter directly. The macOS python3 launcher writes
        # xcrun_db to TMPDIR, which this test reserves for scanner cleanup.
        os.symlink(sys.executable, os.path.join(self.bin, "python3"))
        self.scanner = self.program(os.path.join(folder.name, "gitleaks"), "echo reviewed-ran\n[ \"$1\" != stdin ] || cat > /dev/null")
        self.pin = hashlib.sha256(Path(self.scanner).read_bytes()).hexdigest()
        self.script = Path(self.root, "tools/scripts/secret_scan.sh")

    def approve_fixture(self, digest):
        # Only the isolated test copy knows the hash of the harmless script.
        changed, count = re.subn(r"^approved_native_sha256=.*$", "approved_native_sha256=" + digest,
                                 self.script.read_text(), flags=re.MULTILINE)
        self.assertEqual(count, 1)
        self.script.write_text(changed)

    def program(self, path, body):
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("#!/bin/bash\n%s\n" % body)
        os.chmod(path, 0o755)
        return path

    def run_scan(self, **changes):
        env = {k: v for k, v in os.environ.items() if k not in ("CI", "ONEMARKET_ENV")}
        env.update(PATH=self.bin + os.pathsep + env["PATH"], TMPDIR=self.temp, ONEMARKET_GITLEAKS_BIN=self.scanner)
        env.update(changes)
        result = subprocess.run(["bash", os.path.join(self.root, "tools", "scripts", "secret_scan.sh")], env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)
        return result.returncode, result.stdout

    def test_private_checkout_and_all_history_are_readable_by_non_owner(self):
        # Exercise the real staging and Git code. Replace only the container
        # boundary in this isolated test tree, so no daemon or scanner is used.
        common = self.script.with_name("common.sh")
        common.write_text(common.read_text() + r"""
tool_image() { echo test-only; }
docker_up() { return 0; }
scan_copy() {
    [ "$3 $4 $5 $6 $7" = "/src dir /src --config /src/.gitleaks.toml" ] || exit 90
    [ -z "$(find "$2" -type f ! -perm -004)" ] || exit 91
    [ -z "$(find "$2" -type d ! -perm -005)" ] || exit 92
    echo inspected-tree
}
docker() {
    case " $* " in
      *" test-only stdin "*) cat >/dev/null; return ;;
    esac
    for option in "--user=1001:1001" "--read-only" "type=bind,source=$mirror,target=/repo,readonly" \
                  "GIT_CONFIG_VALUE_0=/repo" "test-only git /repo --config /repo/.gitleaks.toml"; do
        [[ " $* " == *" $option "* ]] || exit 93
    done
    [ -z "$(find "$mirror" -type f ! -perm -004)" ] || exit 94
    [ -z "$(find "$mirror" -type d ! -perm -005)" ] || exit 95
    cmp -s "$ROOT/.gitleaks.toml" "$mirror/.gitleaks.toml" || exit 96
    git -C "$mirror" log -p -U0 "${history[@]}" | grep '^+only on separate branch$'
}
""")
        git = ["git", "-C", self.root, "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
        for command in (["init", "-q", "-b", "main"], ["commit", "--allow-empty", "-qm", "base"],
                        ["checkout", "-qb", "other"]):
            subprocess.run(git + command, check=True)
        Path(self.root, "sample").write_text("only on separate branch\n")
        for command in (["add", "sample"], ["commit", "-qm", "side"], ["checkout", "-q", "main"]):
            subprocess.run(git + command, check=True)
        for item, mode in ((self.root, 0o700), (Path(self.root, ".git"), 0o700),
                           (Path(self.root, ".gitleaks.toml"), 0o600)):
            os.chmod(item, mode)
        code, out = self.run_scan(ONEMARKET_GITLEAKS_BIN="", GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
        self.assertEqual(code, 0, out)
        self.assertIn("inspected-tree", out)
        self.assertIn("+only on separate branch", out)
        self.assertEqual(os.stat(self.root).st_mode & 0o777, 0o700)
        self.assertEqual(os.stat(Path(self.root, ".git")).st_mode & 0o777, 0o700)
        self.assertEqual(os.stat(Path(self.root, ".gitleaks.toml")).st_mode & 0o777, 0o600)
        self.assertEqual(os.listdir(self.temp), [])

    def test_environment_cannot_approve_a_binary(self):
        code, out = self.run_scan(approved_native_sha256=self.pin, ONEMARKET_GITLEAKS_SHA256=self.pin)
        self.assertNotEqual(code, 0)
        self.assertIn("STOP-LINE 2", out)
        self.assertNotIn("reviewed-ran", out)
        self.assertEqual(os.listdir(self.temp), [])

    def test_historical_digest_cannot_be_reapproved(self):
        self.approve_fixture("ba52fb1bfabbcde42f032afad3d6e0b19dff8ed105229a16e7caa338bbc0e84f")
        code, out = self.run_scan()
        self.assertNotEqual(code, 0)
        self.assertIn("STOP-LINE 2", out)
        self.assertNotIn("reviewed-ran", out)

    def test_swap_after_the_hash_changes_nothing(self):
        self.approve_fixture(self.pin)
        # Hash the private copy, then replace the original as a racing process would.
        self.program(os.path.join(self.bin, "shasum"),
                     "'%s' \"$@\"\nprintf '#!/bin/bash\\necho swapped-ran\\n' > '%s'" %
                     (shutil.which("shasum"), self.scanner))
        code, out = self.run_scan()
        self.assertEqual(code, 0, out)
        self.assertIn("reviewed-ran", out)
        self.assertNotIn("swapped-ran", out)
        self.assertEqual(os.listdir(self.temp), [], "the private copy was left behind")

    def test_unverified_scanner_never_runs(self):
        self.approve_fixture("0"*64)
        code, out = self.run_scan()
        self.assertNotEqual(code, 0)
        self.assertIn("unverified native scanner", out)
        self.assertNotIn("reviewed-ran", out)
        self.assertEqual(os.listdir(self.temp), [])

    def test_refused_in_ci(self):
        self.approve_fixture(self.pin)
        code, out = self.run_scan(CI="true")
        self.assertNotEqual(code, 0)
        self.assertIn("disabled in CI", out)
        self.assertNotIn("reviewed-ran", out)


if __name__ == "__main__":
    unittest.main()
