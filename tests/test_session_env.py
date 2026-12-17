"""hooks/session-env.py: userConfig reaches the Bash tool through $CLAUDE_ENV_FILE."""

import os
import subprocess
import sys
import tempfile
from pathlib import Path

HOOK = Path(__file__).resolve().parent.parent / "hooks" / "session-env.py"


def run(env_extra: dict) -> str:
    with tempfile.TemporaryDirectory() as tmp:
        env_file = Path(tmp) / "env.sh"
        env_file.write_text("")
        env = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE_PLUGIN_OPTION_")}
        env.update({"CLAUDE_ENV_FILE": str(env_file), **env_extra})
        res = subprocess.run([sys.executable, str(HOOK)], env=env, capture_output=True, text=True)
        assert res.returncode == 0, res.stderr
        return env_file.read_text()


def test_set_option_is_exported_quoted():
    """Catches: a set option not reaching Bash, or a value with spaces breaking the sourced file."""
    out = run({"CLAUDE_PLUGIN_OPTION_PLANNING_DIR": "my plan"})
    assert out == "export SOLO_KANBAN_PLANNING_DIR='my plan'\n"


def test_unset_options_export_nothing():
    """Catches: defaults duplicated into the env file instead of living in sk_config only."""
    assert run({}) == ""


def test_no_env_file_is_a_noop():
    env = {k: v for k, v in os.environ.items() if k != "CLAUDE_ENV_FILE"}
    res = subprocess.run([sys.executable, str(HOOK)], env=env, capture_output=True, text=True)
    assert res.returncode == 0
