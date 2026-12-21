"""Check real actionlint coverage before linting the repository workflows."""
from contextlib import ExitStack
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/scripts"))
import check_env
import lint_pins

# actionlint can disable a missing external linter and still return success.
# Require each diagnostic from an isolated workflow, plus a clean control.
TEMPLATE = """on: push
jobs:
  fixture:
    runs-on: ubuntu-24.04
    steps:
      - run: {command}
        {key}: {shell}
"""
CASES = (
    ("clean", "echo ok", "shell", "bash", ()),
    ("syntax", "echo ok", "Shell", "bash", ('unexpected key "Shell"', "[syntax-check]")),
    ("shell", "echo $FOO", "shell", "bash", ("SC2086", "[shellcheck]")),
    ("python", "import os", "shell", "python", ("imported but unused", "[pyflakes]")),
)


def stage_workflows(stage):
    """Copy only workflow YAML. Never follow a link to other checkout data."""
    relative = Path(".github/workflows")
    with ExitStack() as stack:
        directory = None
        for part in relative.parts:
            directory = os.open(ROOT / part if directory is None else part,
                                os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory)
            stack.callback(os.close, directory)
        names = sorted(name for name in os.listdir(directory) if name.endswith((".yml", ".yaml")))
        if not names:
            raise ValueError("expected workflow files")
        # Only the inner directory is mounted. Keep its private parent at 0700.
        for folder in (stage, stage / ".github", stage / relative):
            folder.mkdir()
            folder.chmod(0o755)
        for name in names:
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
            with os.fdopen(fd, "rb") as source:
                if not stat.S_ISREG(os.fstat(fd).st_mode):
                    raise ValueError("expected regular workflow files")
                copy = stage / relative / name
                with copy.open("xb") as target:
                    shutil.copyfileobj(source, target)
                copy.chmod(0o444)
    return [str(relative / name) for name in names]


def check():
    env = ROOT / ".env.local"
    errors, _ = check_env.check(os.environ.get("ONEMARKET_ENV"), env if env.exists() else ROOT / ".env.example")
    if errors:
        raise ValueError("DEV or SIM required")
    # Resolve once, through the same denial list as every other build tool.
    image = lint_pins.tool_image(ROOT, "actionlint")
    base = ["docker", "run", "--rm", "--network=none", "--read-only", "--user=1001:1001",
            "--cap-drop=ALL", "--security-opt=no-new-privileges",
            "--tmpfs=/tmp:rw,noexec,nosuid,nodev,size=16m"]
    for name, command, key, shell, expected in CASES:
        source = TEMPLATE.format(command=command, key=key, shell=shell)
        result = subprocess.run([*base, "-i", image, "-no-color", "-"], input=source, text=True,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
        if result.returncode != int(bool(expected)) or any(token not in result.stdout for token in expected):
            raise ValueError(f"actionlint {name} control failed (exit {result.returncode}): {result.stdout[:600]}")

    # Use explicit paths so the same command also checks a source export without .git.
    with tempfile.TemporaryDirectory(prefix="actionlint-") as private:
        stage = Path(private).resolve() / "repo"
        files = stage_workflows(stage)
        subprocess.run([*base, "--mount", f"type=bind,source={stage},target=/repo,readonly",
                        "--workdir", "/repo", image, "-color", *files], check=True, timeout=120)
    print(f"actionlint passed {len(CASES)} controls and {len(files)} workflow(s) with {image}")


if __name__ == "__main__":
    try:
        check()
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        sys.exit(f"actionlint refused: {exc}")
