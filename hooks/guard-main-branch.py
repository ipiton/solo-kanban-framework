#!/usr/bin/env python3
"""PreToolUse hook: forbids Edit/Write on the integration branch, except planning files.

WHY THE CARVE-OUT. The method keeps planning on the integration branch ("planning lives on
main"): a task claim (Queue -> WIP in NEXT.md) must land there BEFORE the task branch is
created, otherwise parallel sessions never see it. A hook that blocks every edit on the
integration branch makes that step physically impossible. Class of defect: a gate stricter
than the declared rule; the mismatch only shows up at execution time.

ALLOWED (everything else on the integration branch is blocked):
  - the whole planning dir (userConfig `planning_dir`);
  - the task archive `<tasks_dir>/archive/`;
  - extra prefixes from userConfig `main_branch_extra_paths` (comma list, repo-relative).
    An entry `p` allows the path `p` itself and anything below `p/`; it never allows a
    sibling that merely shares a prefix (`VERSION` does not allow `VERSION.md`);
  - project layer `.claude/solo-kanban/config.json` of the target's tree:
    `main_branch.extra_dirs` (same semantics as the prefixes above, merged with them) and
    `main_branch.extra_files` (EXACT path only: `VERSION` allows neither `VERSION/x` nor
    `sub/VERSION`). A rejected config (error) contributes nothing and the block message
    names the reason: a broken config never widens what is allowed. In `--staged` the
    config is read from `HEAD:`, not from disk, so an uncommitted edit of the file through
    Bash does not weaken the pre-commit check.

BOUNDARY = a directory, not a list of file names. A list drifts between sources; a directory
is one fact. Whitelist, not blacklist. Put only markdown registries and data into allowed
directories: whatever is placed there becomes editable on the integration branch.

JURISDICTION. There are TWO boundaries and they answer different questions: "inside the
repository?" and "planning or code?". The hook guards the rule "do not commit code to the
integration branch directly"; files outside git (`~/.claude/**`, scratch dirs, a neighbour
repository) are not subject to it. Outside the root -> `return 0` before the carve-out check.
Traversal back inside (`<planning>/../../src/main.go`) is still caught: `realpath` returns a
path INSIDE the root and the second boundary decides.

THE SUBJECT OF THE DECISION IS THE TARGET FILE'S TREE. The branch and the root come from the
worktree that owns the file being edited, NOT from the process cwd: a session running in a
worktree on a feature branch may edit a file in the main tree, and that must be judged by the
main tree's branch. Jurisdiction is anchored to the repository of the SESSION (payload `cwd`,
else $CLAUDE_PROJECT_DIR, else the process cwd): a target in the same repository (same
`--git-common-dir`, any worktree) is ours; a target in another repository is `foreign`.
Three git "failures" arrive as the SAME `fatal` - "outside a repository", "foreign
repository" and "git did not answer". They must be told apart: merging the first two with the
third would block edits to `~/.claude/**` and neighbour repositories.

FAIL-LOUD ON BOTH AXES:
  - the path from the hook input could not be parsed and we are on the integration branch -> block;
  - git did not answer and the branch is unknown -> block.

TIME BUDGET IS A FAILURE AXIS, NOT TUNING. A hook that exceeds its `timeout` in hooks.json is
killed by the harness and the action is ALLOWED (silently switching the gate off). Invariant:
    MAX_GIT_CALLS * GIT_TIMEOUT_SECONDS  <  hook timeout in hooks.json
HOOK_TIMEOUT_SECONDS below is the value hooks.json must use (or more); the tests check both.

INPUT: hook JSON on stdin (`tool_input.file_path`, optional `cwd`). OUTPUT: exit 2 + stderr
on a block, exit 0 otherwise. Environment: SOLO_KANBAN_PLANNING_DIR / _INTEGRATION_BRANCH /
_MAIN_BRANCH_EXTRA_PATHS / _TASKS_DIR (or the CLAUDE_PLUGIN_OPTION_* equivalents), see
bin/lib/sk_config.py.
`--staged` mode (for a git pre-commit hook; stdin is not read): exit 0 clean / 1 violation /
3 verdict not reached.

The decision is split in two layers and the tests hit both:
  - `decide()` - pure, "planning or code" with the branch and the root already known;
  - `resolve_target_tree()` + `main()` - "whose tree and which branch is it on".
Cases against `decide()` alone are not enough (the branch arrives as a PARAMETER there and the
gate can be fully disabled while they stay green), so the tests also run the whole script.
"""
from __future__ import annotations  # `str | None` annotations on Python < 3.10

import json
import os
import subprocess
import sys
from pathlib import Path

GIT_TIMEOUT_SECONDS = 1
MAX_GIT_CALLS = 3
HOOK_TIMEOUT_SECONDS = 5  # value (or more) to use as "timeout" for this hook in hooks.json


