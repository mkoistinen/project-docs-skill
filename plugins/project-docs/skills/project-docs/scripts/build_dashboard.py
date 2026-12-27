#!/usr/bin/env python3
"""Build a dependency-graph dashboard (dashboard.html) from the ID-based project record.

Every entry in docs/*.md (GOAL-, REQ-, Q-, CON-, DEC-, EXP-, FND-, OPEN-) becomes a card.
An entry's ``- **Depends on:**`` bullet gives its incoming arrows. Cards are laid out
left to right by dependency depth: foundations on the left, goals on the right.

Uses only the Python standard library. The output is one self-contained HTML file
with no external requests, so it works offline in any browser.

Usage (from the project folder)::

    python docs/build_dashboard.py              # every record in docs/records.json, else docs/
    python docs/build_dashboard.py --docs docs/payments --out some/where.html
    python docs/build_dashboard.py --tz Europe/London --title "My Project Map"

Several records: each record in docs/records.json gets its own dashboard. A
Depends on line may name another record's entry (PAY-DEC-001 citing DEC-114,
or the reverse); that entry is drawn as an external card, tinted, with
no inputs of its own, so the dependency is visible without importing the other
record's whole graph.
"""

from __future__ import annotations

import argparse
import html
import json
import re
import sys
from datetime import datetime
from pathlib import Path

import records

FILES = ["goals.md", "concepts.md", "decisions.md", "experiments.md", "findings.md", "open-items.md", "roadmap.md"]
PREFIX_ORDER = ["OPEN", "FND", "EXP", "CON", "DEC", "TASK", "Q", "REQ", "GOAL"]
TYPE_LABEL = {
    "GOAL": "Goal", "REQ": "Requirement", "Q": "Question", "CON": "Concept",
    "DEC": "Decision", "EXP": "Experiment", "FND": "Finding", "OPEN": "Open item", "TASK": "Task",
}
# The ID patterns come from records.py, which also adds each record's namespace
# and any prefix alias the registry names.
# Any record's ID, for links in a card's text; select() ignores one not on this page.
ID_RE = re.compile("|".join(r.id_pattern() for r in records.load()))
COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)\s]+)\)")


# ---------------------------------------------------------------- Markdown (small subset)

def inline(text: str) -> str:
    out = []
    for part in re.split(r"(`[^`\n]+`)", text):
        if len(part) > 1 and part.startswith("`") and part.endswith("`"):
            out.append("<code>" + html.escape(part[1:-1], quote=False) + "</code>")
            continue
        pieces, pos = [], 0
        for m in LINK_RE.finditer(part):
            pieces.append(_fmt(html.escape(part[pos:m.start()], quote=False)))
            label, url = _fmt(html.escape(m.group(1), quote=False)), m.group(2)
            frag = url.partition("#")[2]
            if re.match(r"https?://", url):
                pieces.append(f'<a href="{html.escape(url)}" target="_blank" rel="noopener">{label}</a>')
            elif ID_RE.fullmatch(frag):
                pieces.append(f'<a href="#" class="idlink" data-goto="{frag}">{label}</a>')
            else:
                pieces.append(label)
            pos = m.end()
        pieces.append(_fmt(html.escape(part[pos:], quote=False)))
        out.append("".join(pieces))
    return "".join(out)


def _fmt(s: str) -> str:
    s = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"(?<![*\w])\*([^*\n]+?)\*(?![*\w])", r"<em>\1</em>", s)
    return s


def render(md: str) -> str:
    lines = md.split("\n")
    out: list[str] = []
    para: list[str] = []
    i = 0

    def flush():
        if para:
            out.append("<p>" + inline(" ".join(para)) + "</p>")
            para.clear()

    while i < len(lines):
        line = lines[i]
        if not line.strip():
            flush(); i += 1; continue
        if line.lstrip().startswith("|"):
            flush()
            rows = []
            while i < len(lines) and lines[i].lstrip().startswith("|"):
                rows.append([c.strip() for c in lines[i].strip().strip("|").split("|")])
                i += 1
            body = [r for r in rows if not all(re.fullmatch(r":?-{2,}:?", c) for c in r)]
            t = ["<table>"]
            for n, r in enumerate(body):
                tag = "th" if n == 0 else "td"
                t.append("<tr>" + "".join(f"<{tag}>{inline(c)}</{tag}>" for c in r) + "</tr>")
            t.append("</table>")
            out.append("".join(t))
            continue
        if line.startswith(">"):
            flush()
            q = []
            while i < len(lines) and lines[i].startswith(">"):
                q.append(lines[i].lstrip(">").strip()); i += 1
            out.append("<blockquote>" + inline(" ".join(q)) + "</blockquote>")
            continue
        m = re.match(r"^(\s*)([-*]|\d+\.)\s+(.*)$", line)
        if m:
            flush()
            stack: list[list] = []  # [indent, tag]
            while i < len(lines):
                m = re.match(r"^(\s*)([-*]|\d+\.)\s+(.*)$", lines[i])
                if not m:
                    # continuation line of the previous item
                    if lines[i].strip() and lines[i].startswith("  ") and stack:
                        out.append(" " + inline(lines[i].strip())); i += 1; continue
                    break
                ind, tag, text = len(m.group(1)), ("ol" if m.group(2)[0].isdigit() else "ul"), m.group(3)
                while stack and ind < stack[-1][0]:
                    out.append(f"</li></{stack.pop()[1]}>")
                if not stack or ind > stack[-1][0]:
                    out.append(f"<{tag}><li>")
                    stack.append([ind, tag])
                else:
                    out.append("</li><li>")
                out.append(inline(text))
                i += 1
            while stack:
                out.append(f"</li></{stack.pop()[1]}>")
            continue
        if line.startswith("#"):
            flush()
            out.append("<h4>" + inline(line.lstrip("#").strip()) + "</h4>")
            i += 1
            continue
        para.append(line.strip())
        i += 1
    flush()
    return "".join(out)


def plain(md: str) -> str:
    return re.sub(r"[*`]", "", LINK_RE.sub(r"\1", md)).strip()


# ---------------------------------------------------------------- Parsing

def field(body: str, name: str) -> str:
    m = re.search(r"\*\*" + name + r":\*\*\s*([^·\n]+)", body)
    return plain(m.group(1)) if m else ""


def estimate(body: str) -> float | None:
    """Working days from an "Estimate:" field ("2 days", "0.5 d", "1 week", "4 hours"); None if absent or unknown.
    """
    m = re.match(r"\s*(\d+(?:\.\d+)?)\s*(d|days?|w|weeks?|h|hours?)?\b", field(body, "Estimate"), re.I)
    if not m:
        return None
    unit = (m.group(2) or "d").lower()[0]
    return float(m.group(1)) * {"d": 1, "w": 5, "h": 1 / 8}[unit]


def classify(prefix: str, body: str) -> tuple[str, str]:
    """Return (state, label). state is one of done, pending, muted, neutral."""
    if prefix == "GOAL":
        # A goal that is reached says so, `- **Status:** Achieved 2026-11-21`,
        # and shows as done; otherwise it stays a neutral goal.
        if field(body, "Status").startswith("Achieved"):
            return "done", "Achieved"
        return "neutral", "Goal"
    if prefix == "REQ":
        return "neutral", "Requirement"
    if prefix == "CON":
        return "done", "Defined"
    if prefix == "Q":
        return "pending", "Unanswered"
    if prefix == "FND":
        # Records write confidence three ways: `- **Confidence:** Verified`, `Confidence:
        # **Verified**` in the date line, and an older `*2026-10-31* · Verified`.
        # Reading only the first left most findings "Unrated" though they say.
        conf = field(body, "Confidence")
        if not conf:
            m = (re.search(r"(?<![*\w])Confidence:\s*([^\n]+)", body)
                 or re.search(r"^\*\d{4}-\d\d-\d\d\*\s*·\s*([^\n]+)", body, re.M))
            conf = plain(m.group(1)) if m else ""
        if conf.startswith("Withdrawn"):
            return "muted", "Withdrawn"
        first = conf.split(". ")[0]
        hits = [(first.find(k), k) for k in ("Verified", "Observed once", "Inferred") if k in first]
        key = min(hits)[1] if hits else "Unrated"
        if key == "Verified" and "Inferred" in conf and not conf.startswith("Verified"):
            return "pending", "Partly verified"
        return ("done" if key == "Verified" else "pending"), key
    status = field(body, "Status")
    if prefix == "OPEN" and not status:
        # Open items also say it as `**Status: Resolved …**`, as a plain
        # `Status: **Open**`, or with no label at all in the raised line,
        # `*Raised 2026-11-01.* **Resolved 2026-11-01** by …`.
        m = (re.search(r"\*\*Status:\s*([^*\n]+)\*\*", body)
             or re.search(r"(?<![*\w])Status:\s*([^\n]+)", body)
             or re.search(r"\*\*((?:Resolved|Open|Superseded|Parked|Dropped|Withdrawn)\b[^*\n]*)\*\*",
                          body[:800]))
        status = plain(m.group(1)) if m else ""
    m = re.match(r"(\w+(?: \([^)]*\))?)", status)
    label = m.group(1) if m else (status or "No status")
    word = label.split()[0] if label else ""
    if prefix == "OPEN":
        state = {"Resolved": "done", "Dropped": "muted", "Superseded": "muted",
                 "Parked": "muted", "Withdrawn": "muted", "Backlogged": "muted"}.get(word, "pending")
    elif prefix == "DEC":
        if not status:  # the D- log predates Status fields
            return "done", "Recorded"
        state = {"Active": "done", "Proposed": "pending"}.get(word, "muted")
    elif prefix == "TASK":
        # The status's leading phrase: "In progress", "Done 2026-12-11", "To do".
        # What follows it (a colon, a bracket, a comma) is the hover text.
        label = re.split(r"\s*[:;(,·—]", status.strip(), maxsplit=1)[0] or "No status"
        state = {"Done": "done", "Dropped": "muted", "Backlogged": "muted"}.get(word, "pending")
    else:  # EXP
        if not status:  # an entry is written once its run is over; one still going says "Running"
            return "done", "Recorded"
        state = {"Complete": "done", "Failed": "muted", "Stopped": "muted"}.get(word, "pending")
    return state, label


def parse(docs: Path, record: records.Record | None = None,
          peers: list[records.Record] = ()) -> list[dict]:
    record = record or records.find(docs)[0]
    ENTRY_RE = re.compile(r'<a id="(' + record.id_pattern() + r')"></a>\s*\n#{1,6}[^\n]*\n')
    DEP_RE = re.compile("|".join(r.id_pattern() for r in (record, *peers)))
    nodes = []
    for name in FILES:
        path = docs / name
        if not path.exists():
            continue
        text = COMMENT_RE.sub("", path.read_text(encoding="utf-8"))
        matches = list(ENTRY_RE.finditer(text))
        for k, m in enumerate(matches):
            end = matches[k + 1].start() if k + 1 < len(matches) else len(text)
            chunk = text[m.end():end]
            sec = re.search(r"^#{1,2} ", chunk, re.MULTILINE)  # a new ## section ends the entry
            if sec:
                chunk = chunk[:sec.start()]
            chunk = chunk.strip("\n")
            title_m = re.match(r"\*\*(.+?)\*\*\s*\n?", chunk)
            title = plain(title_m.group(1)) if title_m else m.group(1)
            body = chunk[title_m.end():] if title_m else chunk
            deps = []
            dm = re.search(r"^- \*\*Depends on:\*\*(.*)$", body, re.MULTILINE)
            if dm:
                deps = DEP_RE.findall(dm.group(1))
                body = body[:dm.start()] + body[dm.end() + 1:]
            eid = m.group(1)
            prefix = record.base_prefix(eid)
            prefix = records.entry_type(prefix)
            state, label = classify(prefix, body)
            due, due_note = "", ""
            um = re.search(r"^- \*\*Due:\*\*\s*(\d{4}-\d{2}-\d{2})\s*(?:·\s*)?(.*)$", body, re.MULTILINE)
            if um:
                due, due_note = um.group(1), plain(um.group(2))
            nodes.append({
                "id": eid, "prefix": prefix, "type": TYPE_LABEL[prefix], "num": int(eid.rsplit("-", 1)[1]),
                "title": title, "file": name, "state": state, "label": label,
                "statusFull": plain(field(body, "Status")).strip(),
                "deps": list(dict.fromkeys(deps)), "html": render(body.strip()),
                "text": plain(body)[:4000], "due": due, "dueNote": due_note,
                "est": estimate(body), "owner": field(body, "Owner").strip(),
            })
    return nodes


