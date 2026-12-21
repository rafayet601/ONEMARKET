#!/usr/bin/env python3
"""Reject unpinned images, actions and tools.

Container images must be name:tag@sha256:<64 hex>. GitHub actions must be pinned
to a full commit SHA. `latest` is rejected everywhere, digest or not.

In workflow `run` steps, shell scripts, Makefiles and Dockerfiles it also
rejects: docker run, create or pull of an unpinned image; pip install without
--require-hashes; curl or wget piped into an interpreter; and go install or run
of a module without an exact version. It reads commands as text, so it cannot
see one that is assembled at run time, or a file downloaded and run later.

Scans deploy/, .github/, tools/, cmake/, the Makefile, and any Dockerfile or
compose file in the repository.
"""
import argparse
import os
import re
import shlex
import sys

import yaml

# STOP-LINE 2. Keep these references visible to inventory and vulnerability
# reporting, but never return them to a job that would execute the image.
BLOCKED_TOOLS = frozenset({
    "sha256:e97e20b6e6d1699c60296b66ab337941724f9bd06ac279d893eda89601fc4b2a",  # syft
    "sha256:c00b6bd0aeb3071cbcb79009cb16a60dd9e0a7c60e2be9ab65d25e6bc8abbb7f",  # gitleaks
    "sha256:b1934ee5f1c509618f2508e6eb47ee0d3520686341fec936f3b79331f9315667",  # actionlint
    "sha256:661583704a253c0448ed63998b5ea2cd9d5a76ee71eedc4aed439b8ce3e93a1c",  # grype
    # Also reject direct references to the scanned children (image-review.json).
    "sha256:9c2563b5fb56e9f5e9cb5b6cf10b9ab0dc6a6d1c1b1e24165bcdf9c8c85a9584",  # syft amd64
    "sha256:b4f44300227f1b89572cfbf3acef26497085d5928b9604a634db683ab1c5a070",  # syft arm64
    "sha256:f51a9094a94d5842328a89f11175dfbec7ca7cf148c7fdd0030d1747cff7df7f",  # grype amd64
    "sha256:193867ac55dfad793268c74d2efa1455612d166b1692e88c87f93db4f0dcca0a",  # grype arm64
    "sha256:b109bc5f8f76a38196a3e413704fc5b9e3c32360bce4e4b603bd6f45b3721dbb",  # gitleaks amd64
    "sha256:6b2d52241f9d176fc59e6e3b026ea52c98f390070587d9475d6ee2bc64941815",  # gitleaks arm64
    "sha256:9d36088643581e728c969f35141f88139fec77280b2be23c1f66f8e40e1025e7",  # actionlint amd64
    "sha256:33ffa3f1ad576165ea9c26f726884defdc411fb1fcb9ccc6a117b2f554ba1723",  # actionlint arm64
})

IMAGE = re.compile(r"^[a-z0-9][a-z0-9._/:-]*:(?P<tag>[\w][\w.-]*)@sha256:[0-9a-f]{64}$")
ACTION = re.compile(r"^[\w.-]+/[\w./-]+@[0-9a-f]{40}$")
LATEST = re.compile(r"[:@]latest\b", re.I)
DOCKERFILE = re.compile(r"^(?:.*\.)?(?:Dockerfile|Containerfile)(?:\..*)?$", re.I)
TEXT_ROOTS = ("deploy", ".github", "tools", "cmake")
SKIP_FOLDERS = {".git", "build", "out", "node_modules", "__pycache__", "third_party"}
TEXT_EXTENSIONS = {".sh", ".yml", ".yaml", ".tf", ".hcl", ".cmake", ".json", ".go", ".mk", ".txt", ""}


def image_error(ref):
    match = IMAGE.match(ref)
    if not match:
        return "image %r must be name:tag@sha256:<digest>" % ref
    if match.group("tag").lower() == "latest":
        return "image %r uses the latest tag" % ref
    return None


def uses_error(ref):
    if ref.startswith("./"):
        return None
    if ref.startswith("docker://"):
        return image_error(ref[len("docker://"):])
    return None if ACTION.match(ref) else "action %r must be pinned to a 40-character commit SHA" % ref


