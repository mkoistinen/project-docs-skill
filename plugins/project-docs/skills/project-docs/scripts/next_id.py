#!/usr/bin/env python3
"""Reserve the next free ID in a project record, so parallel sessions never
pick the same one.

When several Claude sessions work in one repo at once, some in worktrees, each
reads "the next free DEC- is DEC-418" and writes it minutes later, and two
sessions reading at the same time both write DEC-418. A reservation takes the
number at once, under a lock held only for that read-and-write, so there is no
lock for a session to forget or to die holding.

Usage::

    python docs/next_id.py DEC --for "Cache on disk"   # prints DEC-425
    python docs/next_id.py PAY-EXP                     # another record's prefix (docs/records.json)
    python docs/next_id.py TASK                        # a record with a roadmap.md has tasks
    python docs/next_id.py --list                      # every reservation
    python docs/next_id.py --release DEC-425           # a reservation not used after all

The next number is one more than the highest of:

1. every ID reserved before;
2. every ID defined in the working tree of every worktree of this repo,
   uncommitted entries included;
3. every ID defined on any local branch.

The reservations live in the git common directory (`.git/record-ids.json`,
locked through `.git/record-ids.lock`), which main and every worktree
share, and which is never committed. The first run writes a baseline: the
highest number of each prefix defined at that moment. check_docs.py reports
any ID above the baseline that was never reserved, and does not report a
reserved number as a gap until it is released. Releasing a number below the
highest one leaves a gap the checker reports from then on: write a short
"Never used" entry for it instead of releasing it.

Outside a git repository there is nowhere to keep reservations: the script
prints the next free number in the record and says it is not reserved, and
check_docs.py skips both reservation checks.

Stdlib only, like the other record tools. POSIX only (fcntl).
"""

from __future__ import annotations

import argparse
import fcntl
import json
import re
import subprocess
import sys
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

import records

STATE_NAME = "record-ids.json"
LOCK_NAME = "record-ids.lock"
ANCHOR = re.compile(r'<a id="([A-Z]+(?:-[A-Z]+)*-\d{3})"></a>')


def git(*args: str, cwd: Path = records.ROOT) -> str:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True,
                          check=True).stdout


def common_dir() -> Path | None:
    """The git directory every worktree shares, or None outside a git repo."""
    try:
        out = git("rev-parse", "--path-format=absolute", "--git-common-dir").strip()
    except (subprocess.CalledProcessError, FileNotFoundError):
        return None
    return Path(out)


def record_folders() -> list[str]:
    """Each record's folder, relative to the repo root."""
    return [str(r.docs.relative_to(records.ROOT)) for r in records.load()]


def split(entry_id_or_prefix: str) -> tuple[records.Record, str]:
    """`PAY-EXP` or `PAY-EXP-031` -> (the record with namespace PAY-, `PAY-EXP`)."""
    prefix = re.sub(r"-\d{3}$", "", entry_id_or_prefix.upper())
    # Longest namespace first, so PAY-D is the payments record, not a main
    # record prefix named "PAY".
    for r in sorted(records.load(), key=lambda r: -len(r.namespace)):
        if prefix.startswith(r.namespace) and prefix[len(r.namespace):] in r.prefixes():
            return r, prefix
    known = ", ".join(sorted({r.namespace + p for r in records.load() for p in r.prefixes()}))
    raise SystemExit(f"unknown prefix {entry_id_or_prefix!r}; one of: {known}")


# Examples of the entry format sit in HTML comments, code fences and inline
# code (every template has one); an anchor there defines nothing, and counting
# it made the first reservation in a new record DEC-002 instead of DEC-001.
NOT_LIVE = re.compile(r"<!--.*?-->|^[ \t]*```.*?^[ \t]*```|`[^`\n]*`", re.DOTALL | re.MULTILINE)


def anchors(text: str) -> set[str]:
    return set(ANCHOR.findall(NOT_LIVE.sub("", text)))


def defined_everywhere() -> set[str]:
    """Every live ID anchor in any worktree's files, or on any local branch."""
    folders = record_folders()
    found: set[str] = set()
    for line in git("worktree", "list", "--porcelain").splitlines():
        if not line.startswith("worktree "):
            continue
        tree = Path(line[len("worktree "):])
        for folder in folders:
            for page in (tree / folder).glob("*.md"):
                try:
                    found |= anchors(page.read_text(encoding="utf-8"))
                except OSError:
                    pass
    # Each branch's pages, read whole (a line-by-line grep cannot tell an
    # anchor inside a comment from a real one). Branches share most of their
    # files, so each distinct blob is read once.
    blobs: set[str] = set()
    for ref in git("for-each-ref", "--format=%(refname)", "refs/heads").split():
        for row in git("ls-tree", "-r", ref, "--", *folders).splitlines():
            meta, _, path = row.partition("\t")
            if path.endswith(".md") and meta.split()[1] == "blob":
                blobs.add(meta.split()[2])
    if blobs:
        out = subprocess.run(["git", "cat-file", "--batch"], input=("\n".join(sorted(blobs)) + "\n").encode(),
                             cwd=records.ROOT, capture_output=True).stdout
        pos = 0
        while pos < len(out):         # "<sha> blob <size>\n<content>\n", one per blob
            end = out.index(b"\n", pos)
            size = int(out[pos:end].split()[2])
            found |= anchors(out[end + 1:end + 1 + size].decode("utf-8", "replace"))
            pos = end + 1 + size + 1
    return found