def add_external(nodes: list[dict], record: records.Record, peers: list[records.Record]) -> None:
    """Append every peer-record entry that one of `nodes` depends on, as an external card.

    An external card keeps its own state and text but drops its inputs: its
    graph lives on its own record's dashboard, and pulling it in here would
    import that record wholesale.
    """
    wanted = {d for n in nodes for d in n["deps"]} - {n["id"] for n in nodes}
    # Every record's entries, each parsed with ITS peers, so a goal's inputs
    # in another record (a payments goal resting on main-record items) count.
    every = [record, *peers]
    parsed = {r.docs: parse(r.docs, r, [o for o in every if o.docs != r.docs]) for r in every}
    by_id = {n["id"]: n for ns in parsed.values() for n in ns}
    memo: dict[str, bool] = {}
    for peer in peers:
        if not wanted:
            return
        theirs = [dict(n) for n in parsed[peer.docs]]

        def unsettled(i: str) -> bool:
            # A goal or question is only as settled as its inputs, all the way
            # down, within its own record. Dropping its inputs below must not
            # make an unfinished goal look finished on this record's map.
            if i not in memo:
                memo[i] = False                     # cycle guard
                n = by_id.get(i)
                memo[i] = bool(n) and (n["state"] == "pending" or (
                    n["prefix"] in ("GOAL", "Q") and any(unsettled(d) for d in n["deps"])))
            return memo[i]

        for n in theirs:
            if n["id"] in wanted:
                wanted.discard(n["id"])
                rel = Path(peer.docs).relative_to(records.ROOT) / n["file"]
                if n["prefix"] in ("GOAL", "Q") and n["deps"]:
                    open_ = sum(unsettled(d) for d in n["deps"])
                    if open_:
                        n["state"] = "pending"
                    n["label"] = f"{len(n['deps']) - open_}/{len(n['deps'])} inputs settled there"
                n.update(deps=[], ext=True, file=rel.as_posix(),
                         type=f"{peer.label} · {n['type']}")
                nodes.append(n)


# ---------------------------------------------------------------- Layout

def layout(nodes: list[dict]) -> list[str]:
    """Assign col (dependency depth) and row (order within column). Returns warnings."""
    warnings = []
    by_id = {n["id"]: n for n in nodes}
    for n in nodes:
        missing = [d for d in n["deps"] if d not in by_id]
        for d in missing:
            warnings.append(f"{n['id']} depends on {d}, which is not defined")
        n["deps"] = [d for d in n["deps"] if d in by_id and d != n["id"]]
    children = {n["id"]: [] for n in nodes}
    for n in nodes:
        for d in n["deps"]:
            children[d].append(n["id"])

    col: dict[str, int] = {}
    visiting: set[str] = set()

    def depth(i: str) -> int:
        if i in col:
            return col[i]
        if i in visiting:
            raise SystemExit(f"dependency cycle involving {i}")
        visiting.add(i)
        col[i] = 1 + max((depth(d) for d in by_id[i]["deps"]), default=-1)
        visiting.discard(i)
        return col[i]

    for n in nodes:
        depth(n["id"])
    # Pull sources rightward, next to their first consumer, so arrows stay short.
    for n in nodes:
        if not n["deps"] and children[n["id"]]:
            col[n["id"]] = max(0, min(col[c] for c in children[n["id"]]) - 1)

    def key(n):
        return (n.get("ext", False), PREFIX_ORDER.index(n["prefix"]), n["num"])

    ncols = max(col.values(), default=0) + 1
    cols = [sorted([n for n in nodes if col[n["id"]] == c], key=key) for c in range(ncols)]
    for n in nodes:
        n["col"] = col[n["id"]]

    def bary(n, pos, neighbors):
        ps = [pos[x] for x in neighbors if x in pos]
        return sum(ps) / len(ps) if ps else None

    for _ in range(12):
        for direction in (1, -1):
            pos = {n["id"]: r for c in cols for r, n in enumerate(c)}
            order = range(1, ncols) if direction == 1 else range(ncols - 2, -1, -1)
            for c in order:
                scored = []
                for r, n in enumerate(cols[c]):
                    nb = n["deps"] if direction == 1 else children[n["id"]]
                    b = bary(n, pos, nb)
                    loner = not n["deps"] and not children[n["id"]]
                    scored.append((1 if loner else 0, b if b is not None else r, r, n))
                scored.sort(key=lambda s: (s[0], s[1], s[2]))
                cols[c] = [s[3] for s in scored]
                for r, n in enumerate(cols[c]):
                    pos[n["id"]] = r
    for c in cols:
        for r, n in enumerate(c):
            n["row"] = r
    return warnings


# ---------------------------------------------------------------- Critical path

def critical_path(nodes: list[dict]) -> dict:
    """Critical-path method over the whole graph, after layout() has cleaned the deps.

    Weight: an unsettled entry's estimate in working days (0 if none). Earliest start is the
    latest finish among an entry's inputs; latest finish is the earliest latest-start among its
    users, or the project end for an entry nothing uses. An unsettled entry with no slack is
    critical, so a pending decision on the critical path is shown as critical too. An arrow is
    critical when both ends are and the input finishes exactly when the user can start.

    A record with no tasks has no schedule: the end is 0 days and nothing is critical, so its
    dashboard is drawn as before. An external card (another record's entry) carries its own
    state and estimate but none of its inputs, as everywhere else on the page.
    """
    by_id = {n["id"]: n for n in nodes}
    kids: dict[str, list[str]] = {n["id"]: [] for n in nodes}
    for n in nodes:
        for d in n["deps"]:
            kids[d].append(n["id"])
    w = {n["id"]: (n["est"] or 0.0) if n["state"] not in ("done", "muted") else 0.0 for n in nodes}
    es: dict[str, float] = {}

    def ef(i: str) -> float:
        if i not in es:
            es[i] = max((ef(d) for d in by_id[i]["deps"]), default=0.0)
        return es[i] + w[i]

    end = max((ef(n["id"]) for n in nodes), default=0.0)
    lf: dict[str, float] = {}

    def late_finish(i: str) -> float:
        if i not in lf:
            lf[i] = min((late_finish(k) - w[k] for k in kids[i]), default=end)
        return lf[i]

    eps = 1e-9
    crit_edges = []
    for n in nodes:
        i = n["id"]
        slack = late_finish(i) - w[i] - es[i]
        crit = end > eps and slack < eps and n["state"] not in ("done", "muted")
        n["cpm"] = {"es": es[i], "ef": es[i] + w[i], "slack": round(slack, 3), "crit": crit}
    for n in nodes:
        for d in n["deps"]:
            if n["cpm"]["crit"] and by_id[d]["cpm"]["crit"] and abs(by_id[d]["cpm"]["ef"] - n["cpm"]["es"]) < eps:
                crit_edges.append(f"{d}>{n['id']}")
    tasks = [n for n in nodes if n["prefix"] == "TASK" and not n.get("ext")]
    return {
        "end": end,
        "effort": sum(w[n["id"]] for n in tasks),
        "edges": crit_edges,
        "tasks": len(tasks),
        "open": sum(1 for n in tasks if n["state"] == "pending"),
        "critTasks": sum(1 for n in tasks if n["cpm"]["crit"]),
        "unestimated": [n["id"] for n in tasks if n["state"] == "pending" and n["est"] is None],
    }


# ---------------------------------------------------------------- Status block from README

def readme_status(docs: Path) -> str:
    p = docs / "README.md"
    if not p.exists():
        return ""
    text = p.read_text(encoding="utf-8")
    m = re.search(r"^## Status\s*\n(.*?)(?=^## )", text, re.MULTILINE | re.DOTALL)
    return render(m.group(1).strip()) if m else ""


# ---------------------------------------------------------------- Output

def _now(tz: str | None):
    """Build time, in the given IANA zone if any (a sandboxed shell may run in UTC)."""
    if tz:
        try:
            from zoneinfo import ZoneInfo
            return datetime.now(ZoneInfo(tz))
        except Exception:
            print(f"warning: unknown time zone {tz!r}; using local time", file=sys.stderr)
    return datetime.now().astimezone()


def default_title(docs: Path) -> str:
    """'<Name> Map' from the README's first heading ('# <Name>: project record')."""
    p = docs / "README.md"
    if p.exists():
        m = re.search(r"^# (.+)$", p.read_text(encoding="utf-8"), re.MULTILINE)
        if m:
            name = re.sub(r"\s*[:\u2014-]\s*project record\s*$", "", m.group(1).strip(), flags=re.I)
            return f"{name} Map"
    return "Project Map"


def build(docs: Path, out: Path, title: str | None = None, tz: str | None = None) -> int:
    record, peers = records.find(docs)
    nodes = parse(docs, record, peers)
    add_external(nodes, record, peers)
    warnings = layout(nodes)
    cp = critical_path(nodes)
    data = {
        "nodes": nodes,
        "critical": cp,
        "status": readme_status(docs),
        "built": _now(tz).strftime("%Y-%m-%d %H:%M %Z"),
    }
    # Every "<" as \u003c, the same character to JSON and to JS. Escaping
    # only "</" was not enough: an entry quoting an SSI directive ("<!--#")
    # put "<!--" inside the <script>, where the HTML parser treats it as an
    # escape and no longer ends the script at its "</script>"; the design
    # dashboard rendered with no cards (2026-12-15).
    payload = json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")
    page = TEMPLATE.replace("__TITLE__", html.escape(title or default_title(docs)))
    out.write_text(page.replace("/*__DATA__*/null", payload), encoding="utf-8")
    for w in warnings:
        print("warning:", w, file=sys.stderr)
    edges = sum(len(n["deps"]) for n in nodes)
    ext = sum(1 for n in nodes if n.get("ext"))
    shown = out.relative_to(Path.cwd()) if out.is_relative_to(Path.cwd()) else out
    sched = (f"; critical path {cp['end']:g} days, {cp['critTasks']} of {cp['open']} open tasks critical"
             if cp["tasks"] else "")
    print(f"wrote {shown} ({len(nodes) - ext} cards, {ext} external, {edges} arrows{sched})")
    return 1 if warnings else 0


TEMPLATE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<style>
:root{
  --bg:#f6f7f9; --panel:#ffffff; --card:#ffffff; --line:#d5d9e0; --text:#1d2330; --muted:#667085;
  --edge:#9aa3b2; --edge-hl:#2f6feb; --done:#1f9d55; --pending:#c98a0c; --muted-c:#98a2b3; --neutral:#2f6feb;
  --bad:#d64545; --orange:#e8590c; --amber:#e3a008; --chip:#eef1f5; --shadow:0 1px 2px rgba(16,24,40,.06);
  --crit:#c2255c;
}
@media (prefers-color-scheme: dark){ :root:not([data-theme="light"]){
  --bg:#0d1117; --panel:#161b22; --card:#161b22; --line:#30363d; --text:#e6edf3; --muted:#8b949e;
  --edge:#5b636e; --edge-hl:#58a6ff; --done:#3fb950; --pending:#d29922; --muted-c:#6e7681; --neutral:#58a6ff;
  --bad:#f85149; --orange:#f0883e; --amber:#e3b341; --chip:#21262d; --shadow:none; --crit:#f778ba;
}}
:root[data-theme="dark"]{
  --bg:#0d1117; --panel:#161b22; --card:#161b22; --line:#30363d; --text:#e6edf3; --muted:#8b949e;
  --edge:#5b636e; --edge-hl:#58a6ff; --done:#3fb950; --pending:#d29922; --muted-c:#6e7681; --neutral:#58a6ff;
  --bad:#f85149; --orange:#f0883e; --amber:#e3b341; --chip:#21262d; --shadow:none; --crit:#f778ba;
}
*{box-sizing:border-box}
html,body{margin:0;height:100%;background:var(--bg);color:var(--text);
  font:13px/1.4 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif}