def _cfg():
    """Import sk_config lazily: an import failure must surface as a named fail-closed exit."""
    lib = str(Path(__file__).resolve().parents[1] / "bin" / "lib")
    if lib not in sys.path:
        sys.path.insert(0, lib)
    import sk_config  # noqa: PLC0415
    return sk_config


def _block_msg(branch: str, planning: str, archive: str, extras: list[str], pc=None) -> str:
    lines = [
        f"BLOCKED: cannot edit {branch} directly - create a feature branch.",
        "Exceptions (edits allowed on the integration branch):",
        f"            {planning}/** (planning lives on the integration branch)",
        f"            {archive}/** (task archive: not an execution path, content was reviewed)",
    ]
    lines += [f"            {p} (main_branch_extra_paths)" for p in extras]
    if pc is not None and pc.error is None:
        lines += [f"            {p} (config.json extra_dirs)" for p in pc.extra_dirs]
        lines += [f"            {p} (config.json extra_files, exact path)" for p in pc.extra_files]
    if pc is not None and pc.error is not None:
        lines.append(f"config error: {pc.path}: {pc.error} (its extensions are NOT applied)")
    return "\n".join(lines) + "\n"


def decide(branch: str, root: str, file_path: str, pc=None) -> tuple[int, str]:
    """Pure hook decision. Returns (exit_code, message for stderr).

    `pc` - the project config (`sk_config.ProjectConfig`); None => read it from the tree's
    `.claude/solo-kanban/config.json` (a file read, no git call: the time budget is unchanged).
    """
    cfg = _cfg()
    integration = cfg.integration_branch()
    if branch != integration:
        return 0, ""

    if not file_path:
        return 2, (
            f"BLOCKED: editing {integration} but the file path could not be parsed from the hook input.\n"
            "Default is refusal - letting an edit through blindly is worse than a false block.\n"
        )

    root_real = os.path.realpath(root)
    root_path = Path(root_real)
    target = os.path.realpath(os.path.join(root_real, file_path))

    # Jurisdiction boundary: paths outside the root are not ours (they cannot be committed here).
    # A trailing separator is mandatory below: without it `docs/planning-archive/x.md` would
    # pass as a prefix neighbour.
    if not target.startswith(root_real + os.sep):
        return 0, ""

    planning = os.path.realpath(str(cfg.planning_dir(root_path)))
    archive = os.path.realpath(os.path.join(str(cfg.tasks_dir(root_path)), "archive"))
    extras = cfg.main_extra_paths()
    if pc is None:
        pc = cfg.load_project_config(root_real)
    # A rejected config contributes nothing (its lists are empty by construction).
    file_dirs = pc.extra_dirs if pc.error is None else []
    file_exact = pc.extra_files if pc.error is None else []

    allowed_dirs = [planning, archive]
    allowed_dirs += [os.path.realpath(os.path.join(root_real, p)) for p in extras + file_dirs]
    for base in allowed_dirs:
        # Equality OR a path below it: never a sibling that only shares a name prefix.
        if target == base or target.startswith(base + os.sep):
            return 0, ""
    for f in file_exact:
        # Exact file: equality only. `VERSION` is not a directory prefix here.
        if target == os.path.realpath(os.path.join(root_real, f)):
            return 0, ""

    rel = lambda p: os.path.relpath(p, root_real).replace(os.sep, "/")  # noqa: E731
    return 2, _block_msg(integration, rel(planning), rel(archive), extras, pc) + (
        f"Requested: {file_path}\n"
    )


def _nearest_existing_dir(target: str) -> str:
    """Nearest existing ancestor directory of a path.

    `git -C <missing dir>` answers `fatal`, and a plain `Write` of a new file into a new
    folder brings exactly such a path. Without climbing it would read as "git did not answer".
    """
    probe = os.path.dirname(target)
    while probe and probe != os.sep and not os.path.isdir(probe):
        probe = os.path.dirname(probe)
    return probe or os.sep


def _git_outcome(*args: str) -> tuple[int, str, str] | None:
    """(return code, stdout, stderr), or None if the process did NOT START or hung.

    Separate from `_git` because "git said: not a repository" and "git could not answer" must
    be told apart by the error text, not by a non-zero code (see `resolve_target_tree`).
    """
    try:
        res = subprocess.run(
            ["git", *args], capture_output=True, text=True, timeout=GIT_TIMEOUT_SECONDS, check=False
        )
    except Exception:  # noqa: BLE001 - "any failure" is exactly the subject
        return None
    return res.returncode, res.stdout.strip(), res.stderr.strip()


