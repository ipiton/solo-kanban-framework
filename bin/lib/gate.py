#!/usr/bin/env python3
"""Gate over triage.py: the verdict becomes an artifact, not a line in chat.

Why a wrapper and not a direct `triage.py` call: its exit code is seen only by the
same model that ran the review -- and that model decides what to do with it. The
wrapper takes the decision away from the model: the verdict is put into
`<tasks_dir>/<slug>/review-verdict.json`, where its consumer (the hook) reads it,
and the gate mirrors its own exit code.

INVARIANT W1: the artifact is written in ALL outcomes, including abnormal ones. A
silent file is indistinguishable from "not run yet" -- i.e. from fail-open exactly
where the gate exists to prevent it. So a timeout or crash of `triage.py` also
produces a file, but with `gate: blocked`.

Input: `--findings <json>` (same format as `triage.py`) + `--slug`.
Output: the artifact (schema below) + exit code.
  0 -- pass
  1 -- fix_required
  2 -- blocked (SUSPICIOUS from triage.py and any abnormal outcome)

`<tasks_dir>` comes from the plugin config (`sk_config`: env SOLO_KANBAN_TASKS_DIR /
CLAUDE_PLUGIN_OPTION_TASKS_DIR, default `tasks`) and is resolved against the root of
the tree the gate is run from.
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

SCHEMA_VERSION = 1

# `triage.py` is always a directory neighbour: the gate runs the copy it is itself
# part of. `__file__` is appropriate here, unlike for the tree root below.
TRIAGE = Path(__file__).resolve().with_name("triage.py")

# Judge quote check -- a neighbour module. An import failure does not crash the gate
# (W1): the check becomes `unavailable` => `blocked`. Any exception is caught, not
# only ImportError: a syntax error in the neighbour is the same check failure, not a
# traceback without an artifact.
try:
    import judge_quote
except Exception:  # noqa: BLE001 -- see above
    judge_quote = None

# Config is a neighbour too. If it cannot be imported the default `tasks` is used --
# the same fail-safe stance: the gate must still write an artifact.
try:
    import sk_config
except Exception:  # noqa: BLE001 -- see above
    sk_config = None


def find_repo_root(start: Path):
    """The root of the tree `start` belongs to. None -- outside git.

    The root is taken from CWD, not from the location of this file. Tying the
    artifact address to which COPY of the script was run meant that calling the
    main tree's script by absolute path from a worktree put the verdict into the
    main tree, while the consumer (the review-verdict hook) looks for it in the
    tree of the TARGET FILE and did not find it.

    The root marker is the presence of `.git`: a directory in the main tree, a
    pointer file (`gitdir: ...`) in a worktree. Keep consistent with the root logic
    of the review-verdict hook. Only the git layout is carried over; policy lists
    are not copied here -- they change with the process, and a silent divergence of
    copies has been observed.
    """
    probe = start.resolve()
    while True:
        if (probe / ".git").exists():
            return probe
        if probe.parent == probe:  # reached the filesystem root
            return None
        probe = probe.parent


def default_repo_root() -> Path:
    """Root for the artifact address: cwd, on failure -- the script location.

    The fallback keeps the old behaviour for runs outside a repository: a failed
    resolve must not turn into a missing artifact (invariant W1).
    """
    return find_repo_root(Path.cwd()) or Path(__file__).resolve().parents[2]


REPO_ROOT = default_repo_root()


def tasks_dir(root: Path) -> Path:
    """`<tasks_dir>` resolved against `root`; no subprocess, no exception (W1)."""
    try:
        if sk_config is not None:
            return sk_config.tasks_dir(root)
    except Exception:  # noqa: BLE001
        pass
    return root / "tasks"


def read_branch(root: Path):
    """Current branch name of the tree -- by reading `HEAD`, WITHOUT calling git.

    No subprocess here, on purpose. The gate has exactly one external process today
    -- `triage.py`, wrapped in a timeout. A second (`git rev-parse`) would add a
    failure class that does not exist: `git` missing from `PATH` or a hung call
    would turn EVERY run in such an environment into a permanent `blocked`. A false
    `pass` was a local incident, a false `blocked` across the whole environment
    would be total.

    Detached HEAD (HEAD holds a sha, not `ref:`) gives None -- there is no branch name.
    """
    dot_git = root / ".git"
    try:
        if dot_git.is_dir():
            head_dir = dot_git
        else:
            # worktree: `.git` is a file like `gitdir: /path/.git/worktrees/<name>`.
            pointer = dot_git.read_text(encoding="utf-8").strip()
            if not pointer.startswith("gitdir:"):
                return None
            head_dir = Path(pointer[len("gitdir:"):].strip())
            if not head_dir.is_absolute():
                head_dir = root / head_dir
        head = (head_dir / "HEAD").read_text(encoding="utf-8").strip()
    except (OSError, ValueError):
        # `ValueError`, not only `OSError`: `UnicodeDecodeError` is a ValueError
        # subclass, and broken bytes in `HEAD` would crash the process BEFORE
        # `emit()`, i.e. break invariant W1 (artifact in all outcomes).
        return None
    if not head.startswith("ref:"):
        return None
    ref = head[len("ref:"):].strip()
    prefix = "refs/heads/"
    return ref[len(prefix):] if ref.startswith(prefix) else None


DEFAULT_TIMEOUT = 120
STDERR_TAIL = 2000

# triage.py prints this line last in any run that completed.
VERDICT_MARKER = "VERDICT: "

GATE_EXIT = {"pass": 0, "fix_required": 1, "blocked": 2}


def read_fix_paths(dest: Path) -> list:
    """Paths of FIX findings from the side file of a triage.py run.

    WHY THIS IS IN THE ARTIFACT. The gate stands on the premise "FIX findings mean
    the model of the world in the code is wrong, so it is too early to write
    tests". The premise holds while the findings are about PRODUCTION code. If a FIX
    finding is about the test file itself (a test asserts a refuted predicate), it
    becomes unexecutable: its fix is an edit to the test file, which the same gate
    forbids, and that very edit is what should lift the gate. The circle is closed
    and can only be broken from inside by bypassing the hook.

    THE FILE IS READ, `triage.classify` IS NOT IMPORTED. An import executes the
    module, and in runs where triage is replaced by a stub (timeout, foreign exit)
    it crashes or hangs BEFORE the artifact is written -- breaking invariant W1.
    The side file is created by the same subprocess call that is already wrapped in
    a timeout: an unfinished run leaves no file => empty here => the gate is
    closed. Fail-closed by construction, not by enumeration of exceptions.

    The matrix still has ONE carrier: paths are computed by `triage.py` with the
    same `classify` as the rest of triage.

    Empty = "blockers unknown". The consumer must treat it as "there are some" and
    decide whether all paths are test paths with its own `is_test_path`.
    """
    try:
        payload = json.loads(dest.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        # `ValueError` covers both `json.JSONDecodeError` and `UnicodeDecodeError`.
        # The latter is reachable here too: the file is written by a subprocess, and
        # broken bytes would crash the gate before `emit()`.
        return []
    paths = payload.get("fix_paths")
    if not isinstance(paths, list):
        return []
    return [p for p in paths if isinstance(p, str)]


def verdict_line(stdout: str):
    """The VERDICT line from the triage.py report, or None if there is none."""
    for line in reversed(stdout.splitlines()):
        if line.startswith(VERDICT_MARKER):
            return line[len(VERDICT_MARKER):].strip()
    return None


def read_findings_branch(findings: Path):
    """The branch CLAIMED in the input (top-level `branch`), or None.

    Never raises on any input. Parsing happens BEFORE `emit()`, and a crash would
    break invariant W1 -- the same class that makes the gate read a file instead of
    importing `triage.classify` (see `read_fix_paths`). Unreadable or invalid JSON
    is treated as "branch not claimed": an input that triage will wrap into
    `blocked` anyway must not decide the fate of the check.
    """
    try:
        payload = json.loads(findings.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(payload, dict):
        return None
    branch = payload.get("branch")
    return branch.strip() if isinstance(branch, str) and branch.strip() else None


def check_tree(findings: Path, root: Path):
    """(check state, branch read).

    States: `match` / `mismatch` / `unverifiable` / `skipped_no_branch`.

    The check is armed by POSITIVE evidence: no claimed branch -- no check.
    Treating an empty one as `blocked` would close a good share of runs where there
    is nothing to compare. The silence is not hidden though -- it goes to
    `tree_check` and to stderr.

    What the check CATCHES: a gate run from a foreign tree (artifact and branch
    diverged). What it does NOT catch: a judge that read a foreign tree. The
    findings contract has no field derived from its reads -- `branch` is claimed by
    the orchestrator. That axis is closed by `check_quote` below (for CRITICAL/HIGH).
    """
    declared = read_findings_branch(findings)
    actual = read_branch(root)
    if declared is None:
        return "skipped_no_branch", actual
    if actual is None:
        return "unverifiable", None
    return ("match" if actual == declared else "mismatch"), actual


def read_prior_quote_check(out: Path):
    """`quote_check` of the artifact this run will overwrite; None -- there is none or it is unreadable.

    Read BEFORE `emit`: after the write the previous result is lost. Needed so that
    an input after review-fix skips the check only on top of proven quotes.
    """
    try:
        value = json.loads(out.read_text(encoding="utf-8")).get("quote_check")
    except (OSError, ValueError, AttributeError):
        return None
    return value if isinstance(value, str) else None


def check_quote(findings: Path, root: Path, prior=None):
    """(quote_check, quote_failures) -- the witness of WHAT the judge read.

    Closes the axis that `check_tree` leaves open (see its docstring): the quote of
    a line taken by the judge is compared with the file of this tree. The contract
    and states are in `judge_quote.py`.
    """
    if judge_quote is None:
        return "unavailable", []
    # The module does not raise itself, but the neighbour could have been imported
    # without `check_quotes` (a foreign version of the file): `AttributeError` here
    # happens before `emit`, i.e. without an artifact (W1).
    try:
        return judge_quote.check_quotes(findings, root, prior)
    except Exception:  # noqa: BLE001
        return "unavailable", []


def run_triage(findings: Path, timeout: int, fix_paths_dest: Path = None) -> dict:
    """Runs triage.py as a subprocess. Returns the raw outcome without interpretation.

    argv, not stdin: the findings path goes into the artifact as is, and a failed
    run can be repeated by copy-pasting the command.

    `fix_paths_dest` -- where triage puts the paths of FIX findings (see
    read_fix_paths). A side channel of THIS call: it is already wrapped in a
    timeout, so an unfinished run leaves no file and the gate stays closed.
    """
    argv = [sys.executable, str(TRIAGE), str(findings)]
    if fix_paths_dest is not None:
        argv.append(f"--emit-fix-paths={fix_paths_dest}")
    # triage.py refuses a direct run (exit 3) -- the gate is the only entry point.
    # The flag is passed via the environment: a signature of the wrapper, not an
    # argument that could be copied from the command history and set by hand.
    env = {**os.environ, "SOLO_KANBAN_TRIAGE_VIA_GATE": "1"}
    try:
        proc = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, env=env)
    except subprocess.TimeoutExpired:
        return {"exit": None, "stdout": "", "stderr": "",
                "error": "triage_timeout",
                "detail": f"triage.py did not answer within {timeout}s"}
    except OSError as exc:
        return {"exit": None, "stdout": "", "stderr": "",
                "error": "triage_unusable",
                "detail": f"could not run {TRIAGE}: {exc}"}
    return {"exit": proc.returncode, "stdout": proc.stdout, "stderr": proc.stderr,
            "error": None, "detail": ""}


def build_verdict(slug: str, findings: Path, result: dict, blockers: list = None,
                  tree: tuple = ("skipped_no_branch", None),
                  quote: tuple = ("not_required", [])) -> dict:
    """triage.py outcome -> machine-readable verdict. Anything unclear = blocked."""
    verdict = verdict_line(result["stdout"])

    if result["error"]:
        gate, reason, detail = "blocked", result["error"], result["detail"]
    elif verdict is None:
        # exit 1 is ambiguous: that is how both FIX REQUIRED and a traceback inside
        # triage.py (broken JSON, unknown severity, no file) end. Only the presence
        # of the VERDICT line tells them apart -- the code is the same.
        gate, reason = "blocked", "triage_no_verdict"
        detail = "triage.py did not print VERDICT - the run did not reach a verdict"
    elif result["exit"] == 0:
        gate, reason, detail = "pass", "triage_pass", ""
    elif result["exit"] == 1:
        gate, reason, detail = "fix_required", "triage_fix_required", ""
    elif result["exit"] == 2:
        gate, reason, detail = "blocked", "triage_suspicious", ""
    else:
        gate, reason = "blocked", "triage_unexpected_exit"
        detail = f"unknown exit code {result['exit']}"

    tree_check, tree_branch = tree
    if tree_check in ("mismatch", "unverifiable"):
        # ONLY TOWARDS `blocked`. The check has no right to turn `fix_required`/
        # `blocked` into `pass`: otherwise it would become a second way to get a
        # green gate instead of an additional condition for a red one. The triage
        # outcome is not overwritten -- it moves to detail, otherwise diagnostics
        # would lose the reason the run would have been closed anyway.
        detail = (f"tree not confirmed ({tree_check}): the input claims a branch, "
                  f"read {tree_branch!r}. Triage outcome: {gate}/{reason}. "
                  f"{detail}").strip()
        gate, reason = "blocked", f"tree_{tree_check}"

    quote_check, quote_failures = quote
    if quote_check in ("failed", "unavailable"):
        # Same boundary as for the tree: only towards `blocked`, outcome goes to detail.
        summary = (", ".join(f"{f.get('id')}:{f.get('state')}" for f in quote_failures)
                   or "module judge_quote.py was not imported")
        note = f"judge quotes not confirmed ({quote_check}): {summary}."
        if gate == "blocked":
            # The gate is already closed (tree, unreadable input, SUSPICIOUS) -- its
            # reason is more precise: on an unreadable input the quote failure is
            # only a consequence.
            detail = f"{detail} Also {note}".strip()
        else:
            detail = f"{note} Triage outcome: {gate}/{reason}. {detail}".strip()
            gate, reason = "blocked", f"quote_{quote_check}"

    return {
        "schema_version": SCHEMA_VERSION,
        "slug": slug,
        "gate": gate,
        "reason": reason,
        "detail": detail,
        "verdict": verdict,
        "triage_exit": result["exit"],
        # The report is stored whole: the consumer need not scrape it with regexes
        # to explain to the operator why the gate is closed.
        "triage_stdout": result["stdout"],
        "triage_stderr": result["stderr"][-STDERR_TAIL:],
        # Paths of FIX findings. Empty list = no blockers OR unreadable input; there
        # is no need to tell them apart: on an unreadable input gate is already
        # `blocked`. The consumer must treat a missing key as "unknown" and block --
        # an old artifact must not be read as permission.
        "fix_paths": blockers or [],
        # Tree check. These fields are DIAGNOSTIC: the code does not read them -- the
        # only consumer of the artifact decides by `gate`. The reader is a person
        # analysing a closed gate. If a code consumer appears, it must treat a MISSING
        # `tree_check` as "no check was made", not as "check passed" -- as with
        # `fix_paths` above.
        "tree_branch": tree_branch,
        "tree_check": tree_check,
        # The judge quote check is diagnostic too, with the same caveat: a missing
        # key means "no check was made" (an artifact from before this change).
        "quote_check": quote_check,
        "quote_failures": quote_failures,
        "findings": str(findings),
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "generated_by": "bin/lib/gate.py",
    }


def emit(payload: dict, path: Path) -> None:
    """Atomic write: a temp file next to the target + os.replace (invariant W1).

    The consumer reads the artifact concurrently with the write; half a JSON is
    indistinguishable from "no verdict" => fail-open. os.replace on the same
    filesystem is atomic, so the temp file is created in the target directory, not
    in /tmp.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=path.name + ".", suffix=".tmp")
    try:
        # `backslashreplace`: a string from the model's input with a lone surrogate
        # would otherwise crash the write with `UnicodeEncodeError` -- no artifact (W1).
        with os.fdopen(fd, "w", encoding="utf-8", errors="backslashreplace") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2, sort_keys=True)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        # mkstemp gives 0600 -- more private than other repository artifacts; the
        # verdict is read by another process, the mode must not depend on how it was written.
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except BaseException:
        # Do not leave .tmp next to the artifact the consumer looks for with a glob.
        Path(tmp).unlink(missing_ok=True)
        raise