header{position:sticky;top:0;z-index:5;background:var(--bg);border-bottom:1px solid var(--line);
  padding:10px 16px;display:flex;flex-wrap:wrap;gap:10px 18px;align-items:center}
header h1{font-size:15px;margin:0;font-weight:600}
.stats{display:flex;flex-wrap:wrap;gap:6px 14px;color:var(--muted)}
.stats b{color:var(--text);font-weight:600}
.tools{margin-left:auto;display:flex;gap:8px;align-items:center}
input[type=search]{background:var(--panel);color:var(--text);border:1px solid var(--line);border-radius:6px;
  padding:5px 8px;width:220px;font:inherit}
#only{background:var(--panel);color:var(--text);border:1px solid var(--line);border-radius:6px;
  padding:4px 6px;font:inherit;cursor:pointer}
button{background:var(--panel);color:var(--text);border:1px solid var(--line);border-radius:6px;padding:5px 9px;
  font:inherit;cursor:pointer}
/* The goal picker: goals first, sub-goals indented under them. */
#goalpick{background:var(--panel);color:var(--text);border:1px solid var(--line);border-radius:6px;
  padding:5px 8px;font:inherit;max-width:280px;cursor:pointer}
.legend{display:flex;gap:12px;color:var(--muted);font-size:12px;align-items:center;flex-wrap:wrap}
.dot{display:inline-block;width:8px;height:8px;border-radius:50%;margin-right:4px;vertical-align:0}
#wrap{overflow:auto;height:calc(100% - var(--hdr,54px))}
#canvas{position:relative}
svg{position:absolute;left:0;top:0;overflow:visible}
.colhead{position:absolute;font-size:11px;letter-spacing:.08em;text-transform:uppercase;color:var(--muted)}
.card{position:absolute;background:var(--card);border:1px solid var(--line);border-left:4px solid var(--muted-c);
  border-radius:6px;padding:8px 10px;cursor:pointer;box-shadow:var(--shadow);transition:opacity .12s}
.card.done{border-left-color:var(--done)} .card.pending{border-left-color:var(--pending)}
.card.neutral{border-left-color:var(--neutral)} .card.muted{border-left-color:var(--muted-c);opacity:.75}
.card.ext{background:var(--bg);border-style:solid dotted dotted solid} .card.ext .type{font-style:italic}
.card .top{display:flex;justify-content:space-between;align-items:baseline;gap:6px}
.card .id{font:600 12px ui-monospace,SFMono-Regular,Menlo,monospace}
/* Copy-ID button beside each ID, on the card and in the panel, for citing an entry quickly. */
.cbtn{display:inline-flex;align-items:center;justify-content:center;width:16px;height:16px;padding:0;margin-left:4px;
  border:0;border-radius:3px;background:none;color:var(--muted);cursor:pointer;vertical-align:-2px}
.cbtn:hover{color:var(--text);background:var(--chip)} .cbtn.ok{color:var(--done)}
/* static: the page's `svg{position:absolute}` rule is for the graph and would
   throw the icon to the card's corner. */
.cbtn svg{position:static;width:12px;height:12px;overflow:hidden}
.head h2 .cbtn{width:20px;height:20px;vertical-align:-3px} .head h2 .cbtn svg{width:14px;height:14px}
.card .type{font-size:11px;color:var(--muted)}
.card .title{margin:3px 0 6px;font-weight:600;line-height:1.3;display:-webkit-box;-webkit-line-clamp:2;
  -webkit-box-orient:vertical;overflow:hidden}
.pills{display:flex;gap:6px;flex-wrap:wrap;min-width:0;max-width:100%}
.pill{font-size:11px;padding:1px 7px;border-radius:10px;background:var(--chip);white-space:nowrap;
  max-width:100%;overflow:hidden;text-overflow:ellipsis;box-sizing:border-box}
.pill.done{color:var(--done)} .pill.pending{color:var(--pending)} .pill.muted{color:var(--muted-c)}
.pill.neutral{color:var(--neutral)} .pill.bad{color:var(--bad)}
.pill::before{content:"";display:inline-block;width:6px;height:6px;border-radius:50%;background:currentColor;
  margin-right:5px;vertical-align:1px}
path.edge{fill:none;stroke:var(--edge);stroke-width:1.3}
path.edge.pend{stroke:var(--pending);stroke-opacity:.6}
#canvas.focus .card:not(.hl){opacity:.22}
#canvas.focus path.edge:not(.hl){opacity:.12}
path.edge.hl{stroke:var(--edge-hl);stroke-width:2}
.card.sel{outline:2px solid var(--edge-hl);outline-offset:1px}
.card.nomatch{opacity:.2}
#panel{position:fixed;top:var(--hdr,54px);right:0;width:min(460px,100%);height:calc(100% - var(--hdr,54px));background:var(--panel);
  border-left:1px solid var(--line);z-index:10;overflow:auto;padding:16px 18px 40px;transform:translateX(100%);
  transition:transform .15s}
#panel.open{transform:none;box-shadow:-6px 0 18px -4px rgba(16,24,40,.22)}
:root[data-theme="dark"] #panel.open{box-shadow:-8px 0 24px -2px rgba(0,0,0,.85)}
@media (prefers-color-scheme: dark){ :root:not([data-theme="light"]) #panel.open{box-shadow:-8px 0 24px -2px rgba(0,0,0,.85)} }
/* While the panel is open, extend the scrollable area by the panel's width so every card can be
   scrolled out from under it, and keep scrollIntoView targets clear of it. */
body.panel-open #canvas{margin-right:min(460px,100vw)}
body.panel-open #wrap{scroll-padding-right:min(460px,100vw)}
#panel h2{font-size:16px;margin:4px 0 8px}
#panel .meta{color:var(--muted);font-size:12px}
#panel table{border-collapse:collapse;margin:8px 0;font-size:12px}
#panel td,#panel th{border:1px solid var(--line);padding:3px 6px;text-align:left;vertical-align:top}
#panel blockquote{margin:8px 0;padding:4px 10px;border-left:3px solid var(--line);color:var(--muted)}
#panel code{font:12px ui-monospace,Menlo,monospace;background:var(--chip);padding:0 3px;border-radius:3px}
#panel ul,#panel ol{padding-left:20px}
#panel a{color:var(--edge-hl)}
.chips{display:flex;gap:6px;flex-wrap:wrap;margin:4px 0 10px}
.chip{font:12px ui-monospace,Menlo,monospace;padding:2px 7px;border-radius:5px;background:var(--chip);cursor:pointer;
  border-left:3px solid var(--muted-c)}
.chip.done{border-left-color:var(--done)} .chip.pending{border-left-color:var(--pending)}
.chip.neutral{border-left-color:var(--neutral)}
.close{float:right}
.sec{font-size:11px;letter-spacing:.06em;text-transform:uppercase;color:var(--muted);margin-top:12px}
.seg{display:inline-flex;border:1px solid var(--line);border-radius:6px;overflow:hidden}
.seg button{border:0;border-radius:0;padding:5px 9px;color:var(--muted)}
.seg button+button{border-left:1px solid var(--line)}
.seg button.on{background:var(--chip);color:var(--text);font-weight:600}
#panel .head{display:flex;justify-content:space-between;align-items:flex-start;gap:10px}
#panel .x{border:0;background:none;font-size:18px;line-height:1;padding:2px 4px;color:var(--muted)}
#panel .x:hover{color:var(--text)}
.rel{display:flex;gap:8px;align-items:baseline;padding:6px 0;border-bottom:1px solid var(--line);cursor:pointer}
.rel:hover .rt{text-decoration:underline}
.rel .rid{font:600 12px ui-monospace,Menlo,monospace;white-space:nowrap}
.rel .rt{flex:1}
.rel .rs{font-size:11px;white-space:nowrap}
.rel .rs.done{color:var(--done)} .rel .rs.pending{color:var(--pending)} .rel .rs.neutral{color:var(--neutral)}
.rel .rs.muted{color:var(--muted-c)}
/* focus */
.card .fbtn{position:absolute;top:5px;right:6px;width:22px;height:22px;padding:0;border:0;border-radius:50%;
  background:var(--chip);color:var(--muted);font-size:14px;line-height:22px;display:none;cursor:pointer}
.card:hover .fbtn,.card.root .fbtn{display:block}
.card:hover .type,.card.root .type,.card:hover .due,.card.root .due,.card.picked .due{visibility:hidden}
.card .fbtn:hover{color:var(--text)}
.card.root .fbtn{background:var(--edge-hl);color:#fff}
.card.root{box-shadow:0 0 0 1px var(--edge-hl)}
.card.ctx{opacity:.5}
path.edge.ctx{opacity:.5}
#focusbar{flex-basis:100%;display:flex;flex-wrap:wrap;gap:6px 12px;align-items:center;padding-top:8px;
  border-top:1px dashed var(--line)}
#focusbar[hidden]{display:none}
#focusbar .flabel{font-size:11px;letter-spacing:.06em;text-transform:uppercase;color:var(--muted)}
#fchips{display:inline-flex;gap:6px;flex-wrap:wrap}
.fchip.picked{border-left-color:var(--pending)}
.fchip{display:inline-flex;align-items:center;gap:2px;background:var(--chip);border-left:3px solid var(--edge-hl);
  border-radius:5px;padding:2px 2px 2px 7px;font:600 12px ui-monospace,Menlo,monospace}
.fchip a{color:var(--text);text-decoration:none}
.fchip button{border:0;background:none;padding:0 4px;color:var(--muted);cursor:pointer}
.fchip button:hover{color:var(--text)}
#fadd{background:var(--panel);color:var(--text);border:1px solid var(--line);border-radius:6px;padding:3px 7px;font:inherit;width:190px}
.ftoggle{display:inline-flex;gap:5px;align-items:center;cursor:pointer}
.muted{color:var(--muted)}
#panel .pbtns{display:flex;gap:6px;align-items:center}
#panel .pbtns button{white-space:nowrap}
.lswatch{display:inline-block;width:16px;height:2px;background:var(--pending);opacity:.7;vertical-align:3px;margin-right:5px}
path.edge.pend.hl{stroke:var(--edge-hl);stroke-opacity:1}
.fgroup{display:inline-flex;flex-wrap:wrap;gap:6px 12px;align-items:center}
.fgroup[hidden]{display:none}
#fgo{background:var(--edge-hl);border-color:var(--edge-hl);color:#fff;font-weight:600}
.card.picked{box-shadow:0 0 0 1px var(--pending)}
.card .due{font-size:11px;font-weight:600;white-space:nowrap}
.due.d90{color:var(--amber)} .due.d60{color:var(--orange)} .due.d30,.due.over{color:var(--bad)} .due.later,.due.met{color:var(--muted)}
.card.due-d90{--dc:var(--amber)} .card.due-d60{--dc:var(--orange)} .card.due-d30,.card.due-over{--dc:var(--bad)}
.card.due-d90,.card.due-d60,.card.due-d30,.card.due-over{background:color-mix(in srgb,var(--dc) 16%,var(--card));border-color:color-mix(in srgb,var(--dc) 55%,var(--line))}
.card.due-d30,.card.due-over{box-shadow:0 0 0 1px var(--bad)}
.duebox.d90{border-left-color:var(--amber)} .duebox.d60{border-left-color:var(--orange)} .duebox.d30,.duebox.over{border-left-color:var(--bad)}
#duebtn{border-color:var(--bad);color:var(--bad);font-weight:600}
#duebtn[hidden]{display:none}
.duebox{margin:8px 0;padding:6px 10px;border-left:3px solid var(--muted-c);background:var(--chip);border-radius:4px;font-size:12px}
.card.picked .fbtn{display:block;background:var(--pending);color:#111}
.card.picked .type{visibility:hidden}
#etip{position:fixed;z-index:20;pointer-events:none;display:none;background:var(--panel);color:var(--text);
  border:1px solid var(--line);border-radius:6px;padding:4px 8px;font:12px ui-monospace,SFMono-Regular,Menlo,monospace;
  box-shadow:0 2px 8px rgba(0,0,0,.25);max-width:420px}
#etip div+div{margin-top:2px}
#statusbox{display:none;position:fixed;left:16px;bottom:16px;width:min(520px,calc(100% - 32px));max-height:60%;
  overflow:auto;background:var(--panel);border:1px solid var(--line);border-radius:8px;padding:10px 14px;z-index:9}
