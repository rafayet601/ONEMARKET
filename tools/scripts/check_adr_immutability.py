#!/usr/bin/env python3
"""Check the decision records in adr/ against the rules in adr/README.md.

Always: header grammar, file names, unique numbers, and the README index.
Against a base commit: an ADR Accepted there must keep its path, mode and bytes;
accepting one may change only Status, Approver and Approved-on; new ADRs start
as Proposed.

Usage:
  check_adr_immutability.py                 local: working tree against main, and,
                                            when no origin branch exists, every
                                            commit against its parents
  check_adr_immutability.py --ci            GitHub Actions: HEAD against the base
                                            taken from the event (see ci_base)

Standard library only, so CI can run it before installing anything.

A change under test can also change this file. It is a control only when branch
protection requires it and runs it from the base version.
"""
import argparse
import datetime
import os
import re
import stat
import subprocess
import sys
from collections import namedtuple

Entry = namedtuple("Entry", "mode data")  # git file mode and raw bytes
Adr = namedtuple("Adr", "number title fields")

STATUSES = ("Proposed", "Accepted", "Rejected", "Superseded")
FIELDS = ("Status", "Approver", "Approved-on", "Date", "Tasks", "Supersedes")
PENDING = "PENDING_HUMAN"
FILE_NAME = re.compile(r"ADR-(\d{4})-[a-z0-9]+(?:-[a-z0-9]+)*\.md")
H1 = re.compile(r"# ADR-(\d{4}): (\S.*)")
# Anything a reader could take for a status line, whatever the markup.
STATUS_LIKE = re.compile(r"[\W_\d]*status[\W_]*(?::|(?:%s)\b)" % "|".join(STATUSES), re.I)
INDEX_ROW = re.compile(r"\|\s*\[(\d{4})\]\(([^)]*)\)\s*\|(.*)\|\s*")
README = "adr/README.md"
ZEROS = re.compile(r"0+")


class Malformed(ValueError):
    pass


class NoBase(Exception):
    pass


# --- Format ------------------------------------------------------------------


def iso_date(value):
    try:
        return bool(re.fullmatch(r"\d{4}-\d\d-\d\d", value)) and bool(datetime.date.fromisoformat(value))
    except ValueError:
        return False


def superseded_numbers(adr):
    return set(re.findall(r"ADR-(\d{4})", adr.fields["Supersedes"]))


