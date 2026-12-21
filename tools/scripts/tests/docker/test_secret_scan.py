"""The secret scan must find planted tokens, however the change tries to hide them.

Runs against the selected scanner backend. The default backend needs Docker.
"""
import base64
import hashlib
import os
import shutil
import subprocess
import tempfile
import unittest

SCRIPTS = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ROOT = os.path.dirname(os.path.dirname(SCRIPTS))
ALLOW = "gitleaks" + ":allow"


def docker_works():
    try:
        return subprocess.run(["docker", "info"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def token():
    """A synthetic string shaped like a GitHub token, made here so none is committed."""
    letters = base64.b64encode(hashlib.sha512(b"synthetic").digest()).decode()
    return "gh" + "p_" + letters.replace("+", "").replace("/", "")[:36]


@unittest.skipUnless(os.environ.get("ONEMARKET_GITLEAKS_BIN") or docker_works(), "No scanner backend available")
class SecretScan(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="secret test ")
        self.addCleanup(folder.cleanup)
        self.root = folder.name
        shutil.copytree(SCRIPTS, os.path.join(self.root, "tools", "scripts"), ignore=shutil.ignore_patterns("__pycache__"))
        os.mkdir(os.path.join(self.root, "deploy"))
        for name in (".env.example", ".gitignore", ".gitleaks.toml", "deploy/tool-images.yaml"):
            shutil.copy(os.path.join(ROOT, name), os.path.join(self.root, name))

    def put(self, path, text):
        full = os.path.join(self.root, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8") as handle:
            handle.write(text)
        return full

    def git(self, *args):
        env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
        identity = ["-c", "user.name=t", "-c", "user.email=t@example.invalid"]
        subprocess.run(["git", "-C", self.root] + identity + list(args), env=env, check=True, stdout=subprocess.DEVNULL)

    def scan(self):
        result = subprocess.run(["bash", os.path.join(self.root, "tools", "scripts", "secret_scan.sh")],
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)
        return result.returncode, result.stdout

    def finds(self, message="Finding:"):
        code, out = self.scan()
        self.assertNotEqual(code, 0, out)
        self.assertIn(message, out)
        self.assertNotIn(token(), out, "the scan printed the secret")

    def test_clean_tree_passes(self):
        code, out = self.scan()
        self.assertEqual(code, 0, out)
        self.assertIn("SKIPPED: history scan", out)

    def test_plain_token(self):
        self.put("go/a.go", 'var t = "%s"\n' % token())
        self.finds()

    def test_inline_allow_comment_is_ignored(self):
        self.put("go/a.go", 'var t = "%s" // %s\n' % (token(), ALLOW))
        self.finds()

    def test_unreadable_mode_is_still_scanned(self):
        os.chmod(self.put("go/a.go", 'var t = "%s"\n' % token()), 0o600)
        self.finds()

    def test_ignore_file_is_refused_anywhere(self):
        for path in (".gitleaksignore", "go/.gitleaksignore"):
            with self.subTest(path=path):
                full = self.put(path, "/src/go/a.go:github-pat:1\n")
                self.finds(".gitleaksignore file is not allowed")
                os.remove(full)

    def test_git_ignored_ignore_file_is_refused(self):
        self.git("init", "-q")
        self.put(".gitleaksignore", "x\n")
        with open(os.path.join(self.root, ".gitignore"), "a", encoding="utf-8") as handle:
            handle.write(".gitleaksignore\n")
        self.finds(".gitleaksignore file is not allowed")

    def test_token_left_in_history(self):
        self.git("init", "-q")
        path = self.put("go/a.go", 'var t = "%s" // %s\n' % (token(), ALLOW))
        self.commit()
        os.remove(path)
        self.commit()
        self.finds()

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "c")

    def finds_only_in(self, *passes):
        """The named passes report the token and the others report nothing."""
        code, out = self.scan()
        self.assertNotEqual(code, 0, out)
        self.assertNotIn(token(), out, "the scan printed the secret")
        sections = {}
        for section in out.split("== gitleaks: ")[1:]:
            name, _, body = section.partition("\n")
            sections[name] = "Finding:" in body
        self.assertEqual({name for name, found in sections.items() if found}, set(passes), out)
        self.assertEqual(len(sections), 4, out)

    def test_clean_history_passes(self):
        self.git("init", "-q", "-b", "topic")
        self.commit()
        code, out = self.scan()
        self.assertEqual(code, 0, out)
        self.assertIn("== gitleaks: history", out)
        self.assertNotIn("SKIPPED", out)

    def test_token_hidden_by_a_diff_attribute_then_deleted(self):
        self.git("init", "-q", "-b", "topic")
        self.put(".gitattributes", "*.go -diff\n")
        path = self.put("go/a.go", 'var t = "%s"\n' % token())
        self.commit()
        os.remove(path)
        self.commit()
        self.finds_only_in("history", "history, without paths")

    def test_token_introduced_by_a_merge_commit_then_deleted(self):
        self.git("init", "-q", "-b", "topic")
        self.commit()
        self.git("checkout", "-q", "-b", "side")
        self.put("go/side.go", "package a\n")
        self.commit()
        self.git("checkout", "-q", "topic")
        self.put("go/topic.go", "package a\n")
        self.commit()
        self.git("merge", "-q", "--no-ff", "--no-commit", "side")
        path = self.put("go/a.go", 'var t = "%s"\n' % token())
        self.commit()
        os.remove(path)
        self.commit()
        self.finds_only_in("history", "history, without paths")

    def test_paths_that_gitleaks_skips_by_default(self):
        for path in ("go.sum", "docs/a.svg", "node_modules/a/index.js", "web/package-lock.json"):
            with self.subTest(path=path):
                full = self.put(path, 'token = "%s"\n' % token())
                self.finds()
                os.remove(full)

    def test_skipped_path_in_history(self):
        self.git("init", "-q", "-b", "topic")
        path = self.put("docs/a.svg", "<!-- %s -->\n" % token())
        self.commit()
        os.remove(path)
        self.commit()
        self.finds_only_in("history, without paths")

    def test_binary_start_does_not_end_the_stream(self):
        # The first file in the stream begins like a gzip archive.
        full = os.path.join(self.root, ".a.bin")
        with open(full, "wb") as handle:
            handle.write(b"\x1f\x8b\x08\n" + token().encode() + b"\n")
        self.finds()

    def test_link_target_outside_the_tree_is_not_read(self):
        outside = tempfile.NamedTemporaryFile("w", suffix=".txt")
        self.addCleanup(outside.close)
        outside.write(token() + "\n")
        outside.flush()
        os.makedirs(os.path.join(self.root, "go"))
        os.symlink(outside.name, os.path.join(self.root, "go", "link.svg"))
        code, out = self.scan()
        self.assertEqual(code, 0, out)


if __name__ == "__main__":
    unittest.main()