#statusbox.open{display:block}
/* Next up: leaves ranked by impact. */
#nextbox{display:none;position:fixed;left:16px;top:calc(var(--hdr,54px) + 6px);width:min(600px,calc(100% - 32px));
  max-height:calc(100% - var(--hdr,54px) - 24px);overflow:auto;z-index:8;background:var(--panel);border:1px solid var(--line);
  border-radius:8px;box-shadow:var(--shadow);padding:10px 12px}
#nextbox.open{display:block}
#nextbox .nhead{display:flex;align-items:center;gap:8px;margin-bottom:6px}
#nextbox .nhead b{font-size:14px}
#nextbox .nhead .close{margin-left:auto}
#nextbox .ntabs{display:inline-flex;border:1px solid var(--line);border-radius:6px;overflow:hidden}
#nextbox .ntabs button{border:0;border-radius:0;padding:3px 8px;color:var(--muted)}
#nextbox .ntabs button+button{border-left:1px solid var(--line)}
#nextbox .ntabs button.on{color:var(--text);background:var(--chip)}
#nextbox .nsub{color:var(--muted);font-size:12px;margin:2px 0 8px}
#nextbox .nx{display:grid;grid-template-columns:auto 1fr auto;gap:2px 8px;padding:7px 6px;border-top:1px solid var(--line);cursor:pointer}
#nextbox .nx:hover{background:var(--chip)}
#nextbox .nx .rank{color:var(--muted);font-variant-numeric:tabular-nums}
#nextbox .nx .t b{font-weight:600}
#nextbox .nx .why{grid-column:2 / 4;color:var(--muted);font-size:12px}
#nextbtn{white-space:nowrap}
#nextbox .nx .who{font-size:11px;padding:1px 6px;border-radius:9px;background:var(--chip);color:var(--muted);align-self:start;white-space:nowrap}
#statusbox a{color:var(--edge-hl)}
/* critical path and roadmap: only on a record with tasks */
body.showcrit .card.crit{box-shadow:0 0 0 2px var(--crit)}
body.showcrit path.edge.crit{stroke:var(--crit);stroke-opacity:1;stroke-width:2.4}
body.showcrit #canvas.focus path.edge.crit:not(.hl){opacity:.35}
.pill.crit{color:var(--crit)} .pill.est{color:var(--muted)}
.cswatch{display:inline-block;width:16px;height:3px;background:var(--crit);vertical-align:3px;margin-right:5px}
.sched{margin:8px 0;padding:6px 10px;border-left:3px solid var(--muted-c);background:var(--chip);border-radius:4px;font-size:12px}
.sched.crit{border-left-color:var(--crit)}
#roadbox{display:none;position:fixed;left:16px;bottom:16px;width:min(820px,calc(100% - 32px));max-height:70%;
  overflow:auto;background:var(--panel);border:1px solid var(--line);border-radius:8px;padding:10px 14px;z-index:9}
#roadbox.open{display:block}
#roadbox h3{margin:2px 0 4px;font-size:14px}
#roadbox table{border-collapse:collapse;width:100%;font-size:12px;margin-top:6px}
#roadbox th,#roadbox td{border-bottom:1px solid var(--line);padding:4px 6px;text-align:left;vertical-align:top}
#roadbox td:first-child{white-space:nowrap}
#roadbox th{color:var(--muted);font-weight:600;font-size:11px;text-transform:uppercase;letter-spacing:.04em}
#roadbox td.num{text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums}
#roadbox tr[data-goto]{cursor:pointer}
#roadbox tr[data-goto]:hover td{background:var(--chip)}
#roadbox tr.crit td:first-child{box-shadow:inset 3px 0 0 var(--crit)}
#roadbox tr.done td{color:var(--muted)}
#roadbox .bar{position:relative;height:10px;min-width:160px;background:var(--chip);border-radius:3px}
#roadbox .bar span{position:absolute;top:0;height:10px;border-radius:3px;background:var(--neutral);opacity:.75}
#roadbox tr.crit .bar span{background:var(--crit);opacity:1}
#roadbox .bar i{position:absolute;top:0;height:10px;border-radius:3px;border:1px dashed var(--muted-c)}
</style>
</head>
<body>
<header>
  <h1>__TITLE__</h1>
  <div class="stats" id="stats"></div>
  <div class="legend">
    <span><span class="dot" style="background:var(--done)"></span>done / verified</span>
    <span><span class="dot" style="background:var(--pending)"></span>waiting / inferred</span>
    <span><span class="dot" style="background:var(--neutral)"></span>goal / requirement</span>
    <span><span class="lswatch"></span>amber arrow = from an unsettled card</span>
    <span id="critlegend" hidden><span class="cswatch"></span>critical path</span>
  </div>
  <div class="tools">
    <select id="goalpick" aria-label="Focus on a goal" title="Focus on a goal: show it and everything it depends on"><option value="">Focus on…</option></select>
    <button id="nextbtn" title="The unsettled cards nothing open is waiting on, ranked by what finishing each would move: within the focus, if any">Next up</button>
    <input type="search" id="q" placeholder="Search cards…">
    <label class="ftoggle" title="All cards; Unsettled only hides settled cards (done, verified, superseded); Actionable only shows just unfinished tasks, open items, proposed decisions and goals not yet reached. Arrows join across hidden cards">Show <select id="only" aria-label="Which cards to show"><option value="">All</option><option value="unsettled">Unsettled only</option><option value="actionable">Actionable only</option></select><span id="ucount" class="muted"></span></label>
    <button id="duebtn" hidden title="Focus on unsettled cards due within 90 days"></button>
    <label class="ftoggle" id="critlabel" hidden title="Outline the unfinished work with no slack, and the arrows between it"><input type="checkbox" id="critchk" checked> Critical path</label>
    <button id="roadbtn" hidden title="Tasks in schedule order, with the critical path">Roadmap</button>
    <button id="statusbtn">Status</button>
    <div class="seg" id="theme" role="group" aria-label="Color scheme">
      <button data-mode="system">System</button><button data-mode="light">Light</button><button data-mode="dark">Dark</button>
    </div>
  </div>
  <div id="focusbar" hidden>
    <span class="flabel" id="flabel">Focus</span><span id="fchips"></span>
    <span id="fcount" class="muted"></span>
    <span class="fgroup" id="fpickctl">
      <button id="fgo">Focus</button><button id="fclear">Clear</button>
      <span class="muted">Shift-click ◎ on more cards to pick them</span>
    </span>
    <span class="fgroup" id="fonctl">
      <input id="fadd" list="fadd-list" placeholder="Add a card…" aria-label="Add a card to the focus">
      <datalist id="fadd-list"></datalist>
      <button id="fexit">Exit focus (Esc)</button>
    </span>
  </div>
