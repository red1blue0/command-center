# Sprint tracking

The implementation plan is `plan/sprints.yml`: 25 two-week sprints for 2027, each with specific tasks and a "done when" line.

## How progress is tracked

- Each sprint is a GitHub **milestone** ("Sprint 10 · Discovery product foundation").
- Each task is an **issue** in that milestone.
- A sprint's progress is **closed tasks ÷ all tasks** in the sprint.
- Every PR says `Closes #<task>` (the PR template asks for it). Merging the PR closes the task.
- `.github/workflows/sprint-progress.yml` runs on every merged PR, recalculates every sprint, rewrites the pinned **Sprint progress** issue, and comments the new percentage on the PR.
- Tasks that aren't code (sales calls, insurance) are closed by hand; the workflow runs then too.

## Setup (once)

1. Copy `plan/`, `scripts/` and `.github/` into the repo root and merge them.
2. Create the milestones, labels and issues:
   ```
   pip install pyyaml
   export GITHUB_TOKEN=$(gh auth token)
   python3 scripts/bootstrap_plan.py --repo OWNER/REPO --dry-run   # preview
   python3 scripts/bootstrap_plan.py --repo OWNER/REPO             # create
   ```
3. Run the **Sprint progress** workflow once from the Actions tab (Run workflow). It creates the progress issue; pin it.

## Changing the plan

Add or edit sprints and tasks in `plan/sprints.yml` and re-run the bootstrap script. It only adds what's missing and never deletes or closes anything. To drop a task, close it as "not planned": it leaves the sprint's count instead of counting as done.

## Testing locally

```
TODAY=2027-06-08 python3 scripts/sprint_progress.py --mock tests/mock.json
```
