"""One build is scanned and attested, and the job that signs runs nothing else."""
from contextlib import redirect_stdout
import hashlib
from io import StringIO
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import yaml

SCRIPTS = Path(__file__).resolve().parents[1]
ROOT = SCRIPTS.parents[1]
sys.path.insert(0, str(SCRIPTS))
import artifact_hashes  # noqa: E402
import pilot_evidence as pilot
import secret_controls


def sha256(data):
    return hashlib.sha256(data).hexdigest()


class Workflow(unittest.TestCase):
    def setUp(self):
        with open(ROOT / ".github/workflows/ci.yml", encoding="utf-8") as handle:
            self.jobs = yaml.safe_load(handle)["jobs"]

    def scripts(self, job):
        return [step["run"] for step in self.jobs[job]["steps"] if "run" in step]

    def actions(self, job):
        return [step["uses"].split("@")[0] for step in self.jobs[job]["steps"] if "uses" in step]

    def test_dashboard_acceptance_runs_after_sim_and_blocks_build_on_failure(self):
        steps = self.jobs["build"]["steps"]
        run = "make test-dashboard"
        self.assertLess(self.scripts("build").index("make certify"), self.scripts("build").index(run))
        self.assertIn({"run": run}, steps)
        self.assertIn("step dashboard make test-dashboard\n", (SCRIPTS / "verify.sh").read_text())

    def pilot_step(self):
        (step,) = [s for s in self.jobs["build"]["steps"] if "make pilot-evidence" in s.get("run", "")]
        self.assertNotIn("if", step)
        self.assertNotIn("continue-on-error", step)
        return step["run"]

    def test_linux_restart_and_real_browser_reconnect_are_required(self):
        steps = self.scripts("build")
        run = self.pilot_step()
        self.assertLess(steps.index("make test-dashboard"), steps.index(run))
        install = "python3 -m pip install --require-hashes --no-deps --only-binary=:all: -r dashboard/requirements-markets.txt"
        self.assertLess(run.index(install), run.index("make pilot-evidence"))
        self.assertRegex((ROOT / "Makefile").read_text(), r"(?m)^pilot-evidence: dashboard\n\s+@.*ONEMARKET_TEST_LOOPBACK=1 .*pilot_evidence\.py$")
        checks = [name for name, _, _ in pilot.stages()]
        self.assertEqual(checks, ["test-api-loopback", "test-practice-loopback", "test-browser-offline",
                                  "test-markets-loopback", "test-markets-browser", "test-linux-recovery"])
        for check in checks + ["test-browser", "test-pilot"]:
            self.assertNotIn(check, "\n".join(steps))

    def run_pilot_step(self, folder, install=0, collect=0, report="yes", scenario=""):
        # Exercise the actual Bash step with a stand-in for each external command.
        stub = r"""
        python3() { return "$INSTALL"; }
        if ! command -v sha256sum >/dev/null; then
          sha256sum() { "$PYTHON" -c 'import sys, hashlib; print(hashlib.sha256(sys.stdin.buffer.read()).hexdigest(), " -")'; }
        fi
        make() {
          if [ "$1" = pilot-checkpoint ]; then
            echo "$*" >> rechecked
            echo "private details" >&2
            [ "$SCENARIO" != failure ]
            return
          fi
          [ "$*" = pilot-evidence ] && [ "$PILOT_STEP_SUMMARY" = 1 ] || return 98
          echo called >> calls
          if [ "$REPORT" = yes ]; then
            printf 'fresh summary\nReport SHA-256 `%s`\n' "$HASH" >> "$GITHUB_STEP_SUMMARY"
            if [ "$SCENARIO" = duplicate ]; then
              printf 'Report SHA-256 `%s`\n' "$HASH" >> "$GITHUB_STEP_SUMMARY"
            fi
          fi
          if [ "$SCENARIO" != missing ]; then
            mkdir -p build/pilot/run.new
            echo current > build/pilot/run.new/report.json
          fi
          if [ "$SCENARIO" = multiple ]; then mkdir build/pilot/run.other; fi
          if [ "$SCENARIO" = drift ]; then echo changed > build/pilot/run.new/report.json; fi
          return "$COLLECT"
        }
        """
        summary = Path(folder, "summary")
        summary.write_text("stale summary")
        env = dict(os.environ, GITHUB_STEP_SUMMARY=str(summary), REPORT=report, PYTHON=sys.executable,
                   HASH=sha256(b"current\n"), INSTALL=str(install), COLLECT=str(collect), SCENARIO=scenario)
        result = subprocess.run(["bash", "-e", "-o", "pipefail", "-c", stub + self.pilot_step()],
                                cwd=folder, env=env, capture_output=True, text=True)
        self.assertNotIn("private", result.stderr + result.stdout + summary.read_text())
        return result, summary

    def test_pilot_step_reports_failures_and_never_accepts_a_missing_report(self):
        for install, collect, report, expected in [(0, 0, "yes", 0), (0, 2, "yes", 2), (0, 2, "no", 1),
                                                   (0, 0, "no", 1), (1, 0, "no", 1)]:
            with self.subTest(install=install, collect=collect, report=report), tempfile.TemporaryDirectory() as folder:
                result, summary = self.run_pilot_step(folder, install, collect, report)
                self.assertEqual(result.returncode, expected)
                self.assertIn("fresh summary" if report == "yes" else "incomplete (no report)", summary.read_text())
                self.assertNotIn("stale", summary.read_text())
                calls = Path(folder, "calls")
                self.assertEqual(calls.read_text() if calls.exists() else "", "" if install else "called\n")
                checked = Path(folder, "rechecked")
                self.assertEqual(checked.read_text() if checked.exists() else "",
                                 "" if expected else "pilot-checkpoint PILOT_RUN=build/pilot/run.new\n")

    def test_pilot_recheck_requires_a_unique_fresh_run_and_matching_report(self):
        for scenario in ("stale", "missing", "multiple", "failure", "drift", "duplicate"):
            with self.subTest(scenario=scenario), tempfile.TemporaryDirectory() as folder:
                if scenario == "stale":
                    Path(folder, "build/pilot/run.previous").mkdir(parents=True)
                result, summary = self.run_pilot_step(folder, scenario=scenario)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("SIM pilot incomplete", summary.read_text())
                self.assertNotIn("fresh summary", summary.read_text())
                self.assertEqual(Path(folder, "calls").exists(), scenario != "stale")
                self.assertEqual(Path(folder, "rechecked").exists(), scenario in ("failure", "drift", "duplicate"))

    def test_pilot_summary_uses_current_results_and_omits_private_diagnostics(self):
        def collect(folder, name, command, check):
            log = folder / (name + ".log")
            log.write_bytes(b"private output")
            failed = name == failure
            return dict(name=name, verified=not failed, exit_code=None if failed else 0, log=log.name,
                        sha256=sha256(log.read_bytes()), error="private error", command=["private command"])

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            page = root / "OneMarket.html"
            page.write_bytes(b"page")
            with patch.object(pilot, "BASE", root / "runs"), patch.object(pilot, "PAGES", [page]), \
                    patch.object(pilot, "collect", collect):
                for failure in (None, "test-markets-browser"):
                    summary = root.joinpath("failure" if failure else "success")
                    output = StringIO()
                    with redirect_stdout(output), patch.dict(os.environ, ONEMARKET_ENV="SIM", ONEMARKET_TEST_LOOPBACK="1",
                                                            GITHUB_STEP_SUMMARY=str(summary), PILOT_STEP_SUMMARY="1"):
                        self.assertEqual(pilot.main(), 1 if failure else 0)
                    report = Path(output.getvalue().splitlines()[-1])
                    text = summary.read_text()
                    self.assertIn("pilot incomplete (5/6" if failure else "pilot complete (6/6", text)
                    self.assertIn(sha256(report.read_bytes()), text)
                    self.assertNotIn("private", text)
                    self.assertIn("No release authorization", text)
                    if failure:
                        self.assertIn("Unverified | Unavailable", text)

    def test_scanners_and_live_controls_are_required(self):
        self.assertIn("python3 deploy/actionlint/check.py", self.scripts("lint"))
        steps = self.scripts("secret-scan")
        self.assertLess(steps.index("bash tools/scripts/secret_scan.sh"),
                        steps.index("python3 tools/scripts/secret_controls.py"))
        for total, kind in ((0, None), (13, None), (14, "skipped"), (14, "failures"), (14, "expectedFailures")):
            result = unittest.TestResult()
            result.testsRun = total
            if kind:
                getattr(result, kind).append((None, "synthetic"))
            with self.subTest(total=total, kind=kind), self.assertRaises(ValueError):
                secret_controls.require_complete(result)
        result = unittest.TestResult()
        result.testsRun = 14
        secret_controls.require_complete(result)

    def test_only_package_makes_the_archive_and_the_sbom(self):
        makers = [name for name in self.jobs if any("sbom.sh" in s or "make sbom" in s or "package.sh" in s for s in self.scripts(name))]
        self.assertEqual(makers, ["package"])

    def test_the_scan_uses_the_packaged_files(self):
        self.assertEqual(self.jobs["vuln-scan"]["needs"], "package")
        uploads = [s["with"]["name"] for s in self.jobs["package"]["steps"] if "upload-artifact" in s.get("uses", "")]
        steps = self.jobs["vuln-scan"]["steps"]
        names = ["download" if "download-artifact" in s.get("uses", "") else s.get("run", "") for s in steps]
        download = names.index("download")
        scan = next(i for i, n in enumerate(names) if "vuln_scan.sh" in n)
        check = next(i for i, n in enumerate(names) if "artifact_hashes.py" in n)
        self.assertLess(download, scan)
        self.assertLess(scan, check, "hash after the scan")
        self.assertEqual([steps[download]["with"]["name"]], uploads)
        self.assertIn("needs.package.outputs.archive_sha256", steps[check]["env"]["ARCHIVE"])
        self.assertIn("needs.package.outputs.sbom_sha256", steps[check]["env"]["SBOM"])

    def test_signing_is_isolated(self):
        for name, job in self.jobs.items():
            signs = "write" in (job.get("permissions") or {}).values()
            self.assertEqual(signs, name == "attest", name)
        self.assertEqual(self.actions("attest"), ["actions/download-artifact", "actions/attest", "actions/attest"])
        self.assertLessEqual({"vuln-scan", "package"}, set(self.jobs["attest"]["needs"]))
        (script,) = self.scripts("attest")
        self.assertTrue(script.startswith("sha256sum --check --strict"))
        first = [i for i, s in enumerate(self.jobs["attest"]["steps"]) if "run" in s]
        signing = [i for i, s in enumerate(self.jobs["attest"]["steps"]) if "actions/attest@" in s.get("uses", "")]
        self.assertLess(max(first), min(signing))

    @unittest.skipUnless(shutil.which("sha256sum"), "sha256sum is not installed")
    def test_the_comparison_rejects_anything_but_the_scanned_build(self):
        step = next(s for s in self.jobs["attest"]["steps"] if "run" in s)
        for name, source in (("BUILT", "needs.package."), ("SCANNED", "needs.vuln-scan.")):
            for part in ("ARCHIVE", "SBOM"):
                self.assertEqual(step["env"]["%s_%s" % (name, part)], "${{ %soutputs.%s_sha256 }}" % (source, part.lower()))
        with tempfile.TemporaryDirectory() as folder:
            for path, data in (("artifact/dist/onemarket.tar.gz", b"a"), ("artifact/sbom/onemarket.cdx.json", b"s")):
                (Path(folder) / path).parent.mkdir(parents=True)
                (Path(folder) / path).write_bytes(data)
            good = dict(BUILT_ARCHIVE=sha256(b"a"), SCANNED_ARCHIVE=sha256(b"a"), BUILT_SBOM=sha256(b"s"), SCANNED_SBOM=sha256(b"s"))

            def run(**changes):
                env = dict(os.environ, **dict(good, **changes))
                return subprocess.run(["bash", "-e", "-o", "pipefail", "-c", step["run"]], cwd=folder, env=env,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode

            self.assertEqual(run(), 0)
            for name in good:
                for value in ("0" * 64, ""):
                    with self.subTest(name=name, value=value):
                        self.assertNotEqual(run(**{name: value}), 0)


class ArtifactHashes(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="artifact test ")
        self.addCleanup(folder.cleanup)
        self.build = Path(folder.name)
        (self.build / "dist").mkdir()
        (self.build / "sbom").mkdir()
        self.archive = self.build / "dist/onemarket.tar.gz"
        self.archive.write_bytes(b"archive")
        source = self.build / "syft.json"
        source.write_text(json.dumps(dict(bomFormat="CycloneDX", components=[])))
        self.sbom = self.build / "sbom/onemarket.cdx.json"
        subprocess.run([sys.executable, str(SCRIPTS / "sbom_merge.py"), str(source), str(self.sbom), str(self.archive)],
                       check=True, stdout=subprocess.DEVNULL)

    def run_it(self, *args):
        result = subprocess.run([sys.executable, str(SCRIPTS / "artifact_hashes.py"), "--build", str(self.build)] + list(args),
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
        return result.returncode, result.stdout

    def test_matching_files(self):
        code, out = self.run_it("--expect-archive", sha256(b"archive"), "--expect-sbom", sha256(self.sbom.read_bytes()))
        self.assertEqual(code, 0)
        self.assertEqual(out, "archive_sha256=%s\nsbom_sha256=%s\n" % (sha256(b"archive"), sha256(self.sbom.read_bytes())))

    def test_expected_hashes_must_match(self):
        for option in ("--expect-archive", "--expect-sbom"):
            for value in ("0" * 64, ""):
                with self.subTest(option=option, value=value):
                    self.assertEqual(self.run_it(option, value), (1, ""))

    def test_sbom_of_another_archive(self):
        self.archive.write_bytes(b"rebuilt")
        self.assertEqual(self.run_it(), (1, ""))

    def test_sbom_must_name_one_archive(self):
        bom = json.loads(self.sbom.read_text())
        entry = {"name": artifact_hashes.PROPERTY, "value": sha256(b"archive")}
        for properties in ([], [entry, entry]):
            with self.subTest(properties=properties):
                bom["metadata"]["properties"] = properties
                self.sbom.write_text(json.dumps(bom))
                self.assertEqual(self.run_it(), (1, ""))


if __name__ == "__main__":
    unittest.main()
