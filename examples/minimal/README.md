# Minimal Project

A minimal project using Solo Kanban needs a few planning files and an (initially empty) catalog. The task templates ship with the plugin and are read from `${CLAUDE_PLUGIN_ROOT}/templates/task/`, so they are not copied into the project.

```text
project/
  docs/planning/NEXT.md              queue, WIP, flow rules
  docs/planning/DONE.md              closure journal of the current month
  docs/planning/DECISIONS.md         decisions of the current month
  docs/planning/entries/bugs/        one file per bug      (<SLUG>.md)
  docs/planning/entries/tech-debt/   one file per debt item
  docs/planning/entries/backlog/     one file per idea
  docs/planning/entries/epics/       one file per epic
  tasks/                             active workspaces: tasks/<slug>/
  tasks/archive/                     closed workspaces
```

Setup:

1. Install the plugin and run `/solo-kanban:start-task` — it creates the planning files from `templates/planning/` if they are missing (or copy them yourself).
2. Optional: run `sk-install-git-hooks` once per clone to validate the catalog, record forks, and closure lines on commit.
3. File a first entry (copy one from `templates/entries/` into `entries/<kind>/<SLUG>.md`), add it to the `NEXT.md` Queue, and run `/solo-kanban:start-task <slug>`. Keep all task work in `tasks/<slug>/` until it is archived.

The planning directory, tasks directory, and integration branch are plugin options (`planning_dir`, `tasks_dir`, `integration_branch`); the defaults are `docs/planning`, `tasks`, `main`.