def yaml_errors(node):
    if isinstance(node, list):
        for item in node:
            yield from yaml_errors(item)
    if not isinstance(node, dict):
        return
    for key, value in node.items():
        error = None
        if key == "image" or (key == "container" and isinstance(value, str)):
            error = image_error(str(value))
        elif key == "uses":
            error = uses_error(str(value))
        elif key == "runs-on" and "latest" in str(value):
            error = "runner %r must name a version" % (value,)
        elif isinstance(value, str) and value.strip().lower() == "latest":
            error = "%s: latest is not a version" % key
        if error:
            yield error
        yield from yaml_errors(value)


# --- Shell commands ----------------------------------------------------------

DOCKER = re.compile(r"\bdocker\s+(?:container\s+|image\s+)?(run|create|pull)\s+(.*)")
DOCKER_FLAGS = {"--rm", "--init", "--privileged", "--read-only", "--quiet", "--tty", "--interactive", "--detach",
                "--no-healthcheck", "--publish-all", "--all-tags"}
TOOL_IMAGE = re.compile(r"""\$\((?:tool_image|python3\s+\S+\s+--print-tool-image)\s+("\$\d"|[\w-]+)\)""")
ASSIGNMENT = re.compile(r"""^\s*(?:local\s+|export\s+)?(\w+)=(.*)$""")
INTERPRETER = r"(?:\S*/)?(?:(?:ba|z|da|k)?sh|python3?|perl|ruby|node)\b"
PIPED = re.compile(
    r"\b(?:curl|wget)\b[^;&]*\|\s*(?:sudo\s+)?(?:env\s+)?%s"
    r"|(?:%s|\beval|\bsource|(?:^|\s)\.)\s[^;|]*(?:<\(|\$\(|`)\s*(?:curl|wget)\b" % (INTERPRETER, INTERPRETER)
)
PIP = re.compile(r"\bpip[\d.]*\s+install\b")
GO = re.compile(r"""(?:\bgo|\$\{?GO\}?"?)\s+(install|run|get)\s+([^;&|]*)""")
GO_VERSION = re.compile(r"v\d+\.\d+\.\d+(?:[-+][\w.+-]+)?")


def logical_lines(text):
    """Join continued lines and drop whole-line comments."""
    text = re.sub(r"(?m)^\s*#.*$", "", text)
    return re.sub(r"\\\n|(?<=[^|]\|)[ \t]*\n", " ", text).splitlines()


def docker_image(arguments):
    """First positional argument. Raises ValueError if the command is unreadable."""
    lexer = shlex.shlex(arguments, posix=True, punctuation_chars=";|&<>()")
    lexer.whitespace_split = True
    words = iter(lexer)
    for word in words:
        if not word.startswith("-"):
            return word
        short_flags = re.fullmatch(r"-[itdqP]+", word)
        if not (short_flags or "=" in word or word in DOCKER_FLAGS):
            next(words, None)  # the option's value
    return ""


def shell_errors(text, tools):
    lines = logical_lines(text)
    # Variables that only ever hold a pin from deploy/tool-images.yaml.
    trusted, other = set(), set()
    for line in lines:
        match = ASSIGNMENT.match(line)
        if match:
            pinned = TOOL_IMAGE.fullmatch(re.sub(r"\s*\|\|.*$", "", match.group(2)).strip().strip('"'))
            (trusted if pinned else other).add(match.group(1))
    trusted -= other

    for line in lines:
        for name in TOOL_IMAGE.findall(line):
            if not name.startswith('"') and name not in tools:
                yield "tool image %r is not in deploy/tool-images.yaml" % name
        for match in DOCKER.finditer(TOOL_IMAGE.sub("@PINNED@", line)):
            try:
                ref = docker_image(match.group(2))
            except ValueError:
                yield "cannot read this docker command: %s" % line.strip()[:100]
                continue
            variable = re.fullmatch(r"\$\{?(\w+)\}?", ref)
            if ref != "@PINNED@" and not (variable and variable.group(1) in trusted):
                error = image_error(ref)
                if error:
                    yield "docker %s: %s" % (match.group(1), error)
        if PIP.search(line) and "--require-hashes" not in line:
            yield "pip install without --require-hashes"
        if PIPED.search(line):
            yield "downloaded code is piped into an interpreter: %s" % line.strip()[:100]
        for match in GO.finditer(line):
            for word in match.group(2).split():
                word = word.strip("\"'")
                module, _, version = word.partition("@")
                external = re.match(r"[\w-]+(?:\.[\w-]+)+/", module)
                if external and not GO_VERSION.fullmatch(version):
                    yield "go %s %s needs an exact version" % (match.group(1), word)