def parse(data):
    """Return an Adr, or raise Malformed."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise Malformed("not UTF-8")
    if text.startswith("﻿") or "\r" in text:
        raise Malformed("has a byte order mark or carriage returns")
    lines = text.split("\n")
    title = H1.fullmatch(lines[0])
    if not title:
        raise Malformed("line 1 must be '# ADR-NNNN: <title>'")
    start = 1
    while start < len(lines) and not lines[start]:
        start += 1
    end = start
    while end < len(lines) and lines[end]:
        end += 1

    fields, status_line = {}, None
    for number in range(start, end):
        match = re.fullmatch(r"([A-Za-z-]+): (\S(?:.*\S)?)", lines[number])
        if not match or match.group(1) not in FIELDS:
            raise Malformed("line %d is not a header field: %r" % (number + 1, lines[number]))
        if match.group(1) in fields:
            raise Malformed("%s appears twice" % match.group(1))
        fields[match.group(1)] = match.group(2)
        if match.group(1) == "Status":
            status_line = number
    missing = [name for name in FIELDS if name not in fields]
    if missing:
        raise Malformed("header lacks %s" % ", ".join(missing))
    if fields["Status"] not in STATUSES:
        raise Malformed("Status must be one of %s, not %r" % (", ".join(STATUSES), fields["Status"]))
    for number, line in enumerate(lines):
        if number != status_line and STATUS_LIKE.match(re.sub(r"<[^>]*>", "", line)):
            raise Malformed("line %d looks like a second status line: %r" % (number + 1, line))

    approved = (fields["Approver"], fields["Approved-on"])
    if fields["Status"] == "Proposed" and approved != (PENDING, PENDING):
        raise Malformed("a Proposed ADR must have Approver and Approved-on set to %s" % PENDING)
    if fields["Status"] == "Accepted":
        if approved[0] == PENDING:
            raise Malformed("an Accepted ADR needs a named Approver")
        if not iso_date(approved[1]):
            raise Malformed("an Accepted ADR needs Approved-on as a real YYYY-MM-DD date")
    if not iso_date(fields["Date"]):
        raise Malformed("Date must be a real YYYY-MM-DD date")
    if not re.fullmatch(r"none|ADR-\d{4}(?:, ADR-\d{4})*", fields["Supersedes"]):
        raise Malformed("Supersedes must be 'none' or a list such as 'ADR-0001, ADR-0002'")
    return Adr(title.group(1), title.group(2), fields)


def split_tree(tree):
    """Return ({path: Adr}, errors) for everything under adr/."""
    adrs, errors, numbers = {}, [], {}
    for path, entry in sorted(tree.items()):
        if path == README and entry.mode == "100644":
            continue
        match = FILE_NAME.fullmatch(path[len("adr/"):]) if path.startswith("adr/") else None
        if not match:
            errors.append("%s: not an ADR file name (adr/ADR-NNNN-<slug>.md)" % path)
            continue
        if entry.mode != "100644":
            errors.append("%s: must be a plain, non-executable file, not mode %s" % (path, entry.mode))
            continue
        number = match.group(1)
        if number in numbers:
            errors.append("%s: number %s is already used by %s" % (path, number, numbers[number]))
        numbers[number] = path
        try:
            adr = parse(entry.data)
            if adr.number != number:
                raise Malformed("title says ADR-%s" % adr.number)
            adrs[path] = adr
        except Malformed as error:
            errors.append("%s: %s" % (path, error))
    return adrs, errors


def check_index(tree, adrs):
    if README not in tree:
        return ["%s: missing" % README]
    errors, rows = [], {}
    for line in tree[README].data.decode("utf-8", "replace").splitlines():
        match = INDEX_ROW.fullmatch(line)
        if not match:
            continue
        path = "adr/" + match.group(2)
        if path in rows:
            errors.append("%s: %s is listed twice" % (README, path))
        rows[path] = (match.group(1), [cell.strip() for cell in match.group(3).split("|")])

    known = {adr.number for adr in adrs.values()}
    accepted_by = {}
    for adr in adrs.values():
        for number in superseded_numbers(adr):
            if number not in known or number == adr.number:
                errors.append("ADR-%s supersedes ADR-%s, which is not another ADR here" % (adr.number, number))
            if adr.fields["Status"] == "Accepted":
                accepted_by.setdefault(number, set()).add(adr.number)

    for path in sorted(set(rows) - set(tree)):
        errors.append("%s: lists %s, which does not exist" % (README, path))
    for path, adr in sorted(adrs.items()):
        if path not in rows:
            errors.append("%s: does not list %s" % (README, path))
            continue
        number, cells = rows[path]
        if len(cells) != 4:
            errors.append("%s: row %s needs 5 columns" % (README, number))
            continue
        # The superseded file itself is never touched, so only the index says so.
        superseded = adr.fields["Status"] == "Accepted" and adr.number in accepted_by
        want = {
            "number": (number, adr.number),
            "title": (cells[0], adr.title),
            "status": (cells[1], "Superseded" if superseded else adr.fields["Status"]),
            "supersedes": (set(re.findall(r"\d{4}", cells[2])), superseded_numbers(adr)),
            "superseded by": (set(re.findall(r"\d{4}", cells[3])), accepted_by.get(adr.number, set())),
        }
        for name, (have, expected) in want.items():
            if have != expected:
                errors.append("%s: row %s has %s %s, expected %s" % (README, adr.number, name, have or "none", expected or "none"))
    return errors


# --- History -----------------------------------------------------------------


def without_approval(data):
    """The file with the three approval values blanked. Only for parsed ADRs."""
    return re.sub(rb"(?m)^(Status|Approver|Approved-on): .*$", rb"\1:", data, count=3)


def status_of(entry):
    """Status of a file on the base; None when it cannot be parsed."""
    try:
        return parse(entry.data).fields["Status"]
    except Malformed:
        return None


def check_history(base, head, default=None):
    """Compare two trees.

    `default` is the default branch, given when checking another branch. An ADR
    identical to the one there arrived by merge and was checked when it landed.
    """
    errors = []
    for path, old in sorted(base.items()):
        if path == README:
            continue
        status, new = status_of(old), head.get(path)
        if status in ("Accepted", None):
            label = "Accepted" if status else "unreadable, so treated as Accepted,"
            if new is None:
                errors.append("%s: is %s on the base and was deleted or renamed" % (path, label))
            elif new.mode != old.mode:
                errors.append("%s: is %s on the base and its mode changed from %s to %s" % (path, label, old.mode, new.mode))
            elif new.data != old.data:
                errors.append("%s: is %s on the base and was edited" % (path, label))
        elif status == "Rejected" and new is None:
            errors.append("%s: a Rejected ADR keeps its file and number" % path)

    for path, new in sorted(head.items()):
        old = base.get(path)
        if path == README or new == old or (default and default.get(path) == new):
            continue
        status = status_of(new)
        if old is None and status not in ("Proposed", None):
            errors.append("%s: a new ADR must start as Proposed, not %s" % (path, status))
        elif old is not None and status == "Accepted" and status_of(old) != "Accepted":
            if status_of(old) != "Proposed":
                errors.append("%s: only a Proposed ADR can be accepted" % path)
            elif without_approval(old.data) != without_approval(new.data):
                errors.append("%s: the accepting change may alter only Status, Approver and Approved-on" % path)
    return errors


# --- Git ---------------------------------------------------------------------


class Repo:
    def __init__(self, root):
        self.root = os.path.realpath(root)
        self.trees, self.blobs = {}, {}

    def git(self, *args):
        """Return stdout as bytes, or None when git fails."""
        result = subprocess.run(["git", "-C", self.root] + list(args), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        return result.stdout if result.returncode == 0 else None

    def text(self, *args):
        out = self.git(*args)
        return out.decode().strip() if out is not None else None

    def is_top_level(self):
        top = self.text("rev-parse", "--show-toplevel")
        return bool(top) and os.path.realpath(top) == self.root

    def commit(self, name):
        return self.text("rev-parse", "--verify", "--quiet", "--end-of-options", name + "^{commit}")

    def fetch(self, refspec):
        """Fetch one ref from origin and return its commit, or None."""
        if self.git("fetch", "--quiet", "--no-tags", "origin", refspec) is None:
            return None
        return self.commit("FETCH_HEAD")

    def tree(self, commit):
        """Files under adr/ in a commit, matched without regard to case."""
        if commit in self.trees:
            return self.trees[commit]
        entries = {}
        listing = self.git("ls-tree", "-r", "-z", "--full-tree", commit)
        if listing is None:
            raise NoBase("cannot read commit %s" % commit)
        for record in listing.split(b"\0"):
            if record:
                meta, _, name = record.partition(b"\t")
                path = name.decode("utf-8", "surrogateescape")
                if path.lower().startswith("adr/"):
                    mode, kind, blob = meta.decode().split()
                    if blob not in self.blobs:
                        self.blobs[blob] = self.git("cat-file", "blob", blob) if kind == "blob" else b""
                    data = self.blobs[blob]
                    if data is None:
                        raise NoBase("cannot read %s in %s" % (path, commit))
                    entries[path] = Entry(mode, data)
        self.trees[commit] = entries
        return entries

    def is_shallow(self):
        return self.text("rev-parse", "--is-shallow-repository") != "false"

    def working_tree(self):
        entries = {}
        for folder, folders, names in os.walk(os.path.join(self.root, "adr")):
            for name in names + [f for f in folders if os.path.islink(os.path.join(folder, f))]:
                if name == ".DS_Store":
                    continue
                full = os.path.join(folder, name)
                path = os.path.relpath(full, self.root).replace(os.sep, "/")
                mode = os.lstat(full).st_mode
                if stat.S_ISLNK(mode):
                    entries[path] = Entry("120000", os.readlink(full).encode())
                else:
                    with open(full, "rb") as handle:
                        entries[path] = Entry("100755" if mode & stat.S_IXUSR else "100644", handle.read())
        return entries


ORIGIN = ("refs/remotes/origin/HEAD", "refs/remotes/origin/main")


def local_base(repo):
    """Return (commit, name of the branch it came from).

    The commit is where this branch left main. Without a main it is HEAD, with no
    name, and it is None when there are no commits.
    """
    for name in ORIGIN + ("refs/heads/main",):
        if repo.commit(name):
            base = repo.text("merge-base", name, "HEAD")
            if base:
                return base, name
    return repo.commit("HEAD"), None


def check_commits(repo):
    """Compare every commit that HEAD contains with its parents.

    Return (errors, number of commits that have a parent). A root commit is the
    baseline, like a first push in CI. An ADR that a merge takes unchanged from
    one parent was checked in that parent's own history.
    """
    listing = repo.text("rev-list", "--reverse", "--topo-order", "--parents", "HEAD")
    if listing is None:
        raise NoBase("cannot list the history of HEAD")
    errors, compared = [], 0
    for line in listing.splitlines():
        commit, *parents = line.split()
        compared += bool(parents)
        new = repo.tree(commit)
        for parent in parents:
            if repo.tree(parent) == new:
                continue
            merged = {path: entry for other in parents if other != parent
                      for path, entry in repo.tree(other).items() if new.get(path) == entry}
            for error in check_history(repo.tree(parent), new, merged):
                errors.append("commit %s, compared with its parent %s: %s" % (commit[:12], parent[:12], error))
    return errors, compared


def check_local(repo, working, base, name):
    """Return (errors, what was compared, reason the history is incomplete or None)."""
    head = repo.commit("HEAD")
    errors = check_history(repo.tree(base), working)
    accepted = sum(status_of(entry) in ("Accepted", None) for path, entry in repo.tree(base).items() if path != README)
    done = "working tree against %s, %s; %d Accepted there" % (
        base[:12], "where HEAD left " + name if name else "which is HEAD because there is no main", accepted)
    if name in ORIGIN:
        return errors, done, None
    # No other copy of main is known here, so nothing else has checked these commits.
    if base != head:
        errors += check_history(repo.tree(head), working)
    found, compared = check_commits(repo)
    errors = list(dict.fromkeys(errors + found))
    if repo.is_shallow():
        return errors, done, "this clone is shallow, so earlier commits were not checked. Compared only: " + done
    return errors, done + ". Each of %d commits against its parents" % compared, None


def ci_base(repo, env):
    """Return (base commit, default branch commit or None). Base None: first push.

    EVENT_NAME, REF, DEFAULT_BRANCH always; BASE_REF for pull requests; BEFORE
    for pushes. Raises NoBase when history should exist but cannot be found.
    """
    event, default_branch = env.get("EVENT_NAME"), env.get("DEFAULT_BRANCH")
    if not default_branch:
        raise NoBase("DEFAULT_BRANCH is not set")
    if event == "pull_request":
        # The checkout is the merge commit, so compare with the current base tip.
        base = repo.fetch("refs/heads/%s" % env["BASE_REF"]) if env.get("BASE_REF") else None
        if not base:
            raise NoBase("cannot fetch the pull request's base branch")
        return base, None
    if event != "push":
        raise NoBase("unsupported event %r" % event)

    before = env.get("BEFORE") or ""
    if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", before):
        raise NoBase("BEFORE is not a commit id")
    on_default = env.get("REF") == "refs/heads/%s" % default_branch
    created = bool(ZEROS.fullmatch(before))
    if on_default and created:
        return None, None
    default = None if on_default else repo.fetch("refs/heads/%s" % default_branch)
    base = None if created else repo.commit(before) or repo.fetch(before)
    if base:
        return base, default
    if on_default:
        # The default branch is now the pushed commit, so falling back to it
        # would compare the change with itself.
        raise NoBase("the commit before this push to %s is gone (force push?)" % default_branch)
    if not default:
        raise NoBase("no previous commit and the default branch cannot be fetched")
    return default, default


# --- Driver ------------------------------------------------------------------


def report(name, errors, detail):
    for error in errors:
        print("%s: %s" % (name, error), file=sys.stderr)
    print("%s: %s" % (name, "FAILED, %d finding(s)" % len(errors) if errors else "ok (%s)" % detail))
    return bool(errors)


def main():
    default_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", default=default_root)
    parser.add_argument("--ci", action="store_true")
    args = parser.parse_args()
    repo = Repo(args.root)

    default, skipped = None, None
    try:
        if args.ci:
            base, default = ci_base(repo, os.environ)
            head = repo.tree("HEAD")
            skipped = None if base else "first push, so there is no earlier history"
        else:
            head = repo.working_tree()
            base, name = local_base(repo) if repo.is_top_level() else (None, None)
            skipped = None if base else "no commits to compare with"
        base_tree = repo.tree(base) if base else None
        default_tree = repo.tree(default) if default else None
        if not base:
            changes, detail = [], None
        elif args.ci:
            changes, detail = check_history(base_tree, head, default_tree), "HEAD against %s" % base[:12]
        else:
            changes, detail, skipped = check_local(repo, head, base, name)
    except NoBase as error:
        print("adr-history: FAILED, %s" % error, file=sys.stderr)
        return 1

    adrs, errors = split_tree(head)
    failed = report("adr-format", errors, "%d ADRs" % len(adrs))
    failed |= report("adr-index", check_index(head, adrs), README)
    if skipped and not changes:
        print("adr-history: SKIPPED, %s" % skipped)
    else:
        failed |= report("adr-history", changes, detail)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
