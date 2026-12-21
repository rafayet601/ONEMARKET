#!/usr/bin/env python3
"""Runs the guard as a subprocess against a throwaway project directory.
GUARD_UNDER_TEST selects another guard file in this directory."""
import json, os, subprocess, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
GUARD = os.path.join(HERE, os.environ.get("GUARD_UNDER_TEST", "guard.py"))
ACCEPTED = ["Status: Accepted", "**Status:** Accepted", "**Status**: Accepted", "- Status: Accepted",
            "> Status: Accepted", "  Status : Accepted", "Status: **Accepted**", "| Status | Accepted |",
            "### Status: Accepted", "status: ACCEPTED"]


class GuardTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="guard test ")
        self.root = self.tmp.name
        for d in ("adr", "docs/spec", "docs/incidents", "contracts/authorized", "manifests", ".claude/hooks", "go", "cpp/tests"):
            os.makedirs(os.path.join(self.root, d))
        self.put("adr/ADR-0001-a.md", "# A\n\nStatus: Proposed\n\n## Context\nStatus: Accepted later.\n")
        self.put("adr/ADR-0002-b.md", "# B\n\nStatus: Accepted\n")
        self.put("CLAUDE.md", "x")
        self.put("docs/incidents/STOPLINE-1.md", "# STOP-LINE 1, OPEN\n")

    def tearDown(self):
        self.tmp.cleanup()

    def put(self, rel, text):
        with open(os.path.join(self.root, rel), "w") as f:
            f.write(text)

    def raw(self, stdin):
        env = dict(os.environ, CLAUDE_PROJECT_DIR=self.root)
        return subprocess.run([sys.executable, GUARD], input=stdin, env=env, cwd=self.root,
                              capture_output=True, text=True).returncode

    def run_tool(self, tool, cwd=None, **inp):
        return self.raw(json.dumps({"tool_name": tool, "tool_input": inp, "cwd": cwd or self.root}))

    def blocked(self, tool, **inp):
        self.assertEqual(self.run_tool(tool, **inp), 2, (tool, inp))

    def allowed(self, tool, **inp):
        self.assertEqual(self.run_tool(tool, **inp), 0, (tool, inp))

    def test_bad_input_fails_closed(self):
        for s in ("", "not json", "[]", "{}", '{"tool_name":"Edit","tool_input":{}}',
                  '{"tool_name":"Bash","tool_input":{"command":5}}', '{"tool_name":"Edit","tool_input":"x"}',
                  '{"tool_name":"Write","tool_input":{"file_path":7}}'):
            self.assertEqual(self.raw(s), 2, s)

    def test_accepted_adr_is_immutable_in_every_markup(self):
        for line in ACCEPTED:
            self.put("adr/ADR-0003-c.md", f"# C\n\n{line}\n\n## Context\n")
            self.blocked("Edit", file_path="adr/ADR-0003-c.md", old_string="# C", new_string="# D")

    def test_agent_cannot_accept(self):
        for line in ACCEPTED:
            self.blocked("Write", file_path="adr/ADR-0009-n.md", content=f"# N\n\n{line}\n")
        self.blocked("Edit", file_path="adr/ADR-0001-a.md", old_string="Proposed", new_string="Accepted")
        self.blocked("MultiEdit", file_path="adr/ADR-0001-a.md",
                     edits=[{"old_string": "# A", "new_string": "# B"},
                            {"old_string": "Proposed", "new_string": "Accepted"}])

    def test_proposed_adr_stays_editable(self):
        self.allowed("Edit", file_path="adr/ADR-0001-a.md", old_string="# A", new_string="# AA")
        self.allowed("Write", file_path="adr/ADR-0009-n.md",
                     content="# N\n\nStatus: Proposed\nStatus accepted means immutable.\n\n"
                             "## Context\nStatus: Accepted\n")
        self.allowed("Write", file_path="adr/README.md", content="| Status | Accepted |")

    def test_control_files(self):
        for p in (".claude/settings.json", ".claude/hooks/guard.py", "CLAUDE.md", "claude.md",
                  "manifests/unknowns.yaml", "manifests/program.yaml", "docs/spec/x.md", "Docs/Spec/x.md",
                  "contracts/authorized/README.md", "go/../CLAUDE.md"):
            self.blocked("Write", file_path=p, content="x")
            self.blocked("Write", file_path=os.path.join(self.root, p), content="x")
            self.blocked("Bash", command=f"echo x > '{p}'")
        self.blocked("NotebookEdit", notebook_path=".claude/x.ipynb", new_source="x")
        self.blocked("mcp__fs__write", path=os.path.join(self.root, "CLAUDE.md"))
        self.blocked("mcp__fs__batch", files=[{"path": "manifests/unknowns.yaml"}])
        for p in ("manifests/status.json", "manifests/traceability.csv", "docs/runbooks/x.md",
                  "contracts/events/x.json", "go/CLAUDE.md"):
            self.allowed("Write", file_path=p, content="x")

    def test_symlink_and_case(self):
        os.symlink(os.path.join(self.root, "docs/spec"), os.path.join(self.root, "go/link"))
        self.blocked("Write", file_path="go/link/x.md", content="x")
        if os.path.exists(os.path.join(self.root, "ADR")):  # case-insensitive disk
            self.blocked("Edit", file_path="ADR/adr-0002-B.md", old_string="# B", new_string="# C")

    def test_worktree_keeps_protections(self):
        self.allowed("Write", file_path=".claude/worktrees/w/go/x.go", content="x")
        self.blocked("Write", file_path=".claude/worktrees/w/CLAUDE.md", content="x")

    def test_shell_writes(self):
        for c in ("echo x >> adr/ADR-0002-b.md", "tee CLAUDE.md < y", "sed -i '' s/a/b/ adr/ADR-0002-b.md",
                  "rm -f CLAUDE.md", "mv go/x CLAUDE.md", "cp go/x docs/spec/x.md", "true && rm CLAUDE.md",
                  "cat > CLAUDE.md <<'EOF'\nhello\nEOF"):
            self.blocked("Bash", command=c)
        for c in ("cat CLAUDE.md", "cp CLAUDE.md /tmp/x", "grep -n 'it' CLAUDE.md > /dev/null 2>&1",
                  "ls 2>&1 | head", "python3 - <<'E'\nprint('> CLAUDE.md')\nE\necho ok",
                  "sed -n 1,5p CLAUDE.md", "git status", "echo x > adr/ADR-0001-a.md", "echo \"it's\" fine"):
            self.allowed("Bash", command=c)
        self.assertEqual(self.run_tool("Bash", cwd=os.path.join(self.root, "manifests"),
                                       command="echo x > unknowns.yaml"), 2)

    def test_shell_cannot_accept(self):
        self.put("go/ready.md", "# A\n\nStatus: Accepted\n")
        self.put("go/ADR-0001-a.md", "# A\n\nStatus: Accepted\n")
        self.put("go/draft.md", "# A\n\nStatus: Proposed\n")
        a = "adr/ADR-0001-a.md"
        for c in (f"sed -i '' s/Proposed/Accepted/ {a}", f"sed -i 's/Proposed/ACCEPTED/' '{a}'",
                  f"perl -pi -e s/Proposed/Accepted/ {a}", f"echo 'Status: Accepted' > {a}",
                  f"printf 'Status: Accepted' | tee {a}", f"cat > {a} <<'E'\nStatus: Accepted\nE",
                  f"cp go/ready.md {a}", f"mv go/ready.md {a}", "cp go/ADR-0001-a.md adr/", "cp go/ADR-0001-a.md adr",
                  f"python3 - <<'E'\np='{a}'\nopen(p,'w').write('Status: Accepted')\nE"):
            self.blocked("Bash", command=c)
        for c in (f"cp go/draft.md {a}", f"sed -i '' s/foo/bar/ {a}", "grep -n Accepted adr/*.md", f"cat {a}",
                  "python3 -c \"print(open('adr/ADR-0001-a.md').read().count('Accepted'))\"",
                  "cp adr/ADR-0002-b.md /tmp/x.md", "echo Accepted > go/x"):
            self.allowed("Bash", command=c)

    def test_parent_folders_stay(self):
        for c in ("rm -rf adr", "rm -rf docs/", "mv manifests go/m", "git rm -r adr", "git mv docs go/d",
                  "rm -rf .", "rm -rf contracts", "mv docs/spec go/s", "cp go/x docs/spec", "rm -r .claude"):
            self.blocked("Bash", command=c)
        for c in ("rm -rf go/x", "mv go/x go/y", "rm -rf build", "cp go/x docs/", "rm docs/runbooks/x.md"):
            self.allowed("Bash", command=c)

    def test_incidents(self):
        one, two = "docs/incidents/STOPLINE-1.md", "docs/incidents/STOPLINE-2.md"
        self.blocked("Edit", file_path=one, old_string="OPEN", new_string="CLOSED")
        self.blocked("Edit", file_path=one, old_string="OPEN", new_string="OPEN, more")
        self.blocked("Write", file_path=one, content="# STOP-LINE 1, OPEN\n")
        self.blocked("Write", file_path=two, content="# STOP-LINE 2, CLOSED\n")
        self.blocked("Write", file_path="docs/incidents/clearance.json", content="{}")
        self.blocked("mcp__fs__write", path=one)
        for c in (f"sed -i '' s/OPEN/CLOSED/ {one}", f"rm {one}", f"mv {one} go/x", f"echo x >> {one}",
                  f"echo x > {two}", "rm -rf docs/incidents", "cp go/x docs/incidents/", "touch docs/incidents/y"):
            self.blocked("Bash", command=c)
        self.allowed("Write", file_path=two, content="# STOP-LINE 2, OPEN\n\nNot closed.\n")
        self.allowed("Bash", command=f"cat {one}")

    def test_environment_ceiling(self):
        for c in ("ONEMARKET_ENV=PROD make build", "export ONEMARKET_ENV='PREPROD'", "ENV=PROD x",
                  "curl https://www.dsebd.org/", "x --env prod"):
            self.blocked("Bash", command=c)
        self.blocked("WebFetch", url="https://www.dsebd.org/", prompt="x")
        for c in ("ONEMARKET_ENV=SIM make build", "ONEMARKET_ENV=DEV make", "grep -rn ONEMARKET_ENV ."):
            self.allowed("Bash", command=c)
        self.blocked("Write", file_path="deploy/x.yml", content="ONEMARKET_ENV: PROD")
        self.allowed("Write", file_path="deploy/x.yml", content="ONEMARKET_ENV: ${ONEMARKET_ENV:-SIM}")
        self.allowed("Write", file_path="cpp/tests/x.cpp", content="ONEMARKET_ENV=PROD")
        self.allowed("Write", file_path="docs/runbooks/x.md", content="ONEMARKET_ENV=PROD")

    def test_secrets(self):
        # Split so that secret scanners do not flag this file.
        for kind in ("", "RSA ", "ENCRYPTED "):
            self.blocked("Write", file_path="go/x", content=f"-----BEGIN {kind}PRIVATE" + " KEY-----")
        self.blocked("Write", file_path="go/x", content="AKIA" + "A" * 16)
        self.blocked("Edit", file_path="go/x", old_string="a", new_string="password = " + "'hunter2hunter2'")
        self.allowed("Write", file_path="go/x", content="password = '${DB_PASSWORD}'")

    def test_unrelated_tools(self):
        self.allowed("Read", file_path="CLAUDE.md")
        self.allowed("mcp__notes__create", title="x", body="see CLAUDE.md")


if __name__ == "__main__":
    unittest.main()