def run_steps(node):
    """Yield every workflow `run` script."""
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "run" and isinstance(value, str):
                yield value
            else:
                yield from run_steps(value)
    elif isinstance(node, list):
        for item in node:
            yield from run_steps(item)


def dockerfile_errors(text):
    stages = set()
    for line in re.sub(r"\\\n", " ", text).splitlines():
        syntax = re.match(r"#\s*syntax\s*=\s*(\S+)", line, re.I)
        words = line.split()
        refs = []
        if syntax:
            refs = [syntax.group(1)]
        elif words and words[0].upper() == "FROM":
            args = [w for w in words[1:] if not w.startswith("--")]
            refs = args[:1]
            if len(args) == 3 and args[1].upper() == "AS":
                refs = [r for r in refs if r not in stages]
                stages.add(args[2])
        elif words and words[0].upper() in ("COPY", "RUN"):
            refs = re.findall(r"(?:--from=|,from=)([^\s,]+)", line)
        for ref in refs:
            if ref != "scratch" and ref not in stages and not ref.isdigit():
                error = image_error(ref)
                if error:
                    yield error


def scan(root):
    """Return (errors, number of files checked)."""
    errors, checked, tools = [], 0, tool_names(root)
    for folder, folders, names in os.walk(root):
        folders[:] = sorted(f for f in folders if f not in SKIP_FOLDERS)
        rel_folder = os.path.relpath(folder, root).replace(os.sep, "/")
        in_root = rel_folder.split("/")[0] in TEXT_ROOTS
        for name in sorted(names):
            extension = os.path.splitext(name)[1]
            is_docker = bool(DOCKERFILE.match(name))
            is_yaml = extension in (".yml", ".yaml") and (in_root or "compose" in name)
            is_text = (in_root and extension in TEXT_EXTENSIONS) or name == "Makefile"
            if not (is_docker or is_yaml or is_text):
                continue
            rel = name if rel_folder == "." else rel_folder + "/" + name
            checked += 1
            with open(os.path.join(folder, name), encoding="utf-8", errors="replace") as handle:
                text = handle.read()
            found = []
            try:
                if is_yaml:
                    for document in yaml.safe_load_all(text):
                        found += yaml_errors(document)
                        for script in run_steps(document):
                            found += shell_errors(script, tools)
            except yaml.YAMLError as error:
                found.append("unparseable YAML: %s" % " ".join(str(error).split())[:120])
            if is_docker:
                found += dockerfile_errors(text)
            if is_docker or extension in (".sh", ".mk") or name == "Makefile":
                found += shell_errors(text, tools)
            for number, line in enumerate(text.splitlines(), 1):
                if LATEST.search(line):
                    found.append("line %d refers to latest" % number)
            errors += ["%s: %s" % (rel, message) for message in found]
    return errors, checked


def load(root, rel):
    with open(os.path.join(root, rel), encoding="utf-8") as handle:
        return yaml.safe_load(handle)


def tool_names(root):
    try:
        return set(load(root, "deploy/tool-images.yaml")["tools"])
    except OSError:
        return set()


def all_images(root):
    """Yield (name, reference) for every service and tool image."""
    for rel, key in (("deploy/docker-compose.yml", "services"), ("deploy/tool-images.yaml", "tools")):
        for name, entry in load(root, rel)[key].items():
            yield name, entry["image"]


def tool_image(root, name):
    ref = load(root, "deploy/tool-images.yaml")["tools"][name]["image"]
    error = image_error(ref)
    if error:
        raise SystemExit("lint_pins: " + error)
    if ref.split("@")[1] in BLOCKED_TOOLS:
        raise SystemExit(f"lint_pins: STOP-LINE 2 denies the flagged {name} image")
    return ref


def main():
    default = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", default=default)
    parser.add_argument("--print-tool-image", metavar="NAME", help="print a pin from deploy/tool-images.yaml")
    parser.add_argument("--print-all-images", action="store_true", help="print the name and pin of every image")
    args = parser.parse_args()
    if args.print_all_images:
        for name, ref in all_images(args.root):
            print(name, ref)
        return 0
    if args.print_tool_image:
        print(tool_image(args.root, args.print_tool_image))
        return 0
    errors, checked = scan(args.root)
    for error in errors:
        print(error, file=sys.stderr)
    if errors:
        print("lint_pins: FAILED, %d finding(s)" % len(errors), file=sys.stderr)
        return 1
    print("lint_pins: ok (%d files)" % checked)
    return 0


if __name__ == "__main__":
    sys.exit(main())
