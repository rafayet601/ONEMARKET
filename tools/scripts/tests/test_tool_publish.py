"""Exercise build.sh in a disposable project. All compiler commands are functions."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


SCRIPTS = Path(__file__).resolve().parents[1]
PACKAGES = "onemarket/tools/sessionctl\nonemarket/go/demo\nonemarket/tools/receiptctl"
STUBS = r'''
set -euo pipefail
die() { echo "$*" >&2; exit 1; }
cmake() { :; }
resolve_go() { GO=compiler; }
compiler() {
  if [ "$1" = list ]; then printf '%s\n' "$PACKAGES"; return; fi
  [ "$1" = build ] || die "unexpected command"
  if [ "$4" = ./... ]; then return; fi
  [ "$4" = -o ] || die "expected a single output"
  # A reader must see both old files all the way through the final compilation.
  if [ "$MODE" != first ]; then
    [ "$(cat build/tools/sessionctl)" = prior ] || die "missing previous executable"
    [ -f build/tools/retired ] || die "stale tool disappeared before success"
  fi
  if [ "$6" = onemarket/tools/receiptctl ]; then
    case "$MODE" in
      failure) echo partial > "$5"; return 17 ;;
      missing) return 0 ;;
      empty) : > "$5"; chmod 700 "$5"; return ;;
      link) ln -s "$PWD/outside" "$5"; return ;;
      interrupt) kill -TERM "$$"; return ;;
    esac
  fi
  printf '%s' "$6" > "$5"
  chmod 700 "$5"
}
'''


class ToolPublication(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="tool publication ")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        shutil.copyfile(SCRIPTS / "build.sh", self.root / "build.sh")
        (self.root / "common.sh").write_text(STUBS)
        self.build = self.root / "build"
        self.tools = self.build / "tools"
        self.tools.mkdir(parents=True)
        self.current = self.tools / "sessionctl"
        self.current.write_text("prior")
        self.current.chmod(0o700)
        (self.tools / "retired").write_text("obsolete")
        (self.build / "release").mkdir()
        (self.build / "release/compile_commands.json").write_text("[]")
        self.outside = self.root / "outside"
        self.outside.write_text("untouched")
        self.outside.chmod(0o700)

    def publish(self, mode="success", packages=PACKAGES):
        result = subprocess.run(["bash", "build.sh", "release"], cwd=self.root,
                                env=dict(PATH=os.environ["PATH"], PACKAGES=packages, MODE=mode),
                                capture_output=True, text=True, timeout=10)
        self.assertFalse(list(self.build.glob(".tools.*")), result.stderr)
        self.assertEqual(self.outside.read_text(), "untouched")
        return result

    def test_old_reader_finishes_new_reader_sees_complete_tools(self):
        with self.current.open() as old:
            result = self.publish()
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(old.read(), "prior")
            self.assertNotEqual(os.fstat(old.fileno()).st_ino, self.current.stat().st_ino)
        self.assertEqual({p.name for p in self.tools.iterdir()}, {"sessionctl", "receiptctl"})
        for tool in self.tools.iterdir():
            self.assertEqual(tool.read_text(), "onemarket/tools/" + tool.name)
            self.assertTrue(os.access(tool, os.X_OK))
        self.assertEqual((self.build / "go/demo").read_text(), "onemarket/go/demo")

    def test_failed_or_invalid_output_keeps_every_previous_tool(self):
        for mode in ("failure", "missing", "empty", "link", "interrupt", "duplicate"):
            with self.subTest(mode=mode):
                packages = PACKAGES + "\nonemarket/tools/other/sessionctl" if mode == "duplicate" else PACKAGES
                result = self.publish(mode, packages)
                self.assertNotEqual(result.returncode, 0)
                if mode == "failure":
                    self.assertEqual(result.returncode, 17, result.stderr)
                self.assertEqual(self.current.read_text(), "prior")
                self.assertEqual((self.tools / "retired").read_text(), "obsolete")
                self.assertFalse((self.tools / "receiptctl").exists())

    def test_first_install_and_empty_tool_set(self):
        shutil.rmtree(self.tools)
        result = self.publish("first")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(self.current.is_file())
        result = self.publish(packages="")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(list(self.tools.iterdir()))

    def test_destination_links_cannot_redirect_install_or_cleanup(self):
        (self.tools / "receiptctl").symlink_to(self.outside)
        self.assertNotEqual(self.publish().returncode, 0)
        self.assertEqual(self.current.read_text(), "prior")
        moved = self.root / "other tools"
        self.tools.rename(moved)
        self.tools.symlink_to(moved, target_is_directory=True)
        self.assertNotEqual(self.publish().returncode, 0)
        self.assertEqual((moved / "sessionctl").read_text(), "prior")
        self.assertTrue((moved / "retired").is_file())
