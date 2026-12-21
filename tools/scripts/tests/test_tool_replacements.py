"""Offline controls for the replacement recipes and the actionlint runner."""
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[3]


def module(name, relative):
    spec = importlib.util.spec_from_file_location(name, ROOT.joinpath(relative))
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value


action = module("actionlint_checks", "deploy/actionlint/check.py")
leaks = module("gitleaks_prepare", "deploy/gitleaks/prepare.py")


class WorkflowChecks(unittest.TestCase):
    def setUp(self):
        self.image = "registry.example/actionlint:1.7.12@sha256:" + "a"*64
        self.commands = []
        self.missing = None
        self.mounts = []

    def docker(self, command, **options):
        self.commands.append(command)
        self.assertEqual(command[:2], ["docker", "run"])
        self.assertIn(self.image, command)
        for option in ("--read-only", "--network=none", "--cap-drop=ALL", "--security-opt=no-new-privileges",
                       "--user=1001:1001"):
            self.assertIn(option, command)
        self.assertGreater(options["timeout"], 0)
        if "--mount" in command:
            self.assertTrue(options["check"])
            bind = command[command.index("--mount") + 1]
            self.assertRegex(bind, r"^type=bind,source=/[^,]+,target=/repo,readonly$")
            stage = Path(bind.split(",")[1].split("=", 1)[1])
            self.mounts.append(stage)
            self.assertNotEqual(stage, action.ROOT)
            self.assertEqual(stage.parent.stat().st_mode & 0o777, 0o700)
            self.assertEqual(command[command.index("--workdir") + 1], "/repo")
            workflows = sorted(str(p.relative_to(action.ROOT)) for p in (action.ROOT / ".github/workflows").iterdir()
                               if p.suffix in (".yml", ".yaml"))
            self.assertIn(".github/workflows/ci.yml", workflows)
            self.assertEqual(command[command.index(self.image) + 1:], ["-color", *workflows])
            self.assertEqual({str(p.relative_to(stage)) for p in stage.rglob("*")},
                             {".github", ".github/workflows", *workflows})
            for directory in (stage, stage / ".github", stage / ".github/workflows"):
                self.assertEqual(directory.stat().st_mode & 0o777, 0o755)
            for path in workflows:
                self.assertEqual(stage.joinpath(path).stat().st_mode & 0o777, 0o444)
                self.assertEqual(stage.joinpath(path).read_bytes(), action.ROOT.joinpath(path).read_bytes())
            return subprocess.CompletedProcess(command, 0)
        self.assertEqual(command[-4:], ["-i", self.image, "-no-color", "-"])
        source = options["input"]
        for marker, diagnostic in (("Shell:", 'unexpected key "Shell" [syntax-check]'),
                                   ("echo $FOO", "SC2086 [shellcheck]"),
                                   ("import os", "imported but unused [pyflakes]")):
            if marker in source:
                if self.missing == marker:
                    return subprocess.CompletedProcess(command, 0, "")
                return subprocess.CompletedProcess(command, 1, diagnostic)
        self.assertIn("echo ok", source)
        return subprocess.CompletedProcess(command, 0, "")

    def test_fixtures_before_read_only_repository(self):
        with patch.object(action.lint_pins, "tool_image", return_value=self.image) as resolve, \
                patch.object(action.subprocess, "run", side_effect=self.docker):
            action.check()
        resolve.assert_called_once_with(ROOT, "actionlint")
        self.assertEqual(len(self.commands), 5)
        self.assertIn("--mount", self.commands[-1])
        self.assertFalse(self.mounts[0].parent.exists())

    def test_restricted_checkout_mounts_only_workflow_content(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(action, "ROOT", Path(tmp)), \
                patch.object(action.lint_pins, "tool_image", return_value=self.image), \
                patch.object(action.subprocess, "run", side_effect=self.docker):
            folder = action.ROOT / ".github/workflows"
            folder.mkdir(parents=True, mode=0o700)
            (action.ROOT / ".env.example").write_bytes((ROOT / ".env.example").read_bytes())
            (action.ROOT / ".git").mkdir()
            (folder / "private.txt").write_text("excluded")
            for name in ("ci.yml", "second.yaml"):
                folder.joinpath(name).write_text("on: push\n")
                folder.joinpath(name).chmod(0o600)
            action.check()
            self.assertEqual((folder / "ci.yml").stat().st_mode & 0o777, 0o600)
            self.assertEqual(folder.stat().st_mode & 0o777, 0o700)
            self.assertFalse(self.mounts[0].parent.exists())

    def test_workflow_symlink_never_exposes_other_files(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(action, "ROOT", Path(tmp)):
            folder = action.ROOT / ".github/workflows"
            folder.mkdir(parents=True)
            (folder / "ci.yml").symlink_to(ROOT / ".env.example")
            with self.assertRaises(OSError):
                action.stage_workflows(action.ROOT / "stage")

    def test_missing_checks_never_expose_repository(self):
        with patch.object(action.lint_pins, "tool_image", return_value=self.image), \
                patch.object(action.subprocess, "run", side_effect=self.docker):
            for marker in ("Shell:", "echo $FOO", "import os"):
                self.missing = marker
                with self.subTest(marker=marker), self.assertRaisesRegex(ValueError, "control failed"):
                    action.check()
        self.assertTrue(all("--mount" not in cmd for cmd in self.commands))

    def test_runtime_failure_cannot_pass_as_a_finding(self):
        responses = [subprocess.CompletedProcess([], 0, ""),
                     subprocess.CompletedProcess([], 125, 'unexpected key "Shell" [syntax-check]')]
        with patch.object(action.lint_pins, "tool_image", return_value=self.image), \
                patch.object(action.subprocess, "run", side_effect=responses), \
                self.assertRaisesRegex(ValueError, "exit 125"):
            action.check()

    def test_workflow_findings_and_fatal_errors_propagate(self):
        for status in (1, 2, 3):
            with self.subTest(status=status):
                def run(command, **options):
                    result = self.docker(command, **options)
                    if "--mount" in command:
                        raise subprocess.CalledProcessError(status, command)
                    return result

                with patch.object(action.lint_pins, "tool_image", return_value=self.image), \
                        patch.object(action.subprocess, "run", side_effect=run), \
                        self.assertRaises(subprocess.CalledProcessError) as err:
                    action.check()
                self.assertEqual(err.exception.returncode, status)
                self.assertFalse(self.mounts[-1].parent.exists())

    def test_denied_image_precedes_docker(self):
        with patch.object(action.lint_pins, "tool_image", side_effect=SystemExit("denied")), \
                patch.object(action.subprocess, "run") as run:
            with self.assertRaisesRegex(SystemExit, "denied"):
                action.check()
            run.assert_not_called()


class RebuildInputs(unittest.TestCase):
    def test_pinned_actionlint_and_helpers(self):
        directory = ROOT / "deploy/actionlint"
        commands = [json.loads(line.split(" ", 1)[1]) for line in (directory / "Dockerfile").read_text().splitlines()
                    if line.startswith(("RUN ", "ENTRYPOINT "))]
        build, install, runtime = commands
        self.assertEqual(build[-1], "github.com/rhysd/actionlint/cmd/actionlint@v1.7.12")
        self.assertTrue({"--require-hashes", "--no-deps", "--only-binary=:all:"}.issubset(install))
        self.assertRegex((directory / "requirements.txt").read_text(), r"^pyflakes==3\.4\.0 --hash=sha256:[a-f0-9]{64}\n$")
        self.assertEqual(runtime, ["/usr/local/bin/actionlint", "-shellcheck", "/usr/local/bin/shellcheck",
                                   "-pyflakes", "/home/nonroot/lib/bin/pyflakes"])

    def test_patch_and_expected_binary_evidence(self):
        raw = (ROOT / "deploy/gitleaks/brotli.patch").read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), leaks.PATCH)
        self.assertIn(b"github.com/andybalholm/brotli@v1.2.7", raw)
        self.assertIn(b"go mod verify", raw)
        for dependency in ("github.com/andybalholm/brotli", "github.com/klauspost/compress", "golang.org/x/text"):
            self.assertIn(f'seen["{dependency}"] != 1'.encode(), raw)

    def test_mismatched_source_cannot_run_patch_or_fetch(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(leaks, "urlopen") as fetch, \
                patch.object(leaks.subprocess, "run") as run:
            for name in leaks.SOURCES:
                Path(tmp, name).write_bytes(b"unexpected publisher change")
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                leaks.prepare(Path(tmp))
            run.assert_not_called()
            fetch.assert_not_called()

    def test_gitleaks_compiler_and_module_evidence_from_the_final_executable(self):
        # Exercise only the repository's pinned metadata parser with synthetic
        # text. This never runs the publisher recipe or a candidate binary.
        raw = (ROOT / "deploy/gitleaks/brotli.patch").read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), leaks.PATCH)
        additions = "\n".join(line[1:] for line in raw.decode().splitlines() if line.startswith("+ "))
        program = additions.split(" | awk '\n")[1].rstrip().removesuffix("'")
        modules = ("dep github.com/andybalholm/brotli v1.2.7\n"
                   "dep github.com/klauspost/compress v1.20.2\n"
                   "dep golang.org/x/text v0.44.0\n")

        def accepted(version, rows=modules, name="gitleaks"):
            text = f"/build dir/usr/bin/{name}: {version}\n" + rows
            check = subprocess.run(["awk", program], input=text, text=True, capture_output=True, timeout=5)
            self.assertIn(check.returncode, (0, 1), check.stderr)
            return check.returncode == 0

        for version in ("go1.26.12", "go1.27.5", "go1.28.0"):
            with self.subTest(version=version):
                self.assertTrue(accepted(version))
        for version in ("", "go1.24.13", "go1.26.11", "go1.27.4", "go1.27", "go1.27.05",
                        "go1.27.5rc1", "devel go1.27.5", "v1.27.5"):
            with self.subTest(version=version):
                self.assertFalse(accepted(version))
        self.assertFalse(accepted("go1.27.5", name="another"))
        for rows in (modules + modules, modules + "=> replacement\n", modules.split("\n", 1)[1],
                     modules.replace("v1.2.7", "v1.2.7-rc1"), modules + "dep golang.org/x/text unknown\n"):
            with self.subTest(rows=rows):
                self.assertFalse(accepted("go1.27.5", rows))
