#!/usr/bin/env python3
"""Check an ID-based project record for consistency.

Checks every Markdown file in the docs folder, plus any extra files given
(typically CLAUDE.md or AGENTS.md), for:

* duplicate IDs: the same ``<a id="PREFIX-NNN"></a>`` anchor defined twice;
* entry headings: the heading right after an ID anchor must be exactly the ID
  (e.g. ``### DEC-007``), with the title on the next line. Obsidian follows
  ``#DEC-007`` links only to a heading with that exact text;
* gaps: a prefix whose numbers skip (e.g. DEC-001, DEC-003);
* dangling citations: an ID mentioned anywhere but never defined;
* broken links: a relative link whose file is missing, or whose ``#fragment``
  matches neither an explicit anchor nor a heading in the target file.

HTML comments, fenced code blocks and inline code are ignored, so templates
and examples can show the entry format without defining anything.

Uses only the Python standard library, so it runs anywhere Python 3.9+ does.
Exits 0 when clean and 1 when there are problems, printing each one.

Usage::

    python check_docs.py                       # every record in docs/records.json, plus CLAUDE.md
    python check_docs.py --docs docs/payments  # one record
    python check_docs.py --docs docs --extra CLAUDE.md README.md
    python check_docs.py --prefixes GOAL REQ Q CON DEC EXP FND OPEN RISK
    python check_docs.py --no-goal-rules          # before the record's cards are linked to goals
    python check_docs.py --base main              # before merging this branch into main

Several records: each record listed in docs/records.json is checked on
its own for duplicates, headings and gaps, but a citation of another record's
ID counts as defined if that record defines it. A record's IDs carry its
namespace (PAY-DEC-001), and the main record's patterns never match inside one.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from collections import Counter
from functools import cache
from pathlib import Path

import next_id
import records

DEFAULT_PREFIXES = records.BASE_PREFIXES
ANCHOR = re.compile(r'<a id="([^"]+)"></a>')
HEADING = re.compile(r"^#{1,6}\s+(.+?)\s*#*\s*$", re.MULTILINE)
LINK = re.compile(r"\]\(([^)\s]+)\)")
FENCE = re.compile(r"^[ \t]*```.*?^[ \t]*```", re.MULTILINE | re.DOTALL)
COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
ENTRY = re.compile(r'<a id="([^"]+)"></a>\s*\n#{1,6}[ \t]+([^\n]*)')
INLINE_CODE = re.compile(r"`[^`\n]*`")


def slug(heading: str) -> str:
    """GitHub-style anchor for a heading."""
    text = re.sub(r"[^\w\- ]", "", heading.strip().lower())
    return text.replace(" ", "-")


def live(text: str) -> str:
    """Text with HTML comments removed (templates show entry formats in comments)."""
    return COMMENT.sub("", text)


def prose(text: str) -> str:
    """Live text with fenced code blocks and inline code also removed."""
    return INLINE_CODE.sub("", FENCE.sub("", live(text)))


# Cached: every link checks its target page's anchors, and parsing the whole
# page once per link took over ten minutes on a record of about 1,000 entries.
@cache
def anchors(path: Path) -> set[str]:
    text = prose(path.read_text(encoding="utf-8"))
    return set(ANCHOR.findall(text)) | {slug(h) for h in HEADING.findall(text)}


# Long enough that a repeat is a duplicated paragraph rather than a stock
# phrase. The shortest real sentence in the record is well under this.
REPEAT_CHARS = 60


def claimed_by(base: str, docs: Path, id_pattern: re.Pattern[str]) -> set[str]:
    """IDs the base branch CITES without defining: the numbers it is waiting on.

    A citation resolves by number alone, so a branch that defines one of these
    answers the base's open citation with whatever it happens to have written
    there - and git sees no conflict, because the base's prose and the
    branch's entry disagree about nothing textually. That is how three of one
    day's collisions landed in the project this came from: `main` said
    "FND-051 resolves when the drag-tray branch lands", a second branch defined
    its own FND-051, and merging silently pointed main's sentence at the wrong
    finding. The checker even got QUIETER, because a dangling citation it had
    been reporting was now satisfied.

    Only LINKED citations count - `[FND-051](findings.md#FND-051)`, the form a
    `Depends on` line and a cross-reference use. A bare mention in prose is
    usually the opposite of a claim: *"DEC-289 and DEC-290 are taken on the
    combo-sales branch"* names a number precisely to say it is NOT this
    branch's. The true positive survives the filter,
    because main's claim on FND-051 is a linked dependency.

    `base` is the branch you are merging INTO. Pointed at a sibling branch
    instead it will also report the IDs that sibling is waiting on from the
    trunk, which are benign and resolve when the sibling merges.

    Needs git, which is why it is behind a flag rather than part of the
    ordinary single-tree run.
    """
    cited: set[str] = set()
    defined: set[str] = set()
    # The path `git show` wants is relative to the repository root, not to
    # wherever this was run from.
    try:
        root = Path(subprocess.run(["git", "rev-parse", "--show-toplevel"],
                                   capture_output=True, text=True,
                                   check=True).stdout.strip())
        where = docs.resolve().relative_to(root.resolve()).as_posix()
    except (OSError, ValueError, subprocess.CalledProcessError):
        where = docs.as_posix()           # outside a repo; let git say so
    read = 0
    for name in sorted(p.name for p in docs.glob("*.md")):
        try:
            text = subprocess.run(
                ["git", "show", f"{base}:{where}/{name}"],
                capture_output=True, text=True, check=True).stdout
        except (OSError, subprocess.CalledProcessError):
            continue                      # a file this branch adds; nothing to read
        read += 1
        defined |= {a for a in ANCHOR.findall(text) if id_pattern.fullmatch(a)}
        for target in LINK.findall(live(text)):
            _, _, fragment = target.partition("#")
            if id_pattern.fullmatch(fragment):
                cited.add(fragment)
    # ONE unreadable file is ordinary - a page this branch adds. NONE readable
    # never is: the ref is wrong, or `--docs` points somewhere git cannot
    # resolve against it, and then every lookup fails, `cited` stays empty and
    # the check reports nothing. That silence is identical to a clean result,
    # which is this check's own subject turned on itself. So it is an
    # error, not a pass.
    if not read:
        raise LookupError(
            f"--base {base}: could not read a single record page at "
            f"{where}/ in {base}, so the check saw nothing. A clean result "
            f"here would be meaningless."
        )
    return cited - defined


def check(docs: Path, extra: list[Path], prefixes: tuple[str, ...],
          base: str | None = None, goal_rules: bool = True) -> list[str]:
    record, peers = records.find(docs)
    id_pattern = re.compile(record.id_pattern(prefixes))
    # Another record's IDs: valid to cite here when that record defines them.
    peer_pattern = re.compile("|".join(p.id_pattern(prefixes) for p in peers)) if peers else None
    peer_defined: set[str] = set()
    for peer in peers:
        own = re.compile(peer.id_pattern(prefixes))
        for page in peer.docs.glob("*.md"):
            peer_defined |= {a for a in ANCHOR.findall(prose(page.read_text(encoding="utf-8")))
                             if own.fullmatch(a)}
    pages = sorted(docs.glob("*.md")) + [p for p in extra if p.exists()]
    problems: list[str] = []

    # An unresolved merge, before anything about IDs. A conflicted record file
    # parses as valid Markdown and every other check here passes over it
    # happily, so a merge committed with live markers was reported clean and
    # believed (2026-11-01).
    #
    # The two angle markers are unambiguous: git writes them at the start of a
    # line, and nothing in this record does. A bare `=======` is NOT - it is
    # also a setext underline, and a line of exactly seven in a fenced block
    # is not impossible - so it is reported only in a file that already has an
    # angle marker, which git always writes alongside it.
    for page in pages:
        lines = page.read_text(encoding="utf-8").splitlines()
        angles = [(n, line) for n, line in enumerate(lines, 1)
                  if line.startswith(("<<<<<<< ", ">>>>>>> "))]
        middles = [(n, line) for n, line in enumerate(lines, 1)
                   if line.rstrip() == "======="] if angles else []
        for n, _ in sorted(angles + middles):
            problems.append(f"{page.name}:{n}: unresolved merge conflict marker")

    # A sentence repeated inside ONE line, which is what a duplicated
    # paragraph looks like here: the record writes a paragraph as a single
    # long line, and `grep -c` counts LINES, so three copies of a Status
    # sentence read as one and were committed and then "verified" clean
    # Scoped to within a line deliberately - the same sentence in
    # two different entries is ordinary, because entries quote each other and
    # quote the user, and only a repeat inside one paragraph is always a
    # mistake.
    for page in pages:
        for n, line in enumerate(page.read_text(encoding="utf-8").splitlines(), 1):
            if len(line) < 2 * REPEAT_CHARS:
                continue
            seen: Counter[str] = Counter(
                part for part in line.split(". ") if len(part) >= REPEAT_CHARS
            )
            for part, count in seen.most_common():
                if count > 1:
                    problems.append(
                        f"{page.name}:{n}: this sentence appears {count} times in "
                        f"one line: {part[:70]}..."
                    )

    defined: Counter[str] = Counter()
    where: dict[str, list[str]] = {}
    for page in docs.glob("*.md"):
        text = prose(page.read_text(encoding="utf-8"))
        for anchor in ANCHOR.findall(text):
            if id_pattern.fullmatch(anchor):
                defined[anchor] += 1
                where.setdefault(anchor, []).append(page.name)
        for anchor, heading in ENTRY.findall(text):
            if id_pattern.fullmatch(anchor) and heading.strip() != anchor:
                problems.append(
                    f"{page.name}: heading after {anchor} should be exactly '{anchor}' "
                    f"(title on the next line), not '{heading.strip()}'"
                )

    for id_, count in sorted(defined.items()):
        if count > 1:
            problems.append(f"duplicate ID {id_} defined in {', '.join(where[id_])}")

    # An ID taken without next_id.py is how two parallel sessions came to
    # write the same one. Only IDs above the baseline written on the
    # first reservation count; without a reservation file (another machine,
    # no git) this finds nothing.
    for id_ in next_id.unreserved(set(defined)):
        problems.append(f"{id_} was never reserved: take IDs from "
                        f"next_id.py")

    numbers: dict[str, set[int]] = {}
    for id_ in defined:
        prefix, number = id_.rsplit("-", 1)
        numbers.setdefault(prefix, set()).add(int(number))
    # A number reserved by a session still writing it, often in another
    # worktree, is not a gap yet.
    pending = next_id.reserved_ids()
    for prefix, used in sorted(numbers.items()):
        missing = sorted(n for n in set(range(1, max(used) + 1)) - used
                         if f"{prefix}-{n:03d}" not in pending)
        if missing:
            listed = ", ".join(f"{prefix}-{n:03d}" for n in missing)
            problems.append(f"gap in {prefix}- numbering: {listed} not defined")

    # Whether this tree answers a citation the base is waiting on. Reported
    # whichever entry is right, because the checker cannot tell a correct
    # answer from a collision - only that a merge would resolve the base's
    # sentence to THIS entry, silently, and that the resolution is worth a
    # human's eye.
    if base:
        try:
            waiting = claimed_by(base, docs, id_pattern)
        except LookupError as exc:
            return problems + [str(exc)]
        for id_ in sorted(waiting & set(defined)):
            problems.append(
                f"{id_} is defined here and cited-but-undefined in {base}: "
                f"merging would point {base}'s citation at this entry"
            )

    for page in pages:
        text = page.read_text(encoding="utf-8")
        cited = set(id_pattern.findall(prose(text)))
        if peer_pattern:
            cited |= set(peer_pattern.findall(prose(text)))
        for id_ in sorted(cited - set(defined) - peer_defined):
            problems.append(f"{page}: cites {id_}, which is not defined")
        # `prose`, not `live`: a `[ID](file#ID)` inside backticks is a link
        # being SHOWN, not followed, and an entry that documents the link
        # format should not have to avoid writing one.
        for target in LINK.findall(prose(text)):
            if re.match(r"[a-zA-Z][a-zA-Z0-9+.-]*:", target):  # URL, mailto:, etc.
                continue
            path, _, fragment = target.partition("#")
            dest = (page.parent / path).resolve() if path else page
            if not dest.exists():
                problems.append(f"{page}: link to missing file {target}")
            elif fragment and dest.suffix == ".md" and fragment not in anchors(dest):
                problems.append(f"{page}: link to missing anchor {target}")
    if goal_rules:
        problems += goal_problems(record, peers, prefixes)
    return problems


DEPENDS = re.compile(r"^- \*\*Depends on:\*\*(.*)$", re.MULTILINE)
DONE_WHEN = re.compile(r"\*\*Done when:\*\*\s*\S")
LINK_TEXT = re.compile(r"\[([^\]]+)\]\(")


def entries(rec: records.Record, prefixes: tuple[str, ...]) -> dict[str, tuple[str, list[str]]]:
    """Every entry in a record: ID -> (its body, the IDs on its Depends on line)."""
    own = re.compile(rec.id_pattern(prefixes))
    out: dict[str, tuple[str, list[str]]] = {}
    for page in rec.docs.glob("*.md"):
        # `prose`, not `live`: an anchor shown in backticks is an example, not an entry.
        text = prose(page.read_text(encoding="utf-8"))
        marks = [(m.start(), m.group(1)) for m in ANCHOR.finditer(text) if own.fullmatch(m.group(1))]
        for (start, id_), (end, _) in zip(marks, marks[1:] + [(len(text), "")]):
            body = text[start:end]
            dm = DEPENDS.search(body)
            out[id_] = (body, LINK_TEXT.findall(dm.group(1)) if dm else [])
    return out


def goal_problems(record: records.Record, peers: list[records.Record],
                  prefixes: tuple[str, ...]) -> list[str]:
    """Every card serves a goal, and every goal says when it is done.

    The rule as its author put it: "all cards should either be a GOAL or it must be a
    dependency that leads to a goal ... There should never be a card that isn't
    relevant to a goal"; and "all goals should have a clear 'success'
    criteria". A card serves a goal when a chain of Depends on lines leads
    from it to one, in any record: the graph is built across all of them, so
    a decision here may serve a goal in another record. Only this record's
    cards are reported.
    """
    graph: dict[str, list[str]] = {}
    bodies: dict[str, str] = {}
    prefix_of: dict[str, str] = {}
    for rec in [record, *peers]:
        for id_, (body, deps) in entries(rec, prefixes).items():
            graph[id_], bodies[id_], prefix_of[id_] = deps, body, rec.base_prefix(id_)
    users: dict[str, set[str]] = {}
    for id_, deps in graph.items():
        for d in deps:
            users.setdefault(d, set()).add(id_)
    # Walk down from every goal along "is used by" reversed: whatever a goal
    # depends on, directly or through a chain, serves it.
    served: set[str] = set()
    stack = [i for i, p in prefix_of.items() if p == "GOAL"]
    while stack:
        i = stack.pop()
        for d in graph.get(i, []):
            if d not in served:
                served.add(d)
                stack.append(d)
    mine = entries(record, prefixes)
    out = []
    for id_ in sorted(mine, key=lambda i: (prefix_of[i], int(i.rsplit("-", 1)[1]))):
        p = prefix_of[id_]
        if p == "GOAL":
            if not DONE_WHEN.search(bodies[id_]):
                out.append(f"{id_} is a goal with no '- **Done when:**' line: say what success is")
        elif id_ not in served:
            out.append(f"{id_} serves no goal: add it to the Depends on line of the goal or "
                       f"sub-goal it serves, or to a card that already leads to one")
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--docs", type=Path, default=None,
                        help="docs folder (default: every record in docs/records.json)")
    parser.add_argument(
        "--extra",
        type=Path,
        nargs="*",
        default=[Path("CLAUDE.md"), Path("AGENTS.md")],
        help="other files to check for citations and links",
    )
    parser.add_argument("--prefixes", nargs="+", default=list(DEFAULT_PREFIXES))
    parser.add_argument(
        "--base",
        help="the branch you are merging INTO: reports every ID this tree "
             "defines that the base links to without defining",
    )
    parser.add_argument("--no-goal-rules", action="store_true",
                        help="skip the goal rules (entries not yet linked to goals)")
    args = parser.parse_args(argv)

    cwd = Path.cwd()
    folders = [args.docs] if args.docs else [
        r.docs.relative_to(cwd) if r.docs.is_relative_to(cwd) else r.docs for r in records.load()]
    status = 0
    for docs in folders:
        if not docs.is_dir():
            print(f"no docs folder at {docs}", file=sys.stderr)
            status = 1
            continue
        problems = check(docs, args.extra, tuple(args.prefixes), args.base,
                         goal_rules=not args.no_goal_rules)
        for problem in problems:
            print(problem)
        pages = len(list(docs.glob("*.md")))
        print(f"{'OK' if not problems else f'{len(problems)} problem(s)'}: "
              f"checked {pages} docs page(s) in {docs}")
        status |= 1 if problems else 0
    return status


if __name__ == "__main__":
    sys.exit(main())
