#!/usr/bin/env python3
"""OneMarket environment-ceiling guard (PreToolUse). Exit 2 blocks the call and shows stderr to Claude.

Blocks: production endpoints and non-SIM environments, likely secrets, agent edits to human-owned
control files, edits to Accepted ADRs, any agent change that marks an ADR Accepted, and changes to
existing incident records. An agent may open a new STOPLINE-<n>.md but never edit, remove or close one.
Fails closed: unreadable input or an internal error blocks. settings.json also sets onFailure: block.

This is a backstop, not a sandbox. Shell checks only recognise common write commands; a script can
still write anywhere. The durable controls are CI and branch protection.
Tests: python3 .claude/hooks/test_guard.py"""
import json, os, re, shlex, sys

# Human-owned. Agents never edit these; a trailing slash means the whole directory.
PROTECTED = (".claude/", "claude.md", "claude.local.md", "manifests/program.yaml",
             "manifests/unknowns.yaml", "docs/spec/", "contracts/authorized/")
INCIDENTS = "docs/incidents/"
KEEP = PROTECTED + (INCIDENTS, "adr/")  # folders that hold these may not be removed or moved
BAD_ENV = r"(PROD|PRODUCTION|PREPROD|STAGING|BROKER-PILOT|VENDOR-CERT)"
PROD_PATTERNS = [
    r"\bdsebd\.org\b", r"\bcdbl\.com\.bd\b", r"\bnasdaq\.com\b.*(fix|itch|ouch|api)",
    r"(?<![A-Za-z0-9])(ONEMARKET_)?ENV(IRONMENT)?\s*[=:]\s*[\"']?" + BAD_ENV + r"\b",
    r"--env[= ](prod|preprod)", r"\bprod(uction)?[-_.](db|api|gateway|feed)\b",
]
SECRET_PATTERNS = [
    r"-----BEGIN ([A-Z]+ )?PRIVATE KEY-----",
    r"AKIA[0-9A-Z]{16}", r"(?i)(password|secret|api[_-]?key)\s*[:=]\s*['\"][^'\"$<{]{8,}['\"]",
]
PATH_KEYS = ("file_path", "notebook_path", "path", "filename", "destination", "target_path")


class Blocked(Exception):
    pass


def relpath(path, root, cwd):
    """Casefolded path relative to the repo with symlinks resolved, or None if outside it."""
    real = os.path.realpath(os.path.join(cwd, os.path.expanduser(path)))
    rel = os.path.relpath(real.casefold(), os.path.realpath(root).casefold())
    if rel == ".." or rel.startswith("../"):
        return None
    worktree = re.match(r"\.claude/worktrees/[^/]+/(.+)", rel)
    return worktree.group(1) if worktree else rel


def is_protected(rel):
    return any(rel == p.rstrip("/") or (p.endswith("/") and rel.startswith(p)) for p in PROTECTED)


def is_adr(rel):
    return rel.startswith("adr/") and rel.endswith(".md") and rel != "adr/readme.md"


def accepted(text):
    """True if the header (everything before the first '## ') has an Accepted status in any markup."""
    header = re.split(r"(?m)^\s*##\s", text, maxsplit=1)[0]
    for line in header.splitlines():
        if line.lstrip().startswith("|"):
            line = line.replace("|", ":")
        plain = re.sub(r"[*_`>#\-\s]+", " ", line).strip(" :")
        if re.match(r"(?i)status\s*:[\s:]*accepted\b", plain):
            return True
    return False


def read(path):
    with open(path, encoding="utf-8", errors="replace") as f:
        return f.read()


def check_path(path, root, cwd):
    """Refuse a write to a protected file or an Accepted ADR. Returns the relative path."""
    rel = relpath(path, root, cwd)
    if rel is None:
        return None
    if is_protected(rel):
        raise Blocked(f"{rel} is human-owned and read-only for agents. Ask the human to change it.")
    if (rel + "/").startswith(INCIDENTS):
        raise Blocked("incident records are human-owned. Use the Write tool to open a new STOPLINE-<n>.md; "
                      "ask the human to update or close one.")
    full = os.path.join(cwd, os.path.expanduser(path))
    if is_adr(rel) and os.path.isfile(full) and accepted(read(full)):
        raise Blocked(f"{rel} is an Accepted ADR and immutable. Write a superseding ADR.")
    return rel


def opens_incident(inp, path, root):
    """True for a Write that creates a new stop-line record that is not already closed."""
    rel, content = relpath(path, root, root), inp.get("content")
    return bool(rel and re.fullmatch(re.escape(INCIDENTS) + r"stopline-\d+\.md", rel)
                and isinstance(content, str) and not os.path.lexists(os.path.join(root, path))
                and "closed" not in content.lstrip().split("\n", 1)[0].casefold())


def edits_of(inp):
    edits = inp.get("edits") if isinstance(inp.get("edits"), list) else [inp]
    return [e for e in edits if isinstance(e, dict)]


