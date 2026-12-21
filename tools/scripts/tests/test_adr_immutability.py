"""Tests for check_adr_immutability.py, run against throwaway git repositories."""
import os
import subprocess
import sys
import tempfile
import unittest

SCRIPT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "check_adr_immutability.py")
# Keep the developer's git configuration, hooks and repository out of the tests.
CLEAN_ENV = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "GITHUB_"))}
CLEAN_ENV.update(
    GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
    GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
    GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid",
)
ZEROS = "0" * 40
ONE, TWO = "adr/ADR-0001-one.md", "adr/ADR-0002-two.md"


def adr(number=1, title="One", status="Proposed", approver=None, on=None, supersedes="none", body="Text.", date="2026-12-13"):
    accepted = status == "Accepted"
    return (
        "# ADR-%04d: %s\n\nStatus: %s\nApprover: %s\nApproved-on: %s\nDate: %s\nTasks: P00-E04-T02\nSupersedes: %s\n\n## Context\n%s\n"
        % (number, title, status, approver or ("A Human" if accepted else "PENDING_HUMAN"),
           on or ("2026-12-14" if accepted else "PENDING_HUMAN"), date, supersedes, body)
    )


def index(*rows):
    lines = ["# Index", "", "| ADR | Title | Status | Supersedes | Superseded by |", "|---|---|---|---|---|"]
    for number, title, status, supersedes, by in rows:
        lines.append("| [%04d](ADR-%04d-%s.md) | %s | %s | %s | %s |" % (number, number, title.lower(), title, status, supersedes, by))
    return "\n".join(lines) + "\n\nStatus: Proposed\n"  # the real README holds a template