def artifact_path(slug: str, emit_arg: str) -> Path:
    return Path(emit_arg) if emit_arg else tasks_dir(REPO_ROOT) / slug / "review-verdict.json"


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="sk-review-gate",
        description="Gate over triage.py: verdict -> artifact "
                    "(<tasks_dir>/<slug>/review-verdict.json) + exit code. "
                    "Exit: 0 pass, 1 fix_required, 2 blocked.")
    parser.add_argument("--findings", required=True,
                        help="JSON with findings -- the same input as triage.py")
    parser.add_argument("--slug", required=True,
                        help="task slug; defines <tasks_dir>/<slug>/review-verdict.json")
    # --emit without a value = the default path: the form of the flag must not affect
    # W1, only the write address changes (needed by tests -- to write to a temp dir).
    parser.add_argument("--emit", nargs="?", const="", default="", metavar="PATH",
                        help="where to write the artifact (default <tasks_dir>/<slug>/review-verdict.json)")
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT,
                        help=f"limit for a triage.py run, seconds (default {DEFAULT_TIMEOUT})")
    args = parser.parse_args()

    findings = Path(args.findings)
    out = artifact_path(args.slug, args.emit)
    tree = check_tree(findings, REPO_ROOT)
    quote = check_quote(findings, REPO_ROOT, read_prior_quote_check(out))
    with tempfile.TemporaryDirectory() as tmp:
        fix_dest = Path(tmp) / "fix-paths.json"
        result = run_triage(findings, args.timeout, fix_dest)
        # Read BEFORE leaving the TemporaryDirectory: the file lives only inside the block.
        blockers = read_fix_paths(fix_dest)
    payload = build_verdict(args.slug, findings, result, blockers, tree, quote)

    try:
        emit(payload, out)
    except OSError as exc:
        # No artifact => no proof of the verdict. We close, not let through: an
        # unverifiable PASS is exactly the outcome the gate fixes.
        print(f"GATE: blocked - artifact not written ({out}): {exc}", file=sys.stderr)
        return GATE_EXIT["blocked"]

    # The readable triage.py report is not swallowed -- it stays as the output.
    if payload["triage_stdout"]:
        sys.stdout.write(payload["triage_stdout"])
    if payload["triage_stderr"]:
        sys.stderr.write(payload["triage_stderr"])
    if payload["detail"]:
        print(payload["detail"], file=sys.stderr)
    if payload["tree_check"] == "skipped_no_branch":
        # Loudly: a silent check is indistinguishable from a passed one, and a "PASS"
        # without it does not assert that the review ran on this branch.
        print("WARNING: tree check NOT performed: the input has no `branch` field. "
              f"Branch read: {payload['tree_branch']!r}; the verdict does not confirm it.",
              file=sys.stderr)
    if payload["quote_check"] == "skipped_after_fix":
        print("WARNING: judge quote check skipped: input after review-fix (`resolved_findings`), "
              "lines were shifted by the fix; the quotes were checked by the first gate run.",
              file=sys.stderr)
    print(f"GATE: {payload['gate']} ({payload['reason']}) -> {out}")

    return GATE_EXIT[payload["gate"]]


if __name__ == "__main__":
    sys.exit(main())