def _git(*args: str) -> str | None:
    """git output, or None if git did NOT ANSWER (empty string would read as "not the branch")."""
    outcome = _git_outcome(*args)
    if outcome is None or outcome[0] != 0:
        return None
    return outcome[1]


def resolve_target_tree(target: str, session_dir: str) -> tuple[str, str | None, str | None]:
    """Tree and branch of the TARGET file. Returns (verdict, branch, root).

    Four verdicts, not two:
      - `outside` - the path is outside any git repository -> not the hook's jurisdiction;
      - `foreign` - the path is in ANOTHER repository (even on its own integration branch);
      - `unknown` - git did not answer -> fail closed;
      - `ok`      - our tree, branch known.
    The jurisdiction anchor is the repository of the SESSION (`session_dir`).
    """
    anchor_probe = _nearest_existing_dir(os.path.join(session_dir, "x"))
    anchor_out = _git_outcome(
        "-C", anchor_probe, "rev-parse", "--path-format=absolute", "--git-common-dir"
    )
    if anchor_out is None:
        return "unknown", None, None
    if anchor_out[0] != 0:
        # The session itself is not in a repository (verbatim git answer) -> nothing to guard.
        if "not a git repository" in anchor_out[2].lower():
            return "outside", None, None
        return "unknown", None, None
    anchor = anchor_out[1]

    probe = _nearest_existing_dir(target)
    # The form without `--abbrev-ref HEAD` is deliberate: it fails (rc=128) in a repository
    # without commits.
    outcome = _git_outcome(
        "-C", probe, "rev-parse", "--path-format=absolute", "--show-toplevel", "--git-common-dir"
    )
    if outcome is None:
        return "unknown", None, None
    code, info, err = outcome
    if code != 0:
        # Whitelist, not blacklist: `outside` ONLY on git's verbatim "not a repository".
        # Permission denied inside the tree, a broken index, contention - all unknown -> fail closed.
        if "not a git repository" in err.lower():
            return "outside", None, None
        return "unknown", None, None
    lines = info.splitlines()
    if len(lines) != 2:
        return "unknown", None, None

    root, common = lines
    if os.path.realpath(common) != os.path.realpath(anchor):
        return "foreign", None, None

    branch = _git("-C", probe, "branch", "--show-current")
    if branch is None:
        return "unknown", None, None
    return "ok", branch, root


def in_merge_state() -> bool:
    """Is a merge / cherry-pick / revert in progress in the commit's tree.

    Staged != authored: during these operations the index carries someone else's work, and the
    rule "do not commit code to the integration branch DIRECTLY" does not apply to them.
    """
    for ref in ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD"):
        try:
            res = subprocess.run(["git", "rev-parse", "-q", "--verify", ref],
                                 capture_output=True, text=True)
        except OSError:
            return False
        if res.returncode == 0:
            return True
    return False


def staged_mode() -> int:
    """`--staged` mode: same contract, the carrier is git (pre-commit) instead of the edit tool.

    The Edit|Write matcher does not fire for `sed`/heredoc edits through Bash; a pre-commit
    hook is the exact carrier of the rule. Same decision, only the input adapter differs:
    the branch of the commit's tree plus the staged path list, then the same `decide()`.
    Codes: 0 clean / 1 violation / 3 verdict not reached (decide()'s 2 is translated to 1).
    """
    def git(*args):
        try:
            res = subprocess.run(["git", *args], capture_output=True, text=True)
        except OSError as exc:
            sys.stderr.write(f"VERDICT NOT REACHED: git did not start: {exc}\n")
            return None
        if res.returncode != 0:
            sys.stderr.write(f"VERDICT NOT REACHED: git {' '.join(args)} -> "
                             f"{res.returncode}: {res.stderr.strip()}\n")
            return None
        return res.stdout

    top = git("rev-parse", "--show-toplevel")
    if top is None:
        return 3
    repo_root = top.strip()

    if in_merge_state():
        return 0

    # `symbolic-ref --short HEAD`, NOT `rev-parse --abbrev-ref HEAD`: the latter gives rc=128
    # in a repository without commits.
    try:
        res = subprocess.run(["git", "symbolic-ref", "--short", "HEAD"],
                             capture_output=True, text=True)
    except OSError as exc:
        sys.stderr.write(f"VERDICT NOT REACHED: git did not start: {exc}\n")
        return 3
    if res.returncode != 0:
        # A non-zero code is NOT "detached HEAD": broken refs give the same 128. Whitelist the
        # verbatim git text for a real detached HEAD.
        err = (res.stderr or "").lower()
        if "not a symbolic ref" in err or "ref head is not a symbolic ref" in err:
            return 0  # real detached HEAD: no branch name => not the integration branch
        sys.stderr.write(
            "VERDICT NOT REACHED: git symbolic-ref could not name the branch "
            f"(code {res.returncode}): {res.stderr.strip()}\n"
            "This is NOT a detached HEAD - the repository is readable but the ref is not.\n"
        )
        return 3
    branch = res.stdout.strip()
    if branch != _cfg().integration_branch():
        return 0

    out = git("-C", repo_root, "diff", "--cached", "--name-only", "-z", "--diff-filter=ACMR")
    if out is None:
        return 3

    # The project config comes from the COMMITTED tree, not from disk: an uncommitted edit
    # of config.json (e.g. through Bash, where the Edit hook does not fire) must not widen
    # what this commit may contain. Missing in HEAD (or no HEAD yet) => no extensions.
    cfg = _cfg()
    pc = cfg.ProjectConfig(path=f"HEAD:{cfg.PROJECT_CONFIG_REL}")
    try:
        shown = subprocess.run(["git", "-C", repo_root, "show", f"HEAD:{cfg.PROJECT_CONFIG_REL}"],
                               capture_output=True)
    except OSError as exc:
        sys.stderr.write(f"VERDICT NOT REACHED: git did not start: {exc}\n")
        return 3
    if shown.returncode == 0:
        try:
            text = shown.stdout.decode("utf-8")
        except UnicodeDecodeError:
            pc = cfg.ProjectConfig(error="not valid UTF-8", path=pc.path)
        else:
            if len(shown.stdout) > cfg.CONFIG_READ_LIMIT:
                pc = cfg.ProjectConfig(error=f"larger than {cfg.CONFIG_READ_LIMIT} bytes",
                                       path=pc.path)
            else:
                pc = cfg.parse_project_config(text, pc.path)
    for w in pc.warnings:
        sys.stderr.write(f"guard-main-branch: {pc.path}: {w}\n")

    violations = 0
    for rel in (p for p in out.split("\0") if p):
        code, message = decide(branch, repo_root, rel, pc)
        if code != 0:
            violations += 1
            if message:
                sys.stderr.write(message)
    return 1 if violations else 0


