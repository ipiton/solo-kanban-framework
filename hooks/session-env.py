#!/usr/bin/env python3
"""SessionStart: carry plugin userConfig into the Bash tool's environment.

Claude Code exports `CLAUDE_PLUGIN_OPTION_<KEY>` to plugin hooks, not to Bash tool commands,
so `sk-*` run from a skill would silently fall back to the defaults. A SessionStart hook may
append `export` lines to `$CLAUDE_ENV_FILE`; Claude Code sources that file before every Bash
command. Only options the user actually set are exported, so the defaults stay in one place
(`bin/lib/sk_config.py`).
"""

import os
import shlex
import sys

KEYS = ("PLANNING_DIR", "INTEGRATION_BRANCH", "MAIN_BRANCH_EXTRA_PATHS", "TASKS_DIR")


def main() -> int:
    env_file = os.environ.get("CLAUDE_ENV_FILE")
    if not env_file:
        return 0  # not a session that supports env propagation: nothing to do
    lines = []
    for key in KEYS:
        val = os.environ.get(f"CLAUDE_PLUGIN_OPTION_{key}", "")
        if val:
            lines.append(f"export SOLO_KANBAN_{key}={shlex.quote(val)}\n")
    if lines:
        with open(env_file, "a", encoding="utf-8") as fh:
            fh.writelines(lines)
    return 0


if __name__ == "__main__":
    sys.exit(main())