</header>
<div id="wrap"><div id="canvas"><svg id="edges"></svg></div></div>
<aside id="panel"></aside>
<div id="statusbox"></div>
<div id="nextbox" role="dialog" aria-label="Next up"></div>
<div id="roadbox"></div>
<script>
const DATA = /*__DATA__*/null;
const W=262, H=92, GAP=150, ROWGAP=34, PADX=20, TOP=40;
const nodes = DATA.nodes, byId = new Map(nodes.map(n=>[n.id,n]));
nodes.forEach(n=>{ n.children=[]; });
nodes.forEach(n=>n.deps.forEach(d=>byId.get(d).children.push(n.id)));
const canvas = document.getElementById('canvas'), svg = document.getElementById('edges');
const wrap = document.getElementById('wrap'), root = document.documentElement;
const esc = s => s.replace(/[&<>"]/g, c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
// Copy-ID buttons. The clipboard API where the page allows it, a hidden
// textarea where it does not (some browsers refuse it on a file:// page).
const COPY_SVG = '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true"><rect x="5.5" y="5.5" width="8" height="8" rx="1.5"/><path d="M10.5 3.5v-1a1 1 0 0 0-1-1h-6a1 1 0 0 0-1 1v6a1 1 0 0 0 1 1h1"/></svg>';
const OK_SVG = '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M3 8.5l3 3 7-7"/></svg>';
const copyBtn = id => `<button class="cbtn" data-copy="${id}" title="Copy ${id}" aria-label="Copy ${id}">${COPY_SVG}</button>`;
function copyText(text){
  if (navigator.clipboard && window.isSecureContext) return navigator.clipboard.writeText(text);
  const t = document.createElement('textarea'); t.value = text; t.style.position = 'fixed'; t.style.opacity = '0';
  document.body.appendChild(t); t.select(); const ok = document.execCommand('copy'); t.remove();
  return ok ? Promise.resolve() : Promise.reject(new Error('copy refused'));
}
document.addEventListener('click', e=>{
  const b = e.target.closest('.cbtn'); if (!b) return;
  e.stopPropagation(); e.preventDefault();
  copyText(b.dataset.copy).then(()=>{
    b.classList.add('ok'); b.innerHTML = OK_SVG; b.title = 'Copied';
    setTimeout(()=>{ b.classList.remove('ok'); b.innerHTML = COPY_SVG; b.title = 'Copy '+b.dataset.copy; }, 1200);
  }, ()=>{ b.title = 'Could not copy'; });
}, true);
const PREFIX_ORDER = ['OPEN','FND','EXP','CON','DEC','TASK','Q','REQ','GOAL'];
const isSettled = n => n.state==='done' || n.state==='muted';
// "Actionable only": unfinished tasks, open items, proposed decisions and unreached goals.
const ACTION_PREFIXES = ['TASK','OPEN','DEC','GOAL'];
const isActionable = n => ACTION_PREFIXES.includes(n.prefix) && !isSettled(n);

// ---- stats
// External cards (another record's entries this one depends on) are drawn but not counted.
const count = (p, st) => nodes.filter(n=>!n.ext && n.prefix===p && (!st || n.state===st)).length;
// Each group shows its total first, so a glance shows whether anything was added since last time.
const stats = [
  ['Open items', `${count('OPEN')}`, `${count('OPEN','pending')} waiting · ${count('OPEN','done')} resolved`],
  ['Findings', `${count('FND')}`, `${count('FND','done')} verified · ${count('FND','pending')} inferred/partly`],
  ['Questions', `${count('Q')}`, `${count('Q','pending')} unanswered`],
  ['Decisions', `${count('DEC')}`, `${count('DEC','done')} recorded/active · ${count('DEC','pending')} proposed`],
];
const CP = DATA.critical || {end:0, effort:0, edges:[], tasks:0, open:0, critTasks:0, unestimated:[]};
const critEdges = new Set(CP.edges);
const fmtD = d => (Math.round(d*10)/10).toString();
if (CP.tasks) stats.push(['Tasks', `${CP.tasks}`, `${CP.tasks-CP.open} done · ${CP.critTasks} critical`],
  ['Critical path', `${fmtD(CP.end)} d`, `${fmtD(CP.effort)} d total effort${CP.unestimated.length ? ' · '+CP.unestimated.length+' unestimated' : ''}`]);
const nExt = nodes.filter(n=>n.ext).length;
document.getElementById('stats').innerHTML = `<span>Cards: <b>${nodes.length - nExt}</b>${nExt ? ` (+${nExt} from other records)` : ''}</span>`
  + stats.map(([k,t,v])=>`<span>${k}: <b>${t}</b> (${v})</span>`).join('')
  + `<span>Built ${esc(DATA.built)}</span>`;

// ---- cards (created once; render() positions or hides them)
// An input counts as unsettled if it is pending, or if it is a goal or a
// question whose own inputs are not all settled, followed down the chain: a
// goal is only as finished as the work under it.
const openMemo = new Map();
const isOpen = id => {
  if (openMemo.has(id)) return openMemo.get(id);
  openMemo.set(id, false);                      // cycle guard
  const n = byId.get(id);
  const v = !!n && (n.state === 'pending' ||
    ((n.prefix === 'GOAL' || n.prefix === 'Q') && n.deps.some(isOpen)));
  openMemo.set(id, v);
  return v;
};
const pendingDeps = n => n.deps.filter(isOpen).length;
// ---- due dates: "- **Due:** YYYY-MM-DD · why" in an entry. Compared with the day the page is viewed.
const DAY = 86400000;
const today = (()=>{ const d = new Date(); return Date.UTC(d.getFullYear(), d.getMonth(), d.getDate()); })();
function dueInfo(n){
  if (!n.due) return null;
  const [y,m,d] = n.due.split('-').map(Number);
  const days = Math.round((Date.UTC(y, m-1, d) - today) / DAY);
  const settled = n.state==='done' || n.state==='muted';
  const short = new Date(Date.UTC(y, m-1, d)).toLocaleDateString(undefined, {month:'short', day:'numeric', year: y!==new Date().getFullYear() ? 'numeric' : undefined, timeZone:'UTC'});
  // tiers: red within 30 days or overdue, orange within 60, amber within 90
  const cls = settled ? 'met' : days < 0 ? 'over' : days <= 30 ? 'd30' : days <= 60 ? 'd60' : days <= 90 ? 'd90' : 'later';
  const rel = days < 0 ? `${-days} day${days===-1?'':'s'} overdue` : days === 0 ? 'due today' : `in ${days} day${days===1?'':'s'}`;
  return {days, settled, cls, short, rel, soon: !settled && days <= 90};
}
for (const n of nodes) {
  const el = document.createElement('div');
  el.className = 'card '+n.state+(n.ext ? ' ext' : ''); el.id = 'card-'+n.id;
  el.style.width=W+'px'; el.style.height=H+'px';
  const p = pendingDeps(n), total = n.deps.length;
  let extra = '';
  if (total && (n.prefix==='GOAL' || n.prefix==='Q')) {
    extra = `<span class="pill ${p? 'pending':'done'}">${total-p}/${total} inputs settled</span>`;
  } else if (p) {
    extra = `<span class="pill bad">${p} input${p>1?'s':''} pending</span>`;
  }
  if (n.prefix==='TASK' && n.state==='pending') {
    extra = (n.est!=null ? `<span class="pill est" title="Estimate">${fmtD(n.est)} d</span>` : `<span class="pill est">no estimate</span>`)
      + (n.cpm.crit ? `<span class="pill crit">critical</span>` : `<span class="pill est" title="Days this task can slip without delaying the end">slack ${fmtD(n.cpm.slack)} d</span>`)
      + (p ? `<span class="pill bad" title="Inputs not settled">${p} blocked</span>` : '');
  }
  if (CP.tasks && n.cpm && n.cpm.crit) el.classList.add('crit');
  const di = dueInfo(n);
  if (di && di.soon) el.classList.add('due-'+di.cls);
  const corner = di ? `<span class="due ${di.cls}" title="Due ${esc(n.due)}${n.dueNote ? ': '+esc(n.dueNote) : ''}">${di.settled ? 'Was due' : 'Due'} ${di.short}</span>`
                    : `<span class="type">${n.type}</span>`;
  el.innerHTML = `<div class="top"><span class="id">${n.id}${copyBtn(n.id)}</span>${corner}</div>
    <button class="fbtn" title="Focus on this card. Shift-click to pick several cards and focus on them together." aria-label="Focus on ${n.id}">◎</button>
    <div class="title" title="${esc(n.title)}">${esc(n.title)}</div>
    <div class="pills"><span class="pill ${n.state}" title="${esc(n.statusFull || n.label)}">${esc(n.label.replace(/ \(.*\)$/, n.label.length>22?' *':'$&'))}</span>${extra}</div>`;
  el.addEventListener('mouseenter',()=>{ if(!selected) highlight(n.id); });
  el.addEventListener('mouseleave',()=>{ if(!selected) clearHighlight(); });
  el.addEventListener('click',e=>{ e.stopPropagation(); select(n.id); });
  el.querySelector('.fbtn').addEventListener('click', e=>{ e.stopPropagation(); focusButton(n.id, e.shiftKey); });
  canvas.appendChild(el); n.el = el;
}

// ---- layout: longest dependency path picks the column; sources sit next to their first
// consumer; barycenter sweeps order the rows. Runs on whatever subset is in view.
function layout(ids, depsOf, kidsOf){
  const col = new Map();
  const depth = i => {
    if (col.has(i)) return col.get(i);
    col.set(i, 0);  // guard; the builder already rejects cycles
    const d = 1 + Math.max(-1, ...depsOf(i).map(depth));
    col.set(i, d); return d;
  };
  ids.forEach(depth);
  ids.forEach(i=>{ const k = kidsOf(i);
    if (!depsOf(i).length && k.length) col.set(i, Math.max(0, Math.min(...k.map(c=>col.get(c))) - 1)); });
  const ncols = Math.max(0, ...ids.map(i=>col.get(i))) + 1;
  const keyCmp = (a,b) => { const A=byId.get(a), B=byId.get(b);
    return PREFIX_ORDER.indexOf(A.prefix)-PREFIX_ORDER.indexOf(B.prefix) || A.num-B.num; };
  const cols = Array.from({length:ncols}, (_,c)=>ids.filter(i=>col.get(i)===c).sort(keyCmp));
  const all = [...Array(ncols).keys()];
  for (let it=0; it<12; it++) for (const dir of [1,-1]) {
    const pos = new Map(); cols.forEach(c=>c.forEach((i,r)=>pos.set(i,r)));
    for (const c of (dir===1 ? all.slice(1) : all.slice(0,-1).reverse())) {
      const scored = cols[c].map((i,r)=>{
        const ps = (dir===1 ? depsOf(i) : kidsOf(i)).filter(x=>pos.has(x)).map(x=>pos.get(x));
        const loner = !depsOf(i).length && !kidsOf(i).length;
        return [loner?1:0, ps.length ? ps.reduce((a,b)=>a+b,0)/ps.length : r, r, i];
      });
      scored.sort((a,b)=>a[0]-b[0] || a[1]-b[1] || a[2]-b[2]);
      cols[c] = scored.map(s=>s[3]); cols[c].forEach((i,r)=>pos.set(i,r));
    }
  }
  const out = new Map(); cols.forEach((c,ci)=>c.forEach((i,r)=>out.set(i,{col:ci,row:r})));
  return {pos:out, ncols};
}

// ---- focus: focused cards, everything they depend on (all the way down), and their direct
// users faded as context. "Unsettled only" hides settled inputs and joins the arrows across them.
let focusIds = [], unsettledOnly = false, actionableOnly = false, selected = null, view = null, edges = [];
const filtering = () => unsettledOnly || actionableOnly;
const hideCard = n => (unsettledOnly && isSettled(n)) || (actionableOnly && !isActionable(n));
function computeView(){
  if (!focusIds.length && !filtering()) {
    return {ids: nodes.map(n=>n.id), deps: id=>byId.get(id).deps, ctx: new Set(), roots: new Set(), core: nodes.length};
  }
  const roots = new Set(focusIds), core = new Set(focusIds), ctx = new Set();
  if (focusIds.length) {
    const up = new Set();
    const walk = i => byId.get(i).deps.forEach(d=>{ if (!up.has(d)) { up.add(d); walk(d); } });
    focusIds.forEach(walk);
    up.forEach(a=>{ if (!roots.has(a) && !hideCard(byId.get(a))) core.add(a); });
    focusIds.forEach(r=>byId.get(r).children.forEach(c=>{ if (!core.has(c)) ctx.add(c); }));
  } else {
    // Full map with a filter on: every card it keeps; arrows join across the hidden ones.
    nodes.forEach(n=>{ if (!hideCard(n)) core.add(n.id); });
  }
  const memo = new Map();
  const deps = id => {
    if (ctx.has(id)) return byId.get(id).deps.filter(d=>roots.has(d));
    if (memo.has(id)) return memo.get(id);
    const res = new Set(), seen = new Set();
    const dfs = i => byId.get(i).deps.forEach(d=>{
      if (seen.has(d)) return; seen.add(d);
      if (core.has(d)) res.add(d); else dfs(d);
    });
    dfs(id);
    const arr = [...res]; memo.set(id, arr); return arr;
  };
  return {ids: [...core, ...ctx], deps, ctx, roots, core: core.size};
}

function render(){
  view = computeView();
  const vset = new Set(view.ids);
  const kids = new Map(view.ids.map(i=>[i,[]]));
  view.ids.forEach(i=>view.deps(i).forEach(d=>kids.get(d).push(i)));
  view.kids = i => kids.get(i) || [];
  const {pos, ncols} = layout(view.ids, view.deps, view.kids);
  for (const n of nodes) {
    const on = vset.has(n.id);
    n.el.style.display = on ? '' : 'none';
    n.el.classList.toggle('ctx', view.ctx.has(n.id));
    n.el.classList.toggle('root', view.roots.has(n.id));
    if (on) {
      const p = pos.get(n.id); n.col = p.col; n.row = p.row;
      n.x = PADX + n.col*(W+GAP); n.y = TOP + n.row*(H+ROWGAP);
      n.el.style.left = n.x+'px'; n.el.style.top = n.y+'px';
    }
  }
  const vnodes = view.ids.map(i=>byId.get(i));
  const cols = Array.from({length:ncols}, (_,c)=>vnodes.filter(n=>n.col===c).sort((a,b)=>a.row-b.row));
  const maxRows = Math.max(1, ...cols.map(c=>c.length));
  const width = PADX*2 + ncols*W + (ncols-1)*GAP, height = TOP + maxRows*(H+ROWGAP) + 40;
  canvas.style.width = width+'px'; canvas.style.height = height+'px';
  svg.setAttribute('width', width); svg.setAttribute('height', height);
  canvas.querySelectorAll('.colhead').forEach(h=>h.remove());
  const heads = focusIds.length ? {} : {0:'Foundations', [ncols-1]:'Goals'};
  for (const [c,label] of Object.entries(heads)) {
    const h = document.createElement('div'); h.className='colhead'; h.textContent=label;
    h.style.left = (PADX + c*(W+GAP))+'px'; h.style.top='12px'; canvas.appendChild(h);
  }
  edges = [];
  view.ids.forEach(t=>view.deps(t).forEach(s=>edges.push({s:byId.get(s), t:byId.get(t)})));
  route(cols, maxRows);
  updateFocusBar();
  if (selected && !vset.has(selected)) deselect();
  else if (selected) highlight(selected);
  else clearHighlight();
}

// ---- edge routing (orthogonal)
// Rules: (1) arrows FROM the same card share one path and split only where they diverge:
// one exit port per card, and one vertical trunk per source in each gap. Each target gets
// its own entry port and arrowhead. (2) Paths favor the middle of a gap between columns,
// or of the space between rows, and build outward from there (center, +1, -1, +2, -2 ...).
// (3) A horizontal run that crosses another source's vertical run draws a small hop.
const NS='http://www.w3.org/2000/svg';
const dist = (a,b) => Math.hypot(a[0]-b[0], a[1]-b[1]);
const along = (a,b,t) => { const L = dist(a,b)||1; return [a[0]+(b[0]-a[0])/L*t, a[1]+(b[1]-a[1])/L*t]; };
function route(cols, maxRows){
  const PORT = H/2;
  const inPort = new Map();
  for (const id of view.ids) {
    const n = byId.get(id);
    const ins = view.deps(id).map(d=>byId.get(d)).sort((a,b)=>a.y-b.y || b.col-a.col);
    const k = ins.length;
    ins.forEach((d,i)=>inPort.set(d.id+'>'+n.id, k===1 ? n.y+PORT : n.y + H*(0.2 + 0.6*i/(k-1))));
  }
  const gapX0 = g => PADX + g*(W+GAP) + W;
  const blocked = (c,y,m=8) => cols[c].some(o => y > o.y-m && y < o.y+H+m);
  const CH_OFFS = [0,-6,6,-12,12];
  const chanUse = new Map(), srcChans = new Map(), trunks = new Map();
  function addTrunk(gap, src, a, b){
    const key = gap+'|'+src;
    let T = trunks.get(key);
    if (!T) { T = {gap, src, lo:Infinity, hi:-Infinity}; trunks.set(key, T); }
    T.lo = Math.min(T.lo, a, b); T.hi = Math.max(T.hi, a, b);
    return T;
  }
  for (const e of edges) {
    const s=e.s, t=e.t;
    e.sy = s.y + PORT; e.ty = inPort.get(s.id+'>'+t.id); e.mid = null;
    const inner = []; for (let c=s.col+1; c<t.col; c++) inner.push(c);
    if (inner.length && inner.some(c=>blocked(c,e.sy))) {
      // Needs a channel between rows. Reuse this source's existing channel if it fits.
      let best = null;
      for (const y of (srcChans.get(s.id)||[])) if (!inner.some(c=>blocked(c,y,2))) { best = y; break; }
      if (best === null) {
        const cands = new Set([TOP-18, TOP+maxRows*(H+ROWGAP)-ROWGAP/2+6]);
        inner.forEach(c=>cols[c].forEach(o=>{ cands.add(o.y-ROWGAP/2); cands.add(o.y+H+ROWGAP/2); }));
        let bc = Infinity, by = null;
        for (const y of cands) {
          if (inner.some(c=>blocked(c,y))) continue;
          const cost = Math.abs(y-e.sy) + Math.abs(y-e.ty);
          if (cost < bc) { bc = cost; by = y; }
        }
        const key = Math.round(by), k = chanUse.get(key)||0; chanUse.set(key, k+1);
        best = by + CH_OFFS[k % CH_OFFS.length];
        if (!srcChans.has(s.id)) srcChans.set(s.id, []);
        srcChans.get(s.id).push(best);
      }
      e.mid = best;
      e.T0 = addTrunk(s.col, s.id, e.sy, e.mid);
      e.T1 = addTrunk(t.col-1, s.id, e.mid, e.ty);
    } else {
      e.T1 = addTrunk(t.col-1, s.id, e.sy, e.ty);
    }
  }
  // Lanes: center of the gap first, then alternate outward. Longest trunks claim the middle.
  const STEP = 9, maxSlots = Math.max(1, Math.floor((GAP-24)/STEP));
  const slotOrder = [0];
  for (let i=1; slotOrder.length<maxSlots; i++) { slotOrder.push(i); if (slotOrder.length<maxSlots) slotOrder.push(-i); }
  const byGap = new Map();
  for (const T of trunks.values()) { if (!byGap.has(T.gap)) byGap.set(T.gap, []); byGap.get(T.gap).push(T); }
  for (const [g, list] of byGap) {
    list.sort((a,b)=>(b.hi-b.lo)-(a.hi-a.lo));
    const used = new Map();
    for (const T of list) {
      let slot = slotOrder.find(sl => (used.get(sl)||[]).every(o => T.lo > o.hi+8 || T.hi < o.lo-8));
      if (slot === undefined) slot = slotOrder[slotOrder.length-1];
      if (!used.has(slot)) used.set(slot, []);
      used.get(slot).push(T);
      T.x = gapX0(g) + GAP/2 + slot*STEP;
    }
  }
  for (const e of edges) {
    const sx = e.s.x+W, tx = e.t.x-2;
    e.pts = e.mid==null
      ? [[sx,e.sy],[e.T1.x,e.sy],[e.T1.x,e.ty],[tx,e.ty]]
      : [[sx,e.sy],[e.T0.x,e.sy],[e.T0.x,e.mid],[e.T1.x,e.mid],[e.T1.x,e.ty],[tx,e.ty]];
  }
  // Vertical runs, for hop detection.
  const VSEGS = [];
  for (const e of edges) for (let i=0; i<e.pts.length-1; i++) {
    const [a,b] = [e.pts[i], e.pts[i+1]];
    if (Math.abs(a[0]-b[0]) < 0.5 && Math.abs(a[1]-b[1]) > 0.5)
      VSEGS.push({x:a[0], lo:Math.min(a[1],b[1]), hi:Math.max(a[1],b[1]), src:e.s.id});
  }
  function pathD(pts, src){
    const R = 5, HOP = 4, n = pts.length, rr = [];
    for (let i=1; i<n-1; i++) {
      const d1 = dist(pts[i-1],pts[i]), d2 = dist(pts[i],pts[i+1]);
      rr[i] = (d1<0.5 || d2<0.5) ? 0 : Math.min(R, d1/2, d2/2);
    }
    let cur = pts[0], d = `M${cur[0]},${cur[1]}`;
    for (let i=0; i<n-1; i++) {
      const a = pts[i], b = pts[i+1];
      const end = (i+1 < n-1) ? along(b, a, rr[i+1]) : b;
      if (Math.abs(a[1]-b[1]) < 0.5 && Math.abs(a[0]-b[0]) > 0.5) {
        const y = a[1], dir = Math.sign(b[0]-a[0]);
        const xs = [...new Set(VSEGS.filter(v => v.src!==src && y > v.lo+0.5 && y < v.hi-0.5
                     && (v.x-cur[0])*dir > HOP+1 && (end[0]-v.x)*dir > HOP+1).map(v => Math.round(v.x*10)/10))]
                   .sort((p,q) => (p-q)*dir);
        for (const x of xs) d += ` L${x-dir*HOP},${y} A${HOP},${HOP} 0 0 ${dir>0?1:0} ${x+dir*HOP},${y}`;
      }
      d += ` L${end[0]},${end[1]}`;
      if (i+1 < n-1) { const c = pts[i+1], nx = along(c, pts[i+2], rr[i+1]); d += ` Q${c[0]},${c[1]} ${nx[0]},${nx[1]}`; cur = nx; }
    }
    return d;
  }
  svg.innerHTML = `<defs><marker id="arr" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto">
    <path d="M0,0 L8,4 L0,8 z" fill="context-stroke"/></marker></defs>`;
  for (const e of edges) {
    const p = document.createElementNS(NS,'path');
    p.setAttribute('d', pathD(e.pts, e.s.id)); p.setAttribute('marker-end','url(#arr)');
    p.setAttribute('class','edge'+(e.s.state==='pending'?' pend':'')+(view.ctx.has(e.t.id)?' ctx':'')
      +(critEdges.has(e.s.id+'>'+e.t.id)?' crit':''));
    svg.appendChild(p); e.el = p;
  }
}

// ---- hover / selection highlighting (within the current view)
function lineage(id){
  const up=new Set(), down=new Set();
  const walkUp=i=>view.deps(i).forEach(d=>{ if(!up.has(d)){up.add(d);walkUp(d);} });
  const walkDown=i=>view.kids(i).forEach(c=>{ if(!down.has(c)){down.add(c);walkDown(c);} });
  walkUp(id); walkDown(id); return {up,down};
}
function highlight(id){
  const {up,down} = lineage(id), all = new Set([id,...up,...down]);
  canvas.classList.add('focus');
  nodes.forEach(n=>n.el.classList.toggle('hl', all.has(n.id)));
  edges.forEach(e=>e.el.classList.toggle('hl',
    (all.has(e.s.id) && all.has(e.t.id)) && ((up.has(e.s.id)||e.s.id===id) && (up.has(e.t.id)||e.t.id===id)
     || (down.has(e.t.id) && (down.has(e.s.id)||e.s.id===id)))));
}
function clearHighlight(){
  canvas.classList.remove('focus');
  nodes.forEach(n=>n.el.classList.remove('hl')); edges.forEach(e=>e.el.classList.remove('hl'));
}

// ---- hovering a line highlights that connection (all lines under the pointer, so a shared
// trunk lights every branch that runs along it) and labels it next to the cursor.
const etip = document.createElement('div'); etip.id = 'etip'; document.body.appendChild(etip);
let edgeHover = false;
function edgesAt(x, y){
  const M = 5;   // pointer tolerance in px; every segment is horizontal or vertical
  return edges.filter(e=>{
    for (let i=0; i<e.pts.length-1; i++) {
      const a = e.pts[i], b = e.pts[i+1];
      if (x >= Math.min(a[0],b[0])-M && x <= Math.max(a[0],b[0])+M &&
          y >= Math.min(a[1],b[1])-M && y <= Math.max(a[1],b[1])+M) return true;
    }
    return false;
  });
}
function endEdgeHover(){
  if (!edgeHover) return;
  edgeHover = false; etip.style.display = 'none'; canvas.style.cursor = '';
  if (!selected) clearHighlight();
}
wrap.addEventListener('mousemove', e=>{
  if (selected || e.target.closest('.card')) { endEdgeHover(); return; }
  const r = canvas.getBoundingClientRect();
  const hits = edgesAt(e.clientX - r.left, e.clientY - r.top);
  if (!hits.length) { endEdgeHover(); return; }
  edgeHover = true;
  const ends = new Set(hits.flatMap(h=>[h.s.id, h.t.id])), hit = new Set(hits);
  canvas.classList.add('focus');
  nodes.forEach(n=>n.el.classList.toggle('hl', ends.has(n.id)));
  edges.forEach(x=>x.el.classList.toggle('hl', hit.has(x)));
  const bySrc = new Map();
  hits.forEach(h=>{ if (!bySrc.has(h.s.id)) bySrc.set(h.s.id, []); bySrc.get(h.s.id).push(h.t.id); });
  etip.innerHTML = [...bySrc].map(([s,ts])=>`<div>${s} → ${ts.join(', ')}</div>`).join('');
  etip.style.display = 'block';
  const x = Math.min(e.clientX + 14, innerWidth - etip.offsetWidth - 8);
  etip.style.left = x+'px'; etip.style.top = (e.clientY + 14)+'px';
});
wrap.addEventListener('mouseleave', endEdgeHover);

// ---- side panel
const panel = document.getElementById('panel');
function rel(id){
  const n = byId.get(id);
  return `<div class="rel" data-goto="${id}"><span class="rid">${id}</span><span class="rt">${esc(n.title)}</span>`
       + `<span class="rs ${n.state}">${esc(n.label)}</span></div>`;
}
function select(id, scroll){
  const n = byId.get(id); if(!n) return;
  if (!view.ids.includes(id)) {   // jumping to a hidden card leaves focus, then "Unsettled only"
    focusIds = []; render();
    if (!view.ids.includes(id)) { unsettledOnly = actionableOnly = false; render(); }
  }
  if (selected && selected !== id) byId.get(selected).el.classList.remove('sel');
  selected = id; n.el.classList.add('sel'); highlight(id);
  const pend = pendingDeps(n), inFocus = focusIds.includes(id), isPicked = picked.includes(id);
  const fLabel = inFocus ? 'Unfocus' : (!focusIds.length && picked.length ? (isPicked ? '◎ Focus on picked' : '◎ Focus with picked') : '◎ Focus');
  const fTitle = inFocus ? 'Remove this card from the focus'
    : focusIds.length ? 'Show only this card and what it depends on (Shift-click to add it to the focus)'
    : 'Show only this card and what it depends on (Shift-click to pick it, to focus on several cards together)';
  panel.innerHTML = `<div class="head"><div><div class="meta">${n.type} · ${n.file}</div>
      <h2>${n.id}${copyBtn(n.id)} — ${esc(n.title)}</h2></div>
      <div class="pbtns"><button id="pfocus" title="${fTitle}">${fLabel}</button>
      <button class="x" id="pclose" title="Close" aria-label="Close">✕</button></div></div>
    <div class="pills"><span class="pill ${n.state}">${esc(n.label)}</span>
      ${pend? `<span class="pill bad">${pend} input${pend>1?'s':''} pending</span>`:''}</div>
    ${(()=>{ const d = dueInfo(n); return d ? `<div class="duebox ${d.cls}"><b>Due ${esc(n.due)}</b> (${d.settled ? 'settled' : d.rel})${n.dueNote ? ' · '+esc(n.dueNote) : ''}</div>` : ''; })()}
    ${(()=>{ const c = n.cpm; if (!CP.tasks || !c || (n.est==null && !c.crit && n.prefix!=='TASK')) return '';
      const parts = [];
      if (n.est!=null) parts.push(`<b>Estimate ${fmtD(n.est)} d</b>`);
      else if (n.prefix==='TASK') parts.push('<b>No estimate</b>');
      if (n.owner) parts.push('Owner: '+esc(n.owner));
      if (n.state==='pending') parts.push(`earliest start day ${fmtD(c.es)}, finish day ${fmtD(c.ef)}`,
        c.crit ? '<b>critical</b>: no slack' : `slack ${fmtD(c.slack)} d`);
      return `<div class="sched ${c.crit?'crit':''}">${parts.join(' · ')}</div>`; })()}
    <div class="sec">Depends on (${n.deps.length})</div>
    ${n.deps.length? n.deps.map(rel).join('') : '<div class="meta">Nothing. This is a foundation.</div>'}
    <div class="sec">Used by (${n.children.length})</div>
    ${n.children.length? n.children.map(rel).join('') : '<div class="meta">Nothing yet.</div>'}
    <div class="sec">Full entry</div><div class="body">${n.html}</div>`;
  panel.scrollTop = 0;
  panel.classList.add('open'); document.body.classList.add('panel-open');
  document.getElementById('pclose').onclick = ()=>deselect();
  document.getElementById('pfocus').onclick = e=>{
    if (focusIds.includes(id)) setFocus(focusIds.filter(f=>f!==id));
    else focusButton(id, e.shiftKey);
  };
  if (scroll) n.el.scrollIntoView({behavior:'smooth', block:'center', inline:'center'});
  syncHash();
}
function deselect(){
  if (selected) byId.get(selected).el.classList.remove('sel');
  selected=null; panel.classList.remove('open'); document.body.classList.remove('panel-open'); clearHighlight();
  syncHash();
}

// ---- focus controls
// Picking: in the full map, Shift-click ◎ picks cards without filtering anything, so several can
// be chosen; "Focus" (or a plain ◎) then shows all their chains together. Inside a focus,
// Shift-click ◎ adds a visible card (useful on the faded direct users) and "Add a card…" adds any card.
let picked = [];
function setPicked(ids){
  picked = ids;
  nodes.forEach(n=>n.el.classList.toggle('picked', picked.includes(n.id)));
  updateFocusBar();
  if (selected) select(selected);   // refresh the panel's Focus button
}
function focusButton(id, shift){
  if (focusIds.length) return focusCard(id, shift);
  if (shift) return setPicked(picked.includes(id) ? picked.filter(p=>p!==id) : [...picked, id]);
  setFocus(picked.includes(id) ? picked : [...picked, id]);
}
function setFocus(ids){
  if (picked.length) { picked = []; nodes.forEach(n=>n.el.classList.remove('picked')); }
  focusIds = ids.filter((v,i,a)=>byId.has(v) && a.indexOf(v)===i);
  render();
  wrap.scrollTo({left:0, top:0});
  if (selected) select(selected);   // refresh the panel's Focus button
  syncHash();
}
// ---- the Focus on picker: this record's goals, sub-goals indented under the
// goals that depend on them, open ones first and achieved ones after.
const goalPick = document.getElementById('goalpick');
(function fillGoalPicker(){
  const goals = nodes.filter(n=>n.prefix==='GOAL' && !n.ext);
  const isGoal = new Set(goals.map(g=>g.id));
  const subs = new Map(goals.map(g=>[g.id, g.deps.filter(d=>isGoal.has(d))]));
  const hasParent = new Set([...subs.values()].flat());
  const byOpen = (a,b)=>(a.state==='done')-(b.state==='done') || a.id.localeCompare(b.id, undefined, {numeric:true});
  const opts = [], seen = new Set();
  const walk = (g, depth) => {
    if (seen.has(g.id)) return; seen.add(g.id);
    const mark = g.state==='done' ? '✓ ' : '';
    const t = g.title.length > 60 ? g.title.slice(0,59)+'…' : g.title;
    opts.push(`<option value="${g.id}">${'\u00a0\u00a0\u00a0'.repeat(depth)}${depth?'↳ ':''}${mark}${g.id} · ${esc(t)}</option>`);
    subs.get(g.id).map(id=>byId.get(id)).sort(byOpen).forEach(c=>walk(c, depth+1));
  };
  goals.filter(g=>!hasParent.has(g.id)).sort(byOpen).forEach(g=>walk(g, 0));
  goals.filter(g=>!seen.has(g.id)).sort(byOpen).forEach(g=>walk(g, 0));
  goalPick.insertAdjacentHTML('beforeend', opts.join(''));
  goalPick.hidden = !goals.length;
})();
goalPick.addEventListener('change', ()=>{ setFocus(goalPick.value ? [goalPick.value] : []); goalPick.blur(); });

function focusCard(id, add){
  if (add) setFocus(focusIds.includes(id) ? focusIds.filter(f=>f!==id) : [...focusIds, id]);
  else setFocus(focusIds.length===1 && focusIds[0]===id ? [] : [id]);
}
const fbar = document.getElementById('focusbar');
function updateFocusBar(){
  const picking = !focusIds.length && picked.length > 0;
  fbar.hidden = !focusIds.length && !picking;
  document.getElementById('fpickctl').hidden = !picking;
  document.getElementById('fonctl').hidden = !focusIds.length;
  document.getElementById('flabel').textContent = picking ? 'Picked' : 'Focus';
  if (picking) {
    document.getElementById('fchips').innerHTML = picked.map(id=>
      `<span class="fchip picked"><a href="#" data-goto="${id}" title="${esc(byId.get(id).title)}">${id}</a>`
      + `<button data-unpick="${id}" title="Unpick" aria-label="Unpick ${id}">✕</button></span>`).join('');
    document.getElementById('fcount').textContent = '';
    document.getElementById('fgo').textContent = `Focus on ${picked.length} card${picked.length>1?'s':''}`;
  }
  if (focusIds.length) {
    document.getElementById('fchips').innerHTML = focusIds.map(id=>
      `<span class="fchip"><a href="#" data-goto="${id}" title="${esc(byId.get(id).title)}">${id}</a>`
      + `<button data-unfocus="${id}" title="Remove from focus" aria-label="Remove ${id} from focus">✕</button></span>`).join('');
    const c = view.ctx.size;
    document.getElementById('fcount').textContent =
      `${view.core} of ${nodes.length} cards` + (c ? ` + ${c} direct user${c>1?'s':''} (faded)` : '');
  }
  if (nb && nb.classList.contains('open')) drawNext();   // Next up follows the focus
  // The picker names the focused goal, and reads "Focus on…" otherwise.
  goalPick.value = focusIds.length===1 && byId.get(focusIds[0]).prefix==='GOAL' ? focusIds[0] : '';
  document.getElementById('only').value = actionableOnly ? 'actionable' : unsettledOnly ? 'unsettled' : '';
  document.getElementById('ucount').textContent = filtering() && !focusIds.length ? ` (${view.core} of ${nodes.length})` : '';
  setH();
}
fbar.addEventListener('click', e=>{
  const u = e.target.closest('[data-unfocus]');
  if (u) { e.stopPropagation(); setFocus(focusIds.filter(f=>f!==u.dataset.unfocus)); }
  const k = e.target.closest('[data-unpick]');
  if (k) { e.stopPropagation(); setPicked(picked.filter(p=>p!==k.dataset.unpick)); }
});
document.getElementById('fgo').addEventListener('click', ()=>setFocus(picked));
document.getElementById('fclear').addEventListener('click', ()=>setPicked([]));
document.getElementById('only').addEventListener('change', e=>{
  unsettledOnly = e.target.value === 'unsettled'; actionableOnly = e.target.value === 'actionable'; setFocus(focusIds); });
document.getElementById('fexit').addEventListener('click', ()=>setFocus([]));
// "Add a card…": type an ID or part of a title; picking a suggestion adds that card to the focus.
document.getElementById('fadd-list').innerHTML =
  nodes.map(n=>`<option value="${n.id} — ${esc(n.title)}"></option>`).join('');
const fadd = document.getElementById('fadd');
fadd.addEventListener('change', ()=>{
  const id = (fadd.value.match(/^\s*([A-Z]+-\d{3})/i) || [])[1];
  fadd.value = '';
  if (id && byId.has(id.toUpperCase()) && !focusIds.includes(id.toUpperCase())) setFocus([...focusIds, id.toUpperCase()]);
});

// ---- address: #focus=ID,ID&only=unsettled|actionable&card=ID survives reloads and rebuilds
function syncHash(){
  const p = new URLSearchParams();
  if (focusIds.length) p.set('focus', focusIds.join(','));
  if (filtering()) p.set('only', actionableOnly ? 'actionable' : 'unsettled');
  if (selected) p.set('card', selected);
  const h = p.toString().replace(/%2C/g, ',');
  try { history.replaceState(null, '', h ? '#'+h : location.pathname + location.search); } catch(_){}
}

document.addEventListener('click', e=>{
  const g = e.target.closest('[data-goto]');
  if (g){ e.preventDefault(); select(g.dataset.goto, true); return; }
  // A control that re-rendered itself (e.g. the panel's Focus button) is no longer in the page.
  if (!e.target.isConnected) return;
  // Anything that is not a card or the panel closes the panel.
  if (!e.target.closest('#panel') && !e.target.closest('.card')) deselect();
});
document.addEventListener('keydown', e=>{
  if (e.key !== 'Escape') return;
  if (selected) deselect(); else if (focusIds.length) setFocus([]); else if (picked.length) setPicked([]);
});

// ---- search
document.getElementById('q').addEventListener('input', e=>{
  const q = e.target.value.trim().toLowerCase();
  nodes.forEach(n=>n.el.classList.toggle('nomatch', !!q &&
    !(n.id.toLowerCase().includes(q) || n.title.toLowerCase().includes(q) || n.text.toLowerCase().includes(q))));
});

// ---- "Due soon" button: focuses on unsettled cards due within 90 days (or overdue)
const dueSoon = nodes.filter(n=>{ const d = dueInfo(n); return d && d.soon; }).sort((a,b)=>a.due.localeCompare(b.due));
const dueBtn = document.getElementById('duebtn');
if (dueSoon.length) {
  dueBtn.hidden = false;
  dueBtn.textContent = `Due soon (${dueSoon.length})`;
  dueBtn.title = 'Focus on: ' + dueSoon.map(n=>`${n.id} (${n.due})`).join(', ');
  dueBtn.addEventListener('click', e=>{ e.stopPropagation(); setFocus(dueSoon.map(n=>n.id)); });
}

// ---- Next up: the "leaf" tasks, unsettled cards
// none of whose own inputs is unsettled, so each can be started now, ranked by
// what finishing it would move. Score = 10 x the sum, over the open goals it
// leads to, of 1 / (the unsettled cards left under that goal), so a leaf under
// a nearly finished sub-goal counts most; + the unsettled cards that depend on
// it, directly or through a chain; + a boost as its due date nears. Within a
// focus it ranks only the focused cards. Each row says why it ranks there.
const nb = document.getElementById('nextbox');
let nextTab = 'all';
const isOpenGoal = n => n && n.prefix === 'GOAL' && !isSettled(n);
// Work to start: open items, questions, running experiments, proposed decisions.
// Not findings: "Observed once" is a confidence level, not a task.
const isTask = n => n && !n.ext && n.state === 'pending' && ['OPEN','Q','EXP','DEC','TASK'].includes(n.prefix);
const leftUnder = new Map();
function pendingUnder(gid){
  if (leftUnder.has(gid)) return leftUnder.get(gid);
  const seen = new Set(), st = [gid]; let c = 0;
  while (st.length) { const i = st.pop(); for (const d of (byId.get(i)?.deps || [])) {
    if (seen.has(d)) continue; seen.add(d); const m = byId.get(d); if (!m) continue;
    if (m.state === 'pending' && ['OPEN','Q','EXP','DEC','TASK'].includes(m.prefix)) c++; st.push(d); } }
  leftUnder.set(gid, c); return c;
}
// Who a card waits on: a task's Owner, else an entry's "Waiting on:". The first
// capitalized word names them ("Dana, with Claude for the code" -> Dana); one
// waiting on nobody is Claude's to move.
function whoFor(n){
  const src = n.prefix === 'TASK' ? (n.owner || '') : ((/Waiting on:\s*([^·\n]+)/.exec(n.text || '') || [])[1] || '');
  const w = src.trim();
  if (!w) return 'Unassigned';
  if (/^nobody/i.test(w)) return 'Claude';
  const m = /^[A-Z][\w'-]*/.exec(w);
  return m ? m[0].replace(/'s$/, '') : 'Other';
}
function rankLeaves(){
  const inView = new Set(focusIds.length ? view.ids.filter(i=>!view.ctx.has(i)) : nodes.map(n=>n.id));
  const out = [];
  for (const n of nodes) {
    if (!isTask(n) || !inView.has(n.id)) continue;
    if (n.deps.some(d=>{ const m = byId.get(d); return m && m.state === 'pending' && m.prefix !== 'GOAL'; })) continue;
    // The nearest open goals: breadth-first along "used by", stopping at the
    // first ring that holds a goal. Long incidental chains through the
    // record's history no longer count every goal they happen to reach.
    const down = (n.children || []).filter(k=>{ const m = byId.get(k); return m && m.state === 'pending' && m.prefix !== 'GOAL'; });
    let ring = [n.id], seen = new Set([n.id]), goals = [], hops = 0;
    while (ring.length && !goals.length && hops < 12) {
      hops++; const next = [];
      for (const i of ring) for (const k of (byId.get(i)?.children || [])) {
        if (seen.has(k)) continue; seen.add(k);
        if (isOpenGoal(byId.get(k)) && inView.has(k)) goals.push(k); else next.push(k);
      }
      ring = next;
    }
    const gl = goals.map(g=>({g, left: Math.max(1, pendingUnder(g)), hops})).sort((a,b)=>a.left-b.left);
    const di = dueInfo(n);
    const dueBoost = !di || di.settled ? 0 : di.days < 0 ? 6 : di.days <= 7 ? 5 : di.days <= 30 ? 3 : di.days <= 60 ? 1 : 0;
    // Closer goals and nearly finished ones count most; a goal one step away
    // counts fully, two steps half, and so on.
    const score = 10 * gl.reduce((s,x)=>s + 1/x.left, 0) / hops + down.length + dueBoost;
    out.push({n, gl, down: down.length, di, score, who: whoFor(n)});
  }
  return out.sort((a,b)=>b.score - a.score || a.n.id.localeCompare(b.n.id, undefined, {numeric:true}));
}
function drawNext(){
  const all = rankLeaves();
  const counts = {all: all.length};
  all.forEach(r=>counts[r.who] = (counts[r.who] || 0) + 1);
  const names = Object.keys(counts).filter(k=>!['all','Other','Unassigned'].includes(k)).sort((a,b)=>counts[b]-counts[a] || a.localeCompare(b));
  const list = (nextTab === 'all' ? all : all.filter(r=>r.who === nextTab)).slice(0, 15);
  const tabs = [['all','All'], ...names.map(k=>[k,k]), ['Other','Other'], ['Unassigned','Unassigned']]
    .filter(([k])=>k === 'all' || counts[k]).map(([k,l])=>
    `<button data-ntab="${k}" class="${nextTab===k?'on':''}">${l} ${counts[k] || 0}</button>`).join('');
  const scope = focusIds.length ? `within the focus on ${focusIds.join(', ')}` : 'across the whole map';
  const rows = list.map((r,i)=>{
    const why = [];
    if (r.gl.length) why.push(r.gl.map(x=>`${x.g} (${x.left} open task${x.left>1?'s':''} under it)`).join(', ')
      + (r.gl[0].hops > 1 ? `, ${r.gl[0].hops} steps away` : ', directly'));
    if (r.down) why.push(r.down > 1 ? `${r.down} open cards wait on it` : '1 open card waits on it');
    if (r.di && !r.di.settled) why.push(r.di.days < 0 ? r.di.rel : r.di.days === 0 ? 'due today' : 'due ' + r.di.rel);
    return `<div class="nx" data-goto="${r.n.id}"><span class="rank">${i+1}</span>`
      + `<span class="t"><b>${r.n.id}</b> ${esc(r.n.title)}</span><span class="who">${r.who}</span>`
      + `<span class="why">${esc(why.join(' · ') || 'serves no open goal in view')}</span></div>`;
  }).join('');
  nb.innerHTML = `<div class="nhead"><b>Next up</b><span class="ntabs">${tabs}</span><button class="close" id="nclose" aria-label="Close">✕</button></div>`
    + `<div class="nsub">Unsettled cards nothing open is waiting on, ${scope}, ranked by what finishing each would move.</div>`
    + (rows || '<div class="nsub">Nothing here.</div>');
}
document.getElementById('nextbtn').addEventListener('click', e=>{
  e.stopPropagation(); const open = !nb.classList.contains('open');
  if (open) { drawNext(); document.getElementById('roadbox').classList.remove('open'); }
  nb.classList.toggle('open', open);
});
nb.addEventListener('click', e=>{
  const t = e.target.closest('[data-ntab]');
  if (t) { e.stopPropagation(); nextTab = t.dataset.ntab; drawNext(); return; }
  if (e.target.closest('#nclose')) { e.stopPropagation(); nb.classList.remove('open'); }
});

// ---- critical path toggle and roadmap list (only where the record has tasks)
const critchk = document.getElementById('critchk');
function setCrit(on){ document.body.classList.toggle('showcrit', on); critchk.checked = on;
  try { localStorage.setItem('rp-crit', on ? '1' : '0'); } catch(_){} }
let critSaved = '1'; try { critSaved = localStorage.getItem('rp-crit') ?? '1'; } catch(_){}
setCrit(!!CP.tasks && critSaved !== '0');
critchk.addEventListener('change', ()=>setCrit(critchk.checked));
const rb = document.getElementById('roadbox');
(function roadmap(){
  const tasks = nodes.filter(n=>n.prefix==='TASK' && !n.ext)
    .sort((a,b)=>(a.state==='done')-(b.state==='done') || a.cpm.es-b.cpm.es || a.cpm.slack-b.cpm.slack || a.num-b.num);
  if (!tasks.length) return;
  for (const id of ['critlegend','critlabel','roadbtn']) document.getElementById(id).hidden = false;
  const end = Math.max(CP.end, 1);
  const rows = tasks.map(n=>{
    const c = n.cpm, live = n.state==='pending';
    const bar = live ? (n.est!=null
      ? `<div class="bar" title="day ${fmtD(c.es)} to ${fmtD(c.ef)}"><span style="left:${c.es/end*100}%;width:${Math.max(n.est/end*100,1.5)}%"></span></div>`
      : `<div class="bar" title="no estimate"><i style="left:${c.es/end*100}%;width:6%"></i></div>`) : '';
    return `<tr data-goto="${n.id}" class="${c.crit?'crit':''} ${n.state}">
      <td><b>${n.id}</b></td><td>${esc(n.title)}</td><td>${esc(n.owner||'')}</td>
      <td class="num">${n.est!=null ? fmtD(n.est)+' d' : '?'}</td>
      <td class="num">${live ? 'day '+fmtD(c.es) : ''}</td>
      <td class="num">${live ? (c.crit ? '<b style="color:var(--crit)">critical</b>' : fmtD(c.slack)+' d') : ''}</td>
      <td>${esc(n.label)}</td><td>${bar}</td></tr>`;
  }).join('');
  rb.innerHTML = `<button class="close" id="rclose">✕</button><h3>Roadmap</h3>
    <div class="muted">${CP.open} open task${CP.open===1?'':'s'} · critical path ${fmtD(CP.end)} working days if independent tasks run in parallel · ${fmtD(CP.effort)} days of effort in all${CP.unestimated.length ? ' · no estimate yet: '+CP.unestimated.join(', ') : ''}. Click a row to open its card.</div>
    <table><thead><tr><th>ID</th><th>Task</th><th>Owner</th><th>Est.</th><th>Start</th><th>Slack</th><th>Status</th><th>Schedule</th></tr></thead><tbody>${rows}</tbody></table>`;
  document.getElementById('roadbtn').onclick = e=>{ e.stopPropagation(); document.getElementById('statusbox').classList.remove('open'); nb.classList.remove('open'); rb.classList.toggle('open'); };
  document.getElementById('rclose').onclick = ()=>rb.classList.remove('open');
})();

// ---- status box and theme
const sb = document.getElementById('statusbox');
sb.innerHTML = '<button class="close" id="sclose">✕</button>' + (DATA.status || '<p>No status section in README.md.</p>');
document.getElementById('statusbtn').onclick = ()=>{ rb.classList.remove('open'); sb.classList.toggle('open'); };
document.getElementById('sclose').onclick = ()=>sb.classList.remove('open');
function setMode(mode){
  if (mode === 'light' || mode === 'dark') root.dataset.theme = mode; else { delete root.dataset.theme; mode = 'system'; }
  document.querySelectorAll('#theme button').forEach(b=>b.classList.toggle('on', b.dataset.mode===mode));
  try { localStorage.setItem('rp-theme', mode); } catch(_){}
}
let savedMode = 'system';
try { savedMode = localStorage.getItem('rp-theme') || 'system'; } catch(_){}
setMode(savedMode);
document.querySelectorAll('#theme button').forEach(b=>b.addEventListener('click', ()=>setMode(b.dataset.mode)));
const hdr = document.querySelector('header');
function setH(){ root.style.setProperty('--hdr', hdr.offsetHeight+'px'); }
addEventListener('resize', setH);

// ---- start: restore focus and selection from the address
(function init(){
  const h = location.hash.slice(1);
  let card = null;
  if (byId.has(h)) card = h;   // older links: #ID
  else {
    const p = new URLSearchParams(h);
    focusIds = (p.get('focus')||'').split(',').filter(id=>byId.has(id));
    actionableOnly = p.get('only') === 'actionable'; unsettledOnly = p.get('only') === 'unsettled';
    card = p.get('card');
  }
  render();
  if (card && byId.has(card)) select(card, true);
})();
</script>
</body>
</html>
"""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--docs", type=Path, default=None,
                        help="docs folder (default: every record in docs/records.json)")
    parser.add_argument("--out", type=Path, default=None,
                        help="output HTML file (default: the record's dashboard in docs/records.json)")
    parser.add_argument("--title", default=None, help="page title (default: '<README heading> Map')")
    parser.add_argument("--tz", default=None, help="IANA time zone for the build stamp, e.g. Europe/London")
    args = parser.parse_args(argv)
    if args.docs:
        record, _ = records.find(args.docs)
        return build(record.docs, args.out or record.dashboard, args.title, args.tz)
    if args.out or args.title:
        parser.error("--out and --title need --docs")
    return max((build(r.docs, r.dashboard, None, args.tz) for r in records.load()), default=0)

if __name__ == "__main__":
    sys.exit(main())