def main() -> int:
    # The mode is parsed BEFORE reading stdin and by hand, without argparse: in `--staged`
    # stdin is empty, and argparse exits with 2 on an unknown flag - the code that means
    # "block the edit" for a Claude hook.
    args = sys.argv[1:]
    if args:
        if args == ["--staged"]:
            return staged_mode()
        sys.stderr.write(
            f"VERDICT NOT REACHED: unknown arguments {args!r}; only --staged is supported\n"
        )
        return 3

    try:
        payload = json.load(sys.stdin)
    except Exception:  # noqa: BLE001
        payload = {}
    if not isinstance(payload, dict):
        payload = {}
    tool_input = payload.get("tool_input")
    file_path = tool_input.get("file_path", "") if isinstance(tool_input, dict) else ""
    integration = _cfg().integration_branch()

    # Session directory: the harness `cwd`, else the project dir, else the process cwd.
    session_dir = payload.get("cwd") or os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()

    if not file_path:
        # No subject: the tree cannot be determined; the session's tree is the only known one.
        branch = _git("-C", session_dir, "branch", "--show-current")
        if branch is None:
            sys.stderr.write(
                "BLOCKED: could not determine the current branch (git did not answer).\n"
                "Default is refusal - editing blindly is worse than a false block.\n"
            )
            return 2
        if branch != integration:
            return 0
        code, message = decide(integration, os.sep, "")
        sys.stderr.write(message)
        return code

    # A relative path is the only case where the base comes from the session dir.
    target = os.path.realpath(
        file_path if os.path.isabs(file_path) else os.path.join(session_dir, file_path)
    )

    verdict, branch, root = resolve_target_tree(target, session_dir)
    if verdict in ("outside", "foreign"):
        return 0
    if verdict == "unknown":
        sys.stderr.write(
            "BLOCKED: could not determine the branch of the tree that owns the file "
            "(git did not answer).\nDefault is refusal - editing blindly is worse than a false block.\n"
        )
        return 2
    if branch != integration:
        return 0

    code, message = decide(branch, root, target)
    if message:
        # Tree and branch are printed on purpose: diagnostics must not drift back to the cwd.
        sys.stderr.write(message + f"Tree: {root} (branch {branch})\n")
    return code


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001 - "any failure" is exactly the subject
        # A crash of the guard must not read as a verdict. Codes differ by mode: a Claude hook
        # blocks ONLY on exit 2, the `--staged` contract wants "verdict not reached" = 3.
        staged = sys.argv[1:2] == ["--staged"]
        sys.stderr.write(
            f"{'VERDICT NOT REACHED' if staged else 'BLOCKED'}: "
            f"guard-main-branch.py crashed - default is refusal.\n"
            f"Error: {type(exc).__name__}: {exc}\n"
        )
        sys.exit(3 if staged else 2)
