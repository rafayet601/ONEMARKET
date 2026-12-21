"""Exercise the private Linux launcher with local stand-ins and no installations."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


SCRIPTS = Path(__file__).resolve().parents[1]
VERIFY = "sha256sum --strict --quiet -c SHA256SUMS"
RECHECK = "make pilot-checkpoint PILOT_RUN=build/pilot/run.fresh"
STUB = r"""#!/bin/bash
set -eu
tool=${0##*/}
case "$tool" in
  uname) echo "$HOST_ARCH"; exit ;;
  id) echo "$USER_ID"; exit ;;
  python3) case "$1" in */check_env.py) exec "$INTERPRETER" -B "$@" ;; esac ;;
esac
echo "$tool $*" >>calls
case "$tool $*" in
  "make pilot-evidence")
    [[ "$PILOT_STEP_SUMMARY" = 1 && "$GITHUB_STEP_SUMMARY" = "$PWD/build/pilot-summary.md" ]]
    [[ "$SCENARIO" != empty ]] || exit 0
    mkdir -p build/pilot/run.fresh
    echo '{"complete":true}' >build/pilot/run.fresh/report.json
    if [[ "$SCENARIO" != no_summary ]]; then
      digest="$EXPECTED"
      if [[ "$SCENARIO" = stale ]]; then digest="$STALE"; fi
      printf 'Report SHA-256 `%s`\n' "$digest" >"$GITHUB_STEP_SUMMARY"
      if [[ "$SCENARIO" = duplicate ]]; then
        printf 'Report SHA-256 `%s`\n' "$digest" >>"$GITHUB_STEP_SUMMARY"
      fi
    fi
    if [[ "$SCENARIO" = multiple ]]; then mkdir build/pilot/run.other; fi
    ;;
  "sha256sum build/pilot/run.fresh/report.json") echo "$EXPECTED  $1" ;;
  "sha256sum "*"SHA256SUMS")
    if [[ "$SCENARIO" = drift && -d build/pilot ]]; then exit 2; fi
    ;;
esac
if [[ "$tool $*" = "$SCENARIO" ]]; then exit 3; fi
"""


class LinuxLauncher(unittest.TestCase):
    def launch(self, scenario="", *, env="SIM", host="Linux x86_64", uid="1000"):
        with tempfile.TemporaryDirectory(prefix="pilot kit ") as directory:
            root = Path(directory)
            scripts = root / "tools/scripts"
            scripts.mkdir(parents=True)
            for name in ("common.sh", "check_env.py", "pilot_linux.sh"):
                shutil.copy(SCRIPTS.joinpath(name), scripts)
            shutil.copy(SCRIPTS.parents[1] / ".env.example", root)
            (root / "SHA256SUMS").touch()
            if scenario == "previous":
                (root / "build/pilot/run.previous").mkdir(parents=True)
            # Restrict PATH to these tools so a missing stub cannot run a real build.
            tools = root / "bin"
            tools.mkdir()
            for name in ("dirname", "mkdir", "grep"):
                tools.joinpath(name).symlink_to(shutil.which(name))
            for name in "uname id python3 python3.12 go gcc-14 g++-14 make node sha256sum".split():
                command = tools.joinpath(name)
                command.write_text(STUB)
                command.chmod(0o700)
            settings = dict(PATH=str(tools), INTERPRETER=sys.executable, SCENARIO=scenario,
                            HOST_ARCH=host, USER_ID=uid, ONEMARKET_ENV=env,
                            EXPECTED="a" * 64, STALE="b" * 64)
            result = subprocess.run(["/bin/bash", "tools/scripts/pilot_linux.sh"], cwd=root,
                                    env=settings, capture_output=True, text=True, timeout=10)
            log = root / "calls"
            return result, log.read_text().splitlines() if log.exists() else []

    def test_only_an_ordinary_linux_sim_user_can_start(self):
        for override in (dict(env="DEV"), dict(host="Linux aarch64"), dict(uid="0")):
            with self.subTest(override=override):
                result, calls = self.launch(**override)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(calls, [])

    def test_setup_or_previous_build_stops_before_collecting(self):
        for failure in (VERIFY, "previous", "go mod download", "go mod verify", "make pilot-preflight"):
            with self.subTest(failure=failure):
                result, calls = self.launch(failure)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(calls[-1], VERIFY if failure == "previous" else failure)

    def test_missing_or_ambiguous_run_is_never_selected(self):
        for scenario in ("empty", "multiple"):
            with self.subTest(scenario=scenario):
                result, calls = self.launch(scenario)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(calls[-1], "make pilot-evidence")

    def test_complete_report_cannot_mask_collection_checkpoint_or_integrity_failure(self):
        for failure in ("make pilot-evidence", RECHECK, "drift"):
            with self.subTest(failure=failure):
                result, calls = self.launch(failure)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(calls[-3:], ["make pilot-evidence", RECHECK, VERIFY])

    def test_summary_must_bind_to_one_rechecked_report(self):
        for failure in ("no_summary", "stale", "duplicate"):
            with self.subTest(failure=failure):
                result, calls = self.launch(failure)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(RECHECK, calls)
                self.assertIn("summary digest", result.stderr)
                self.assertNotIn("Retain build/", result.stdout)

    def test_pinned_setup_then_fresh_collection_and_recheck(self):
        result, calls = self.launch()
        self.assertEqual(result.returncode, 0, result.stderr)
        install = "python3 -m pip install --require-hashes --only-binary=:all: "
        self.assertEqual(calls, [
            VERIFY, "python3.12 -m venv build/venv",
            install + "-r tools/scripts/requirements.txt -r tools/scripts/requirements-ci.txt",
            install + "--no-deps --target build/md-python -r tools/replayctl/requirements.txt",
            install + "--no-deps -r dashboard/requirements-markets.txt",
            "go mod download", "go mod verify", "make bootstrap", "make pilot-preflight",
            "python3 -B -m unittest discover -s tools/scripts/tests",
            "make pilot-evidence", RECHECK, VERIFY, "sha256sum build/pilot/run.fresh/report.json",
        ])
