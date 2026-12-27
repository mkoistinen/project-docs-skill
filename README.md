# project-docs

A skill that gives Claude an **ID-based project record**: a small set of interlinked Markdown files in `docs/` that capture why a project is the way it is. The record covers what the project is trying to achieve, what was decided and why, what was tried and what happened, what was learned, and what is still open.

Every entry has a permanent ID (`GOAL-001`, `DEC-007`, `EXP-003`, `FND-012`, `OPEN-004`, `TASK-009`, …), so people, commits and code comments can cite it, and the record outlives any single chat session. A standing rule in `CLAUDE.md` tells Claude to keep the record current as it works.

![Dependency-graph dashboard for a small demo project: tasks with the critical path outlined, a due date, and the Roadmap list open](images/dashboard-demo.png)

## What it includes

- **Typed files with permanent IDs:**

  | File | Prefixes |
  | --- | --- |
  | `goals.md` | `GOAL-`, `REQ-`, `Q-` |
  | `concepts.md` | `CON-` |
  | `decisions.md` | `DEC-` |
  | `experiments.md` | `EXP-` |
  | `findings.md` | `FND-` |
  | `open-items.md` | `OPEN-` |
  | `roadmap.md` | `TASK-` |

  The folder also has a `README.md` with Status and History, and an optional Mermaid `dataflow.md`. Entries are superseded, never silently rewritten.
- **`check_docs.py`**, a stdlib-only consistency checker. It reports duplicate IDs, numbering gaps, headings that aren't the bare ID, citations of undefined IDs, broken links or anchors, entries that serve no goal, and goals with no `Done when`.
- **Goals at the center.** Every entry is a goal or leads to one through its `Depends on` chain, and every goal says what success is in a `- **Done when:**` line. Broad goals split into sub-goals small enough to finish; a reached goal is marked `Status: Achieved`. The point is focus: nothing in the record serves no goal.
- **A roadmap of tasks.** Work toward the goals is `TASK-` entries in `roadmap.md`, each with a status, an estimate in working days and an owner, depending on the tasks, open items and proposed decisions in its way. The dashboard computes the critical path through them, and **`next_task.py`** names the next task on it, or what blocks it.
- **`next_id.py`**, which reserves each new ID before it is written, in a file every git worktree shares, so parallel sessions never take the same number. The checker reports an ID that was never reserved.
- **Sub-project records.** `docs/records.json` can list several records, each with its own folder, namespace (`SEO-TASK-012`), roadmap and dashboard, citing and depending on each other's entries.
- **`link_symbols.py`**, which links every use of a symbol defined in `concepts.md` back to its definition.
- **`build_dashboard.py`**, which turns the record into a self-contained, offline `dashboard.html`:
  - Each entry is a card, placed left to right by dependency depth (foundations on the left, goals on the right), and colored by status.
  - Cards are joined by orthogonal arrows drawn from each entry's `- **Depends on:**` line. Arrows from the same card share a path until they diverge, paths favor the middle of each gap, and crossings get small hops.
  - Hovering a card highlights its lineage, and hovering a line highlights and labels that connection. Clicking one opens a side panel with the full entry and its dependencies.
  - **Focus mode** shows just one or more cards, everything they depend on, and their direct users. Click ◎ on a card, or Shift-click ◎ on several to pick them and then focus on all of them. The focus is kept in the URL.
  - **Focus on…** lists the goals in the header, sub-goals indented under their parents, so focusing on a goal is one choice.
  - **Critical path and Roadmap.** On a record with tasks, the cards and arrows with no slack are outlined, each task shows its slack, and a Roadmap list gives every task in schedule order.
  - **Next up** ranks the leaf tasks, the ones nothing open is waiting on, by how close finishing each brings its nearest goal, with the reason on every row. It follows the focus, and splits by each task's owner.
  - A **copy button** beside every ID, for citing an entry.
  - **Show** filters the cards, in the full map or inside a focus: **Unsettled only** hides every settled card, and **Actionable only** keeps just unfinished tasks, open items, proposed decisions and goals not yet reached. Arrows join across the hidden cards.
  - **Due dates.** An entry with a `- **Due:** YYYY-MM-DD · why` line shows its date on the card, tinted red within 30 days, orange within 60 and amber within 90. A "Due soon" button focuses on everything due within 90 days.
  - It has search, a status overlay, and System / Light / Dark themes.
- **Obsidian-friendly Markdown.** Each entry is an `<a id>` anchor followed by a heading that is exactly the ID, so links work on GitHub, in VS Code, in MkDocs and in Obsidian.

All scripts use only the Python standard library (3.9+). `scaffold.py` copies them into each project, so collaborators can run them without the skill.

## Install

### Claude Code (plugin marketplace)

```text
/plugin marketplace add mkoistinen/project-docs-skill
/plugin install project-docs@project-docs-skill
```

The skill is then available as `/project-docs:project-docs`, and Claude also uses it on its own when a task calls for it.

### Claude Code (plain skill)

Copy `plugins/project-docs/skills/project-docs/` to `~/.claude/skills/project-docs/` for all your projects, or to `.claude/skills/project-docs/` inside one repository.

### claude.ai

Zip the `plugins/project-docs/skills/project-docs/` folder (the zip should contain the `project-docs/` folder) and upload it as a skill in your claude.ai settings.

## Use

Ask Claude to "set up a project record", "start a decision log", or "get this project organized". Claude runs the scaffold and seeds the record from what it already knows. From then on, it records decisions, experiments, findings and open questions as they happen. After changing the docs, it runs the checker and rebuilds the dashboard.

To do it by hand:

```bash
python3 plugins/project-docs/skills/project-docs/scripts/scaffold.py /path/to/project --project "My Project"
cd /path/to/project
python3 docs/check_docs.py
python3 docs/build_dashboard.py        # writes dashboard.html; add --tz <IANA zone> for the build stamp
python3 docs/next_id.py DEC --for "Use SQLite"   # reserve the next ID before writing an entry
python3 docs/next_task.py              # the next task on the critical path, or what blocks it
```

The scaffold never overwrites existing files, so running it again on an older record only adds what's missing, such as the dashboard builder.

## Repository layout

```text
.claude-plugin/marketplace.json            marketplace catalog (one plugin)
plugins/project-docs/
  .claude-plugin/plugin.json               plugin manifest
  skills/project-docs/
    SKILL.md                               instructions Claude follows
    references/conventions.md              how to write each kind of entry
    assets/templates/                      the docs/ files the scaffold creates
    assets/claude-md-section.md            the standing rule added to CLAUDE.md
    scripts/                               scaffold, checker, symbol linker, dashboard builder,
                                           ID reservations, next task, and the records registry
images/                                    README screenshot (synthetic demo data)
```

## License

MIT. See [LICENSE](LICENSE).
