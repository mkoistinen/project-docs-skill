"""The registry of project records (docs/records.json), shared by every script
in this folder: check_docs.py, link_symbols.py, build_dashboard.py,
next_task.py and next_id.py.

Most projects have one record and no registry: the folder these scripts sit in
is the record, with bare IDs (DEC-007, OPEN-012). A project can add
sub-project records, each in its own folder with a namespace in front of the
same base prefixes (PAY-DEC-001, PAY-OPEN-001), by listing them all in
docs/records.json::

    {"records": [
      {"docs": "docs", "namespace": "", "label": "Main", "dashboard": "dashboard.html"},
      {"docs": "docs/payments", "namespace": "PAY-", "label": "Payments",
       "dashboard": "payments-dashboard.html"}
    ]}

Each record checks its own numbering and has its own dashboard, but may cite
and depend on any other record's entries, which appear on its dashboard as
external cards.

Why a namespace rather than new prefixes: the base prefix still says what kind
of entry it is, so the dashboard's typing and coloring need no per-record
table. Why the lookbehind in `id_pattern`: without it, a pattern for DEC-001
matches the tail of PAY-DEC-001, and the main record would read every
payments citation as one of its own decisions.

Two optional registry keys adapt the prefixes for a record that predates this
skill: `"aliases": {"D": "DEC"}` reads D-NNN as a second decision prefix, so
old IDs keep working, and `"prefixes": [...]` replaces the base list.

Stdlib only, like the scripts that use it.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_PREFIXES = ("GOAL", "REQ", "Q", "CON", "DEC", "EXP", "FND", "OPEN")
# TASK- entries live in a record's roadmap.md: work with a status, an estimate
# and an owner, which the dashboard schedules and next_task.py ranks. Only a
# record that has a roadmap.md reads TASK- as one of its prefixes, so a record
# without one can mention another project's TASK-013 without the checker
# reading it as an undefined entry.
TASK_PREFIX = "TASK"


def _root() -> Path:
    """The project folder: the nearest folder at or above this one holding
    `.git`, else the parent of this folder."""
    for d in (HERE, *HERE.parents):
        if (d / ".git").exists():
            return d
    return HERE.parent


ROOT = _root()
REGISTRY = ROOT / "docs" / "records.json"


def _registry() -> dict:
    return json.loads(REGISTRY.read_text(encoding="utf-8")) if REGISTRY.exists() else {}


# A prefix read as another type, e.g. {"D": "DEC"} for a record whose decisions
# kept D-NNN IDs from before it adopted this skill.
ALIASES: dict[str, str] = dict(_registry().get("aliases", {}))
_BASE = tuple(_registry().get("prefixes", DEFAULT_PREFIXES))
BASE_PREFIXES: tuple[str, ...] = _BASE + tuple(a for a in ALIASES if a not in _BASE)


def entry_type(prefix: str) -> str:
    """The type a base prefix stands for: `D` -> `DEC` under the alias above."""
    return ALIASES.get(prefix, prefix)


@dataclass(frozen=True)
class Record:
    docs: Path          # absolute
    namespace: str      # "" or e.g. "PAY-"
    label: str
    dashboard: Path     # absolute

    @property
    def has_roadmap(self) -> bool:
        return (self.docs / "roadmap.md").exists()

    def prefixes(self, base: tuple[str, ...] = BASE_PREFIXES) -> tuple[str, ...]:
        """This record's base prefixes: `base`, plus TASK when it keeps a roadmap.md."""
        return (*base, TASK_PREFIX) if self.has_roadmap and TASK_PREFIX not in base else tuple(base)

    def id_pattern(self, prefixes: tuple[str, ...] = BASE_PREFIXES) -> str:
        """Regex source (no groups) for this record's IDs.

        The lookbehind refuses a match preceded by a word character or a
        hyphen, so the main record's `DEC-001` never matches inside `PAY-DEC-001`.
        """
        prefixes = self.prefixes(prefixes)
        alts = "|".join(map(re.escape, prefixes))
        return rf"(?<![\w-]){re.escape(self.namespace)}(?:{alts})-\d{{3}}\b"

    def base_prefix(self, entry_id: str) -> str:
        """`PAY-DEC-004` -> `DEC`; `OPEN-025` -> `OPEN`."""
        return entry_id[len(self.namespace):].split("-")[0]


def load() -> list[Record]:
    raw = _registry().get("records")
    if not raw:
        return [Record(HERE, "", "Main", ROOT / "dashboard.html")]
    return [Record((ROOT / r["docs"]).resolve(), r.get("namespace", ""), r.get("label", r["docs"]),
                   (ROOT / r["dashboard"]).resolve()) for r in raw]


def find(docs: Path) -> tuple[Record, list[Record]]:
    """The record at `docs`, and every other record (its peers).

    A folder not in the registry is treated as a standalone record with no
    namespace and no peers, which is how the scripts behave in a project with one record.
    """
    docs = docs.resolve()
    records = load()
    for r in records:
        if r.docs == docs:
            return r, [p for p in records if p.docs != docs]
    return Record(docs, "", docs.name, ROOT / "dashboard.html"), []
