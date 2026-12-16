#!/usr/bin/env python3
"""Say what to do next to move the project toward its goals.

Reads the project record (roadmap.md and the entries tasks depend on) with the same
parser and critical-path code as build_dashboard.py, so the answer always matches the
dashboard. In order:

1. Tasks already In progress.
2. The next task on the critical path. If it can start, it is named; if it is blocked,
   the unsettled decisions and open items in its way are named instead, deepest first.
3. Other tasks that can start now, least slack first.
4. Every other decision that is holding up a task, least slack first.

A dependency blocks a task while it is unsettled: a task not Done, an open item not
Resolved, Dropped or Backlogged, a Proposed decision, an unanswered question or a running experiment.
Requirements, concepts and findings never block.

Usage::

    python docs/next_task.py                  # every record that has open tasks
    python docs/next_task.py --docs docs/seo  # one record
    python docs/next_task.py --short          # one line per record

With several records (docs/records.json), a task may wait on another record's
open item or decision: that entry counts as a blocker here exactly as it is
drawn on the dashboard, as an external card.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_dashboard as bd  # noqa: E402  (same folder; shares parsing and the critical path)
import records  # noqa: E402

BLOCKING = {"TASK", "OPEN", "DEC", "Q", "EXP"}


def load(docs: Path) -> dict[str, dict]:
    record, peers = records.find(docs)
    nodes = bd.parse(record.docs, record, peers)
    bd.add_external(nodes, record, peers)   # another record's entries this one waits on
    bd.layout(nodes)
    bd.critical_path(nodes)
    return {n["id"]: n for n in nodes}


def unsettled(n: dict) -> bool:
    return n["prefix"] in BLOCKING and n["state"] == "pending"


def blockers(by_id: dict[str, dict], i: str) -> list[str]:
    """Unsettled entries in the way of `i`, deepest first, each listed once."""
    out: list[str] = []
    seen: set[str] = set()

    def walk(x: str) -> None:
        for d in by_id[x]["deps"]:
            if d in seen:
                continue
            seen.add(d)
            if unsettled(by_id[d]):
                walk(d)  # what blocks the blocker comes first
                out.append(d)

    walk(i)
    return out


def ready(by_id: dict[str, dict], i: str) -> bool:
    return not any(unsettled(by_id[d]) for d in by_id[i]["deps"])


def days(x: float | None) -> str:
    return "no estimate" if x is None else f"{x:g} d"


def waiting_on(n: dict) -> str:
    m = re.search(r"Waiting on:\s*([^·\n(]+)", n["text"])
    return m.group(1).strip() if m else ""


def verb(n: dict) -> str:
    return {"OPEN": "Settle", "DEC": "Confirm", "Q": "Answer", "EXP": "Finish", "TASK": "Finish"}[n["prefix"]]


def describe(n: dict) -> str:
    who = waiting_on(n) if n["prefix"] != "TASK" else n.get("owner", "")
    tail = f" ({n['label']}{', ' + who if who and who not in n['label'] else ''})"
    return f"{verb(n)} {n['id']}: {n['title']}{tail}"


def task_line(n: dict) -> str:
    c = n["cpm"]
    slack = "critical" if c["crit"] else f"slack {c['slack']:g} d"
    owner = f", {n['owner']}" if n.get("owner") else ""
    return f"{n['id']}: {n['title']} ({days(n['est'])}{owner}, {slack})"


def plan(by_id: dict[str, dict]) -> dict:
    tasks = [n for n in by_id.values()
             if n["prefix"] == "TASK" and n["state"] == "pending" and not n.get("ext")]
    order = lambda n: (n["cpm"]["es"], n["cpm"]["slack"], n["num"])  # noqa: E731
    doing = sorted((n for n in tasks if n["label"].lower().startswith("in progress")), key=order)
    todo = [n for n in tasks if n not in doing]
    crit = sorted((n for n in todo if n["cpm"]["crit"]), key=order)
    head = crit[0] if crit else None
    head_blockers = blockers(by_id, head["id"]) if head else []
    others = sorted((n for n in todo if n is not head and ready(by_id, n["id"])),
                    key=lambda n: (n["cpm"]["slack"], n["cpm"]["es"], n["num"]))
    shown = set(head_blockers)
    decisions = sorted(
        {b for n in todo for b in blockers(by_id, n["id"])
         if by_id[b]["prefix"] != "TASK" and b not in shown},
        key=lambda b: (by_id[b]["cpm"]["slack"], by_id[b]["num"]))
    return {"doing": doing, "head": head, "head_blockers": head_blockers,
            "ready": others, "decisions": decisions, "open": len(tasks)}


def short(by_id: dict[str, dict], p: dict) -> str:
    if p["doing"]:
        n = p["doing"][0]
        return f"Now: {n['id']} {n['title']}"
    h = p["head"]
    if h is None:
        return "No open tasks on the roadmap." if not p["open"] else "No critical task found."
    if p["head_blockers"]:
        first = by_id[p["head_blockers"][0]]
        rest = p["head_blockers"][1:]
        more = f", then {', '.join(rest)}" if rest else ""
        return f"Next: {verb(first).lower()} {first['id']}: {first['title']}{more}; then start {h['id']}: {h['title']}"
    return f"Next: {h['id']} {h['title']} ({days(h['est'])}, critical)"


def full(by_id: dict[str, dict], p: dict) -> str:
    cp = {"end": max((n["cpm"]["ef"] for n in by_id.values()), default=0)}
    out = []
    if p["doing"]:
        out.append("In progress:")
        out += [f"  {task_line(n)}" for n in p["doing"]]
        out.append("")
    h = p["head"]
    if h is None:
        out.append("No open tasks on the roadmap." if not p["open"] else "No critical task found.")
        return "\n".join(out)
    if p["head_blockers"]:
        out.append(f"Next on the critical path ({cp['end']:g} working days to go):")
        out += [f"  {describe(by_id[b])}" for b in p["head_blockers"]]
        out.append(f"  then start {task_line(h)}")
    else:
        out.append(f"Next on the critical path ({cp['end']:g} working days to go):")
        out.append(f"  Start {task_line(h)}")
    if p["ready"]:
        out += ["", "Also ready to start:"] + [f"  {task_line(n)}" for n in p["ready"]]
    if p["decisions"]:
        out += ["", "Other decisions holding up tasks, most urgent first:"]
        for b in p["decisions"]:
            n = by_id[b]
            held = sorted(t["id"] for t in by_id.values()
                          if t["prefix"] == "TASK" and t["state"] == "pending" and b in blockers(by_id, t["id"]))
            out.append(f"  {describe(n)}; holds {', '.join(held)} (slack {n['cpm']['slack']:g} d)")
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--docs", type=Path, default=None,
                    help="docs folder (default: every record in docs/records.json that has tasks)")
    ap.add_argument("--short", action="store_true", help="one line per record")
    args = ap.parse_args(argv)
    chosen = [records.find(args.docs)[0]] if args.docs else records.load()
    shown = 0
    for rec in chosen:
        by_id = load(rec.docs)
        if not args.docs and not any(n["prefix"] == "TASK" and not n.get("ext") for n in by_id.values()):
            continue   # a record with no roadmap has nothing to schedule
        p = plan(by_id)
        if args.short:
            print(f"{rec.label}: {short(by_id, p)}")
        else:
            print(("\n" if shown else "") + f"== {rec.label} ({rec.docs.relative_to(records.ROOT)}) ==")
            print(full(by_id, p))
        shown += 1
    if not shown:
        print("No record has tasks: add TASK- entries to a record's roadmap.md.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
