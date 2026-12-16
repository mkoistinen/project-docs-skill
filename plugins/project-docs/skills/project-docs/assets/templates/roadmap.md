# Roadmap

The work to reach the goals, as tasks with dependencies and effort estimates. `dashboard.html` draws every task as a card beside the rest of the record, computes the critical path from the estimates, and lists the tasks in schedule order under its **Roadmap** button. `python {{DOCS}}/next_task.py` says what to do next.

- **Estimate** is working days of effort, counting only the task itself. Waiting time outside anyone's control, such as an approval from a third party, is noted in the body, not counted.
- **Depends on** lists what must be finished or decided first: earlier tasks, and the open items and proposed decisions that block it. An open item has no estimate, so it adds no days, but while it is unresolved on the critical path it is drawn as critical: it is a decision the schedule is waiting on.
- **Critical path:** the chain of unfinished work with no slack. Any day lost on it delays the last goal. It assumes independent tasks can run in parallel; the dashboard also shows total effort, the sum if one person does everything in turn.
- **Status:** To do, In progress, Blocked (say on what), Done, Dropped, Backlogged. A Done task keeps its entry, with the date. A Backlogged task is kept for later and is off the critical path.
- **Owner:** who moves it. The dashboard's Next up list has a tab for each owner named first.
- **Why, Change, Measured by** (recommended): the finding or goal the task answers, what will be built or changed, and the checks that say it is done, lettered so they can be ticked off one by one.
- Goals list the tasks that deliver them in their own `Depends on` lines, so each goal's card shows how many of its inputs are settled.

<!-- Entry format:
<a id="TASK-001"></a>
### TASK-001

**Imperative title of the task**

- **Depends on:** links to the tasks, open items and decisions that must come first (drives the dashboard's arrows and the critical path).
- **Status:** To do · **Estimate:** 0.5 days · **Owner:** Claude
- **Due:** YYYY-MM-DD · why (optional; the dashboard flags it as it gets close)
- **Why:** the finding or goal it answers.
- **Change:** what will be built or changed.
- **Measured by:** (a) a check; (b) another check.
-->