def check_file_tool(inp, root):
    path = inp.get("file_path") or inp.get("notebook_path")
    if not isinstance(path, str) or not path:
        raise Blocked("file tool call without a readable path.")
    rel = None if opens_incident(inp, path, root) else check_path(path, root, root)
    new = [inp.get(k) for k in ("content", "new_source")] + [e.get("new_string") for e in edits_of(inp)]
    content = "\n".join(s for s in new if isinstance(s, str))
    if rel and is_adr(rel):
        full = os.path.join(root, os.path.expanduser(path))
        if isinstance(inp.get("content"), str):
            result = inp["content"]
        else:
            result = read(full) if os.path.isfile(full) else ""
        for e in edits_of(inp):
            old, repl = e.get("old_string"), e.get("new_string")
            if isinstance(old, str) and isinstance(repl, str):
                result = result.replace(old, repl, -1 if e.get("replace_all") else 1) if old else repl
        if accepted(result):
            raise Blocked("only a human may mark an ADR Accepted.")
    for p in SECRET_PATTERNS:
        if re.search(p, content):
            raise Blocked(f"content looks like a secret ('{p}'). Use .env.local with synthetic values.")
    document = rel is not None and rel.startswith(("docs/", "adr/", "manifests/"))
    test = rel is not None and re.search(r"(^|/)tests/|_test\.", rel)
    if not document and not test:
        for p in PROD_PATTERNS:
            if re.search(p, content, re.I):
                raise Blocked(f"code/config references a production pattern '{p}'.")


def shell_write_targets(command):
    """(path, copied source or None, whether path goes away) for common shell writes. Heuristic;
    heredoc bodies are ignored."""
    command = re.sub(r"<<-?\s*(['\"]?)(\w+)\1([^\n]*)\n.*?\n?\s*\2(?=\n|$)", r"\3", command, flags=re.S)
    for m in re.finditer(r">[>|]?\s*(?:\"([^\"]+)\"|'([^']+)'|([^\s;&|<>()]+))", command):
        yield next(g for g in m.groups() if g), None, False
    for segment in re.split(r"&&|\|\||[;|\n]", command):
        try:
            words = shlex.split(segment, comments=True)
        except ValueError:
            continue
        while words and re.match(r"\w+=", words[0]):
            words.pop(0)
        if not words:
            continue
        if words[0] == "git" and words[1:2] in (["rm"], ["mv"]):
            words.pop(0)
        name, args = os.path.basename(words[0]), words[1:]
        files = [a for a in args if not a.startswith("-")]
        if name in ("tee", "rm", "rmdir", "unlink", "truncate", "touch", "chmod"):
            yield from ((f, None, name in ("rm", "rmdir", "unlink")) for f in files)
        elif name in ("cp", "ln", "install", "mv") and files:
            yield files[-1], None, False
            for source in files[:-1]:
                if name == "mv":
                    yield source, None, True
                yield files[-1], source, False
                yield os.path.join(files[-1], os.path.basename(source.rstrip("/"))), source, False
        elif name in ("sed", "perl") and any(re.match(r"-\w*i|--in-place", a) for a in args):
            yield from ((f, None, False) for f in files)


def check_shell(command, root, cwd):
    for p in PROD_PATTERNS:
        if re.search(p, command, re.I):
            raise Blocked(f"matches production/live pattern '{p}'. Environment ceiling is SIM.")
    says_accepted = re.search(r"accepted", command, re.I)
    for target, source, removed in shell_write_targets(command):
        rel = check_path(target, root, cwd)
        if rel is None:
            continue
        if removed and (rel == "." or any(p.startswith(rel + "/") for p in KEEP)):
            raise Blocked(f"{rel} holds human-owned files and may not be removed or moved.")
        if is_adr(rel):
            origin = os.path.join(cwd, os.path.expanduser(source)) if source else ""
            if says_accepted or (os.path.isfile(origin) and accepted(read(origin))):
                raise Blocked("only a human may mark an ADR Accepted. For other text, use the Edit tool.")
    if (says_accepted and re.search(r"\b(python[\d.]*|perl|ruby|node)\b", command)
            and re.search(r"\badr\b", command, re.I)
            and re.search(r"write|\bopen\([^)]*['\"][aw]\+?b?['\"]|\s-\w*i\b", command)):
        raise Blocked("only a human may mark an ADR Accepted. For other text, use the Edit tool.")


def check_mcp(value, root, cwd):
    """MCP tools have no fixed shape: check every path-like field at any depth."""
    if isinstance(value, dict):
        for k, v in value.items():
            if k in PATH_KEYS and isinstance(v, str) and v and "\n" not in v:
                check_path(v, root, cwd)
            else:
                check_mcp(v, root, cwd)
    elif isinstance(value, list):
        for v in value:
            check_mcp(v, root, cwd)


def main():
    data = json.load(sys.stdin)
    tool, inp = data["tool_name"], data.get("tool_input") or {}
    if not isinstance(tool, str) or not isinstance(inp, dict):
        raise Blocked("malformed hook input.")
    cwd = data.get("cwd") or os.getcwd()
    root = os.environ.get("CLAUDE_PROJECT_DIR") or cwd
    if tool in ("Edit", "Write", "MultiEdit", "NotebookEdit"):
        check_file_tool(inp, root)
    elif tool == "Bash":
        if not isinstance(inp.get("command"), str):
            raise Blocked("shell call without a readable command.")
        check_shell(inp["command"], root, cwd)
    elif tool == "WebFetch":
        text = " ".join(str(v) for v in inp.values())
        for p in PROD_PATTERNS:
            if re.search(p, text, re.I):
                raise Blocked(f"matches production/live pattern '{p}'. Environment ceiling is SIM.")
    elif tool.startswith("mcp__"):
        check_mcp(inp, root, cwd)


if __name__ == "__main__":
    try:
        main()
    except Blocked as e:
        print(f"[onemarket-guard] BLOCKED: {e}", file=sys.stderr)
        sys.exit(2)
    except Exception as e:
        print(f"[onemarket-guard] BLOCKED: guard error, failing closed ({type(e).__name__}: {e})", file=sys.stderr)
        sys.exit(2)
