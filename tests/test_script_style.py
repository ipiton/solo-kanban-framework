"""Run script-style test files (module-level asserts, no pytest functions) as subprocesses."""
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
SCRIPT_STYLE = ["test_check_record_action.py", "test_closure_decl.py", "test_closure_decl_open.py",
                "test_dedup.py", "test_done_merge_driver.py", "test_gate.py", "test_judge_quote.py",
                "test_triage.py", "test_task_marker.py", "test_guard_review_verdict.py",
                "test_guard_main_branch.py", "test_install_git_hooks.py"]


@pytest.mark.parametrize("name", SCRIPT_STYLE)
def test_script(name):
    res = subprocess.run([sys.executable, str(HERE / name)], capture_output=True, text=True, cwd="/")
    assert res.returncode == 0, res.stdout[-2000:] + res.stderr[-2000:]