def one(status="Proposed"):
    return (1, "One", status, "none", "none")


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="adr test ")
        self.addCleanup(folder.cleanup)
        self.top = folder.name
        self.root = os.path.join(self.top, "work tree")
        os.mkdir(self.root)

    def git(self, *args, root=None):
        return subprocess.run(["git", "-C", root or self.root] + list(args), env=CLEAN_ENV, check=True,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE).stdout.decode().strip()

    def put(self, path, text):
        full = os.path.join(self.root, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "wb") as handle:
            handle.write(text if isinstance(text, bytes) else text.encode())

    def remove(self, path):
        os.remove(os.path.join(self.root, path))

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", "c")
        return self.git("rev-parse", "HEAD")

    def start(self, status="Accepted"):
        """A repository with ADR-0001 committed on main."""
        self.git("init", "-q", "-b", "main")
        self.put(ONE, adr(status=status))
        self.put("adr/README.md", index(one(status)))
        return self.commit()

    def check(self, *args, **env):
        result = subprocess.run([sys.executable, SCRIPT, "--root", self.root] + list(args), env=dict(CLEAN_ENV, **env),
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        return result.returncode, result.stdout.decode()

    def passes(self, *args, **env):
        code, out = self.check(*args, **env)
        self.assertEqual(code, 0, out)
        return out

    def fails(self, message, *args, **env):
        code, out = self.check(*args, **env)
        self.assertEqual(code, 1, out)
        self.assertIn(message, out)
        return out


class Format(Case):
    """No git at all: format and index still run, and history says SKIPPED."""

    def only(self, text, status="Proposed"):
        self.put(ONE, text)
        self.put("adr/README.md", index(one(status)))

    def test_each_status_word(self):
        for status in ("Proposed", "Accepted", "Rejected", "Superseded"):
            with self.subTest(status=status):
                self.only(adr(status=status), status)
                out = self.passes()
                self.assertIn("adr-history: SKIPPED", out)
                self.assertNotIn("adr-history: ok", out)
                self.assertNotIn("PASSED", out)

    def test_status_variants_are_malformed(self):
        good = "Status: Accepted\n"
        for variant in (
            "**Status:** Accepted", "**Status**: Accepted", "**Status: Accepted**", "- Status: Accepted",
            "* Status: Accepted", "> Status: Accepted", "| Status | Accepted |", "### Status: Accepted",
            "_Status_: Accepted", "`Status: Accepted`", "<b>Status</b>: Accepted", "1. Status: Accepted",
            "status: Accepted", "STATUS: Accepted", "Status: accepted", "Status: ACCEPTED", "Status: **Accepted**",
            "Status : Accepted", "Status:Accepted", "Status:  Accepted", "Status:\tAccepted", " Status: Accepted",
            "Status: Accepted ", "Status: Accepted.", "Status: Accepted by A", "Status: Superseded by ADR-0002",
            "Status: Accepted", "Status: Accepted​", "Status: Аccepted", "Status Accepted", "Status: Draft",
            "Status:", "", "Status: Accepted\nStatus: Accepted", "Status: Accepted\nStatus: Proposed",
        ):
            with self.subTest(variant=variant):
                self.only(adr(status="Accepted").replace(good, variant + "\n"), "Accepted")
                self.fails("adr-format: FAILED")

    def test_second_status_in_the_body_is_malformed(self):
        for line in ("Status: Accepted", "**Status:** Accepted", "- Status: Accepted", "| Status | Accepted |", "status accepted"):
            with self.subTest(line=line):
                self.only(adr(body="Text.\n\n" + line))
                self.fails("second status line")

    def test_ordinary_prose_is_fine(self):
        self.only(adr(body="## Evidence status\n| Fact | Status |\nThe status: it depends.\nStatuses vary.\nStatus codes are listed."))
        self.passes()

    def test_bytes(self):
        for name, data in {
            "CRLF": adr().replace("\n", "\r\n"), "BOM": "﻿" + adr(), "latin-1": adr(body="é").encode("latin-1"),
        }.items():
            with self.subTest(name=name):
                self.only(data)
                self.fails("adr-format: FAILED")

    def test_field_values(self):
        for name, text, status in [
            ("accepted without approver", adr(status="Accepted", approver="PENDING_HUMAN"), "Accepted"),
            ("accepted without date", adr(status="Accepted", on="PENDING_HUMAN"), "Accepted"),
            ("impossible date", adr(status="Accepted", on="2026-02-30"), "Accepted"),
            ("wrong date form", adr(status="Accepted", on="14/12/2026"), "Accepted"),
            ("approver while proposed", adr(approver="A Human"), "Proposed"),
            ("bad Date", adr(date="soon"), "Proposed"),
            ("bad Supersedes", adr(supersedes="0002"), "Proposed"),
            ("missing field", adr().replace("Tasks: P00-E04-T02\n", ""), "Proposed"),
            ("unknown field", adr().replace("Tasks:", "Extra: x\nTasks:"), "Proposed"),
            ("title number", adr(number=2), "Proposed"),
            ("no title", adr().replace("# ADR-0001: One\n", ""), "Proposed"),
        ]:
            with self.subTest(name=name):
                self.only(text, status)
                self.fails("adr-format: FAILED")

    def test_file_names_and_kinds(self):
        self.only(adr())
        for path in ("adr/notes.txt", "adr/ADR-1-x.md", "adr/adr-0002-x.md", "adr/ADR-0002-X.md", "adr/old/ADR-0002-x.md"):
            with self.subTest(path=path):
                self.put(path, adr(2))
                self.fails("not an ADR file name")
                self.remove(path)
        os.chmod(os.path.join(self.root, ONE), 0o755)
        self.fails("non-executable")
        self.remove(ONE)
        os.symlink("README.md", os.path.join(self.root, ONE))
        self.fails("mode 120000")

    def test_duplicate_number(self):
        self.only(adr())
        self.put("adr/ADR-0001-other.md", adr(title="Other"))
        self.fails("number 0001 is already used")

    def test_index(self):
        self.put(ONE, adr())
        for name, text, message in [
            ("missing row", index(), "does not list"),
            ("extra row", index(one(), (2, "Two", "Proposed", "none", "none")), "which does not exist"),
            ("listed twice", index(one(), one()), "listed twice"),
            ("wrong status", index(one("Accepted")), "has status"),
            ("wrong title", index(one()).replace("| One |", "| Uno |"), "has title"),
            ("wrong case in link", index(one()).replace("0001-one.md", "0001-One.md"), "does not list"),
            ("wrong supersedes", index((1, "One", "Proposed", "0002", "none")), "has supersedes"),
        ]:
            with self.subTest(name=name):
                self.put("adr/README.md", text)
                self.fails(message)
        self.remove("adr/README.md")
        self.fails("adr/README.md: missing")

    def test_supersession_is_recorded_only_in_the_new_adr_and_the_index(self):
        self.put(ONE, adr(status="Accepted"))
        self.put(TWO, adr(2, "Two", "Accepted", supersedes="ADR-0001"))
        self.put("adr/README.md", index((1, "One", "Superseded", "none", "0002"), (2, "Two", "Accepted", "0001", "none")))
        self.passes()
        self.put("adr/README.md", index(one("Accepted"), (2, "Two", "Accepted", "0001", "none")))
        self.fails("row 0001 has status Accepted, expected Superseded")
        # A proposal supersedes nothing yet.
        self.put(TWO, adr(2, "Two", supersedes="ADR-0001"))
        self.put("adr/README.md", index(one("Accepted"), (2, "Two", "Proposed", "0001", "none")))
        self.passes()
        self.put(TWO, adr(2, "Two", supersedes="ADR-0009"))
        self.fails("not another ADR")


class History(Case):
    """Committed base, changed working tree."""

    def test_no_commits_is_skipped(self):
        self.git("init", "-q", "-b", "main")
        self.put(ONE, adr())
        self.put("adr/README.md", index(one()))
        self.assertIn("adr-history: SKIPPED", self.passes())
        self.put(ONE, adr().replace("Status: ", "**Status:** "))
        self.assertIn("adr-history: SKIPPED", self.fails("adr-format: FAILED"))

    def test_unchanged(self):
        self.start()
        self.assertIn("adr-history: ok", self.passes())

    def test_accepted_edit(self):
        self.start()
        for text in (adr(status="Accepted", body="Text!"), adr(status="Accepted") + "\n", adr(status="Accepted", on="2026-12-15"),
                     adr(status="Accepted", approver="B Human")):
            self.put(ONE, text)
            self.fails("was edited")

    def test_accepted_delete(self):
        self.start()
        self.remove(ONE)
        self.put("adr/README.md", index())
        self.fails("deleted or renamed")

    def test_accepted_rename(self):
        self.start()
        self.git("mv", ONE, "adr/ADR-0001-uno.md")
        self.put("adr/README.md", index(one("Accepted")).replace("one.md", "uno.md"))
        out = self.fails("deleted or renamed")
        self.assertIn("must start as Proposed", out)

    def test_accepted_mode_change_and_symlink(self):
        self.start()
        os.chmod(os.path.join(self.root, ONE), 0o755)
        self.fails("mode changed from 100644 to 100755")
        self.remove(ONE)
        os.symlink("README.md", os.path.join(self.root, ONE))
        self.fails("mode changed from 100644 to 120000")

    def test_accepted_downgrade(self):
        self.start()
        for status in ("Proposed", "Rejected", "Superseded"):
            with self.subTest(status=status):
                self.put(ONE, adr(status=status))
                self.put("adr/README.md", index(one(status)))
                self.fails("was edited")

    def test_unreadable_base_is_immutable(self):
        self.git("init", "-q", "-b", "main")
        self.put(ONE, adr(status="Accepted").replace("Status:", "**Status:**"))
        self.put("adr/README.md", index(one()))
        self.commit()
        self.put(ONE, adr())
        self.fails("unreadable, so treated as Accepted, on the base and was edited")

    def test_accepting(self):
        self.start("Proposed")
        self.put("adr/README.md", index(one("Accepted")))
        self.put(ONE, adr(status="Accepted"))
        self.passes()
        for name, text in [
            ("body", adr(status="Accepted", body="Other.")),
            ("title", adr(status="Accepted", title="One ")),
            ("date", adr(status="Accepted", date="2026-12-12")),
            ("extra line", adr(status="Accepted") + "x\n"),
        ]:
            with self.subTest(name=name):
                self.put(ONE, text)
                self.fails("may alter only Status, Approver and Approved-on")
        self.put(ONE, adr(status="Accepted", approver="PENDING_HUMAN"))
        self.fails("needs a named Approver")

    def test_accepting_cannot_hide_an_edit_in_lines_like_the_header(self):
        self.git("init", "-q", "-b", "main")
        self.put(ONE, adr(body="Approver: x"))
        self.put("adr/README.md", index(one()))
        self.commit()
        self.put(ONE, adr(status="Accepted", body="Approver: y"))
        self.put("adr/README.md", index(one("Accepted")))
        self.fails("may alter only")

    def test_proposed_may_change_freely(self):
        self.start("Proposed")
        self.put(ONE, adr(body="Rewritten."))
        self.passes()

    def test_rejected(self):
        self.start("Rejected")
        self.put(ONE, adr(status="Accepted"))
        self.put("adr/README.md", index(one("Accepted")))
        self.fails("only a Proposed ADR can be accepted")
        self.remove(ONE)
        self.put("adr/README.md", index())
        self.fails("keeps its file and number")

    def test_new_adr(self):
        self.start()
        self.put(TWO, adr(2, "Two"))
        self.put("adr/README.md", index(one("Accepted"), (2, "Two", "Proposed", "none", "none")))
        self.passes()
        for status in ("Accepted", "Rejected", "Superseded"):
            with self.subTest(status=status):
                self.put(TWO, adr(2, "Two", status))
                self.put("adr/README.md", index(one("Accepted"), (2, "Two", status, "none", "none")))
                self.fails("must start as Proposed")

    def test_branch_behind_main_is_compared_with_the_fork_point(self):
        self.start("Proposed")
        self.git("checkout", "-q", "-b", "topic")
        self.git("checkout", "-q", "main")
        self.put(ONE, adr(status="Accepted"))
        self.put("adr/README.md", index(one("Accepted")))
        self.commit()
        self.git("checkout", "-q", "topic")
        self.put(ONE, adr(body="Still a draft here."))
        self.passes()


class CommittedHistory(Case):
    """Commits on a branch other than main, with no main to compare with."""

    def begin(self, status="Proposed", branch="topic"):
        self.git("init", "-q", "-b", branch)
        self.save(status)
        return self.commit()

    def save(self, status="Accepted", **fields):
        self.put(ONE, adr(status=status, **fields))
        self.put("adr/README.md", index(one(status)))

    def test_edit_committed_after_acceptance(self):
        for branch in ("topic", "main"):
            for change in (dict(body="Edited."), dict(approver="B Human"), dict(on="2026-12-15")):
                with self.subTest(branch=branch, change=change):
                    self.root = tempfile.mkdtemp(dir=self.top)
                    self.begin(branch=branch)
                    self.save()
                    accepted = self.commit()
                    self.assertIn("adr-history: ok", self.passes())
                    self.save(**change)
                    edited = self.commit()
                    out = self.fails("is Accepted on the base and was edited")
                    self.assertIn("commit %s, compared with its parent %s" % (edited[:12], accepted[:12]), out)
                    # A later commit does not bury it, and neither does restoring the text.
                    self.save()
                    self.commit()
                    self.commit()
                    self.fails("commit %s" % edited[:12])

    def test_acceptance_in_the_first_commit_counts(self):
        self.begin("Accepted")
        self.save(body="Edited.")
        self.commit()
        self.fails("was edited")

    def test_delete_rename_and_mode_after_acceptance(self):
        def delete():
            self.remove(ONE)
            self.put("adr/README.md", index())

        def rename():
            self.git("mv", ONE, "adr/ADR-0001-uno.md")
            self.put("adr/README.md", index(one("Accepted")).replace("one.md", "uno.md"))

        def mode():
            os.chmod(os.path.join(self.root, ONE), 0o755)
            self.commit()
            os.chmod(os.path.join(self.root, ONE), 0o644)

        for change, message in ((delete, "deleted or renamed"), (rename, "deleted or renamed"), (mode, "mode changed")):
            with self.subTest(change=change.__name__):
                self.root = tempfile.mkdtemp(dir=self.top)
                self.begin("Accepted")
                change()
                self.commit()
                self.fails(message)

    def test_acceptance_that_edits_the_text(self):
        self.begin()
        self.save(body="Edited while accepting.")
        self.commit()
        self.fails("may alter only Status, Approver and Approved-on")

    def test_working_tree_is_still_compared_with_head(self):
        self.begin("Accepted")
        self.save(body="Edited.")
        self.fails("was edited")

    def test_merge_of_an_acceptance(self):
        self.begin()
        self.git("checkout", "-q", "-b", "side")
        self.save()
        self.commit()
        self.git("checkout", "-q", "topic")
        self.save("Proposed", body="Draft edited here.")
        self.commit()
        # The side branch wins. Its acceptance was already checked there.
        self.git("merge", "-q", "-X", "theirs", "--no-commit", "side")
        self.save()
        self.commit()
        self.passes()

    def test_edit_made_by_a_merge_commit(self):
        self.begin("Accepted")
        self.git("checkout", "-q", "-b", "side")
        self.put("other.txt", "x")
        self.commit()
        self.git("checkout", "-q", "topic")
        self.commit()
        self.git("merge", "-q", "--no-ff", "--no-commit", "side")
        self.save(body="Edited in the merge.")
        self.commit()
        self.fails("was edited")

    def test_message_says_what_was_compared(self):
        first = self.begin()
        self.assertIn("adr-history: ok (working tree against %s, which is HEAD because there is no main; 0 Accepted there. "
                      "Each of 0 commits against its parents)" % first[:12], self.passes())
        self.save()
        head = self.commit()
        self.assertIn("working tree against %s, which is HEAD because there is no main; 1 Accepted there. "
                      "Each of 1 commits against its parents" % head[:12], self.passes())
        self.git("branch", "main")
        self.assertIn("where HEAD left refs/heads/main; 1 Accepted there. Each of 1 commits", self.passes())

    def test_shallow_clone_is_skipped_not_passed(self):
        self.begin("Accepted")
        self.commit()
        shallow = os.path.join(self.top, "shallow")
        subprocess.run(["git", "clone", "-q", "--depth", "1", "file://" + self.root, shallow], env=CLEAN_ENV, check=True)
        self.git("remote", "remove", "origin", root=shallow)
        self.root = shallow
        out = self.passes()
        self.assertIn("adr-history: SKIPPED, this clone is shallow", out)
        self.assertNotIn("adr-history: ok", out)
        self.save(body="Edited.")
        self.fails("was edited")


class ContinuousIntegration(Case):
    """--ci, with an origin to fetch from."""

    def setUp(self):
        super().setUp()
        self.origin = os.path.join(self.top, "origin.git")
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", self.origin], env=CLEAN_ENV, check=True)

    def start(self, status="Accepted"):
        commit = super().start(status)
        self.git("remote", "add", "origin", self.origin)
        self.git("push", "-q", "origin", "main")
        return commit

    def edit(self):
        self.put(ONE, adr(status="Accepted", body="Edited."))
        return self.commit()

    def push(self, before, ref="main"):
        return dict(EVENT_NAME="push", REF="refs/heads/" + ref, DEFAULT_BRANCH="main", BEFORE=before)

    PULL = dict(EVENT_NAME="pull_request", REF="refs/pull/1/merge", DEFAULT_BRANCH="main", BASE_REF="main")

    def test_pull_request(self):
        self.start()
        self.git("checkout", "-q", "-b", "topic")
        self.commit()
        self.assertIn("adr-history: ok", self.passes("--ci", **self.PULL))
        self.edit()
        self.fails("was edited", "--ci", **self.PULL)

    def test_pull_request_uses_the_current_base_tip(self):
        self.start("Proposed")
        self.git("checkout", "-q", "-b", "topic")
        self.put(ONE, adr(body="Edited while main accepted it."))
        self.commit()
        self.git("checkout", "-q", "main")
        self.put(ONE, adr(status="Accepted"))
        self.put("adr/README.md", index(one("Accepted")))
        self.commit()
        self.git("push", "-q", "origin", "main")
        self.git("checkout", "-q", "topic")
        self.fails("was edited", "--ci", **self.PULL)

    def test_pull_request_without_a_base_fails(self):
        self.start()
        self.fails("cannot fetch", "--ci", **dict(self.PULL, BASE_REF="gone"))
        self.fails("cannot fetch", "--ci", **dict(self.PULL, BASE_REF=""))

    def test_head_is_the_commit_not_the_working_tree(self):
        self.start()
        self.git("checkout", "-q", "-b", "topic")
        self.edit()
        self.put(ONE, adr(status="Accepted"))
        self.fails("was edited", "--ci", **self.PULL)

    def test_push_compares_with_before(self):
        before = self.start()
        self.edit()
        self.fails("was edited", "--ci", **self.push(before))

    def test_first_push_is_skipped_but_still_checks_format(self):
        self.start()
        out = self.passes("--ci", **self.push(ZEROS))
        self.assertIn("adr-history: SKIPPED, first push", out)
        self.put(ONE, adr(status="Accepted", on="someday"))
        self.commit()
        self.fails("adr-format: FAILED", "--ci", **self.push(ZEROS))

    def test_new_branch_falls_back_to_the_default_branch(self):
        self.start()
        self.git("checkout", "-q", "-b", "topic")
        self.edit()
        self.fails("was edited", "--ci", **self.push(ZEROS, "topic"))

    def test_lost_before(self):
        self.start()
        self.edit()
        gone = "1" * 40
        self.fails("force push?", "--ci", **self.push(gone))
        self.fails("was edited", "--ci", **self.push(gone, "topic"))

    def test_before_is_fetched_when_it_is_not_local(self):
        before = self.start()
        shallow = os.path.join(self.top, "shallow clone")
        self.edit()
        self.git("push", "-q", "origin", "main")
        subprocess.run(["git", "clone", "-q", "--depth", "1", "file://" + self.origin, shallow], env=CLEAN_ENV, check=True)
        self.git("config", "uploadpack.allowAnySHA1InWant", "true", root=self.origin)
        self.root = shallow
        self.fails("was edited", "--ci", **self.push(before))

    def test_merging_main_into_a_branch_is_not_a_violation(self):
        self.start("Proposed")
        self.git("checkout", "-q", "-b", "topic")
        before = self.commit()
        self.git("checkout", "-q", "main")
        self.put(ONE, adr(body="Edited, then accepted."))
        self.commit()
        self.put(ONE, adr(status="Accepted", body="Edited, then accepted."))
        self.put("adr/README.md", index(one("Accepted")))
        self.commit()
        self.git("push", "-q", "origin", "main")
        self.git("checkout", "-q", "topic")
        self.git("merge", "-q", "main")
        self.passes("--ci", **self.push(before, "topic"))

    def test_unusable_events_fail(self):
        self.start()
        for env in (dict(), dict(DEFAULT_BRANCH="main"), dict(self.push(""), BEFORE=""), dict(self.push("HEAD")),
                    dict(self.PULL, EVENT_NAME="schedule"), dict(self.PULL, DEFAULT_BRANCH="")):
            with self.subTest(env=env):
                self.fails("adr-history: FAILED", "--ci", **env)

    def test_case_variant_of_the_folder(self):
        self.start()
        blob = self.git("hash-object", "-w", os.path.join(self.root, ONE))
        self.git("update-index", "--add", "--cacheinfo", "100644,%s,ADR/ADR-0001-one.md" % blob)
        self.git("commit", "-q", "-m", "c")
        self.fails("not an ADR file name", "--ci", **self.PULL)


if __name__ == "__main__":
    unittest.main()