def highest(ids, prefix: str) -> int:
    pattern = re.compile(rf"{re.escape(prefix)}-(\d{{3}})")
    return max((int(m.group(1)) for i in ids if (m := pattern.fullmatch(i))), default=0)


def all_prefixes() -> list[str]:
    return [r.namespace + p for r in records.load() for p in r.prefixes()]


@contextmanager
def locked_state(write: bool):
    """The reservation state, under an exclusive lock; saved on exit if `write`."""
    gitdir = common_dir()
    if gitdir is None:
        raise SystemExit("not in a git repository; reservations live in its common directory")
    path = gitdir / STATE_NAME
    with open(gitdir / LOCK_NAME, "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            state = json.loads(path.read_text()) if path.exists() else None
            if state is None:
                found = defined_everywhere()
                state = {"_comment": "Record ID reservations (next_id.py). "
                                     "Not committed; shared by every worktree.",
                         "baseline": {p: highest(found, p) for p in all_prefixes()},
                         "reserved": {}}
                write = True
            # A record added after the first run has no
            # baseline yet: give its prefixes one now, so IDs written without
            # a reservation are reported for it as for the others.
            missing = [p for p in all_prefixes() if p not in state["baseline"]]
            if missing:
                found = defined_everywhere()
                for p in missing:
                    state["baseline"][p] = highest(found, p)
                write = True
            yield state
            if write:
                tmp = path.with_suffix(".tmp")
                tmp.write_text(json.dumps(state, indent=2) + "\n")
                tmp.replace(path)
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


def load_state() -> dict | None:
    """The state for reading, or None if nothing was ever reserved here."""
    gitdir = common_dir()
    path = gitdir / STATE_NAME if gitdir else None
    if not path or not path.exists():
        return None
    return json.loads(path.read_text())


def reserved_ids() -> set[str]:
    """Every reserved ID, written or not (check_docs.py: not a gap yet)."""
    state = load_state()
    return set(state["reserved"]) if state else set()


def unreserved(ids: set[str]) -> list[str]:
    """IDs above the baseline that were never reserved (check_docs.py uses this)."""
    state = load_state()
    if state is None:
        return []
    out = []
    for i in ids:
        prefix, number = i.rsplit("-", 1)
        if prefix in state["baseline"] and int(number) > state["baseline"][prefix] \
                and i not in state["reserved"]:
            out.append(i)
    return sorted(out)


def reserve(prefix_arg: str, purpose: str) -> str:
    _, prefix = split(prefix_arg)
    with locked_state(write=True) as state:
        n = max(highest(state["reserved"], prefix), highest(defined_everywhere(), prefix),
                state["baseline"].get(prefix, 0)) + 1
        entry_id = f"{prefix}-{n:03d}"
        state["reserved"][entry_id] = {
            "at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
            "for": purpose,
            "worktree": str(Path.cwd()),
        }
    return entry_id


def release(entry_id: str) -> str:
    split(entry_id)
    entry_id = entry_id.upper()
    with locked_state(write=True) as state:
        if entry_id not in state["reserved"]:
            raise SystemExit(f"{entry_id} is not reserved")
        if entry_id in defined_everywhere():
            raise SystemExit(f"{entry_id} is already written in a record; remove the entry first")
        del state["reserved"][entry_id]
    return entry_id


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("prefix", nargs="?", help="DEC, EXP, OPEN, TASK, or with a namespace PAY-DEC, ...")
    p.add_argument("--for", dest="purpose", default="",
                   help="what the entry is about, kept with the reservation")
    p.add_argument("--count", type=int, default=1, help="reserve this many in a row")
    p.add_argument("--list", action="store_true", help="show every reservation")
    p.add_argument("--release", metavar="ID", help="drop a reservation that was not used")
    a = p.parse_args(argv)
    if a.list:
        state = load_state() or {"reserved": {}}
        written = defined_everywhere()
        for i, r in sorted(state["reserved"].items(), key=lambda kv: kv[1]["at"]):
            mark = "written" if i in written else "pending"
            print(f"{i:<12} {mark:<8} {r['at']}  {r['for']}")
        return 0
    if a.release:
        print(f"released {release(a.release)}")
        return 0
    if not a.prefix:
        p.error("give a prefix, --list or --release")
    if common_dir() is None:
        # No git: nowhere to keep a reservation, so give the next free number
        # in the record as it stands. Two sessions could still pick the same one.
        record, prefix = split(a.prefix)
        found: set[str] = set()
        for page in record.docs.glob("*.md"):
            found |= anchors(page.read_text(encoding="utf-8"))
        n = highest(found, prefix)
        for k in range(1, max(1, a.count) + 1):
            print(f"{prefix}-{n + k:03d}")
        print("not a git repository: the next free number, not reserved", file=sys.stderr)
        return 0
    for _ in range(max(1, a.count)):
        print(reserve(a.prefix, a.purpose))
    return 0


if __name__ == "__main__":
    sys.exit(main())
