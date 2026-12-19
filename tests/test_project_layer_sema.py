#!/usr/bin/env python3
"""Project layer against Sema's own rules: the plugin hooks + `config.json` must reproduce what
Sema's private hooks decide today (Spec T1-T3), plus the review-fix regressions D2-D4 and A6.

T1 -- the MUST_PASS / MUST_BLOCK corpus of Sema `scripts/hooks/test-guard-main-branch.py`
      (lines 37-110), run against `decide()` with Sema's layout: planning dir by env,
      `croqui-campaign` / `docs/marketing` as `extra_dirs`, `VERSION` /
      `scripts/architecture/ratchet.json` as `extra_files`, `main_branch_extra_paths` EMPTY --
      so every carve-out beyond planning/archive can only come from config.json.
      Ported: every case. Adapted: ROOT is a temp dir holding the config. Not ported: Sema's
      `probe_e2e` (the plugin's own tests/test_guard_main_branch.py runs the script end to end).
T2 -- H1-H12 of Sema `scripts/hooks/test-guard-review-verdict.py` (the forge carve-out),
      against `is_exempt_worktree()` with `exempt_worktree_dirs: [".forge/worktrees"]`. The
      Sema carve-out string "carve-out" becomes the plugin trace "exempt_worktree:".
T3 -- the whole `guard-review-verdict.py` script: exempt tree, marker, deleted config (I5),
      config inside the worktree itself (cannot exempt itself), uncommitted config in --staged.
D2 -- a FIFO in place of `commondir` must not hang the hook (a killed hook = ALLOW).
D3 -- a lone surrogate in config.json reaches the hooks as a named error, not a traceback.
D4 -- a rejected config is NAMED where the operator looks: the block message and --staged stderr.
A6 -- the pre-commit written by `sk-install-git-hooks` runs the REAL guards with --staged.
"""
import importlib.util
import json
import os
import shutil
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(HERE)
MAIN_GUARD = os.path.join(PLUGIN, "hooks", "guard-main-branch.py")
REVIEW_GUARD = os.path.join(PLUGIN, "hooks", "guard-review-verdict.py")
INSTALLER = os.path.join(PLUGIN, "bin", "sk-install-git-hooks")
REL = ".claude/solo-kanban/config.json"
SLUG = "forge-task"


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


guard_main = _load("guard_main_branch_sema", MAIN_GUARD)
guard_review = _load("guard_review_verdict_sema", REVIEW_GUARD)

SEMA_ENV = {"SOLO_KANBAN_PLANNING_DIR": "docs/06-planning",
            "SOLO_KANBAN_INTEGRATION_BRANCH": "main",
            "SOLO_KANBAN_MAIN_BRANCH_EXTRA_PATHS": "",
            "SOLO_KANBAN_TASKS_DIR": "tasks"}
SEMA_CONFIG = {"schema": 1,
               "main_branch": {"extra_dirs": ["docs/marketing", "croqui-campaign"],
                               "extra_files": ["VERSION", "scripts/architecture/ratchet.json"]},
               "review_gate": {"exempt_worktree_dirs": [".forge/worktrees"]}}


def base_env(**over):
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("SOLO_KANBAN_", "CLAUDE_PLUGIN_OPTION_", "CLAUDE_PROJECT_DIR", "GIT_"))}
    env.update({"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
                "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
                "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"})
    env.update(SEMA_ENV)
    env.update(over)
    return env


@pytest.fixture(autouse=True)
def clean_env(monkeypatch, tmp_path):
    """In-process calls read the same env the subprocesses get."""
    for k in list(os.environ):
        if k.startswith(("SOLO_KANBAN_", "CLAUDE_PLUGIN_OPTION_", "CLAUDE_PROJECT_DIR", "GIT_")):
            monkeypatch.delenv(k)
    for k, v in base_env().items():
        if k.startswith(("SOLO_KANBAN_", "GIT_")):
            monkeypatch.setenv(k, v)
    monkeypatch.setenv("HOME", str(tmp_path))


def git(cwd, *args, check=False):
    res = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True,
                         env=base_env())
    if check and res.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)}: {res.stderr.strip()}")
    return res


def write(root, rel, body="x\n"):
    path = os.path.join(str(root), rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(body if isinstance(body, str) else json.dumps(body))
    return path


# =========================================================================================
# T1 -- Sema's main-branch corpus through config.json
# =========================================================================================

def t1_cases(root):
    must_pass = [
        ("main", "docs/06-planning/NEXT.md"),
        ("main", "docs/06-planning/DONE.md"),
        ("main", "docs/06-planning/tech-debt/P2.md"),
        ("main", "docs/06-planning/news-scans/2026-07-29.md"),
        ("main", f"{root}/docs/06-planning/NEXT.md"),
        ("main", "docs/marketing/market-research.md"),
        ("main", "docs/marketing/researcher-prompt.md"),
        ("main", f"{root}/docs/marketing/market-research.md"),
        ("main", "tasks/archive/some-slug/Spec.md"),
        ("main", "croqui-campaign/40-marketing-roadmap.md"),
        ("main", "croqui-campaign/card-templates/x.json"),
        ("main", f"{root}/croqui-campaign/45-first-cohort-august.md"),
        ("main", "tasks/archive/some-slug/evidence/verify.sh"),
        ("main", f"{root}/tasks/archive/some-slug/requirements.md"),
        ("main", "VERSION"),
        ("main", f"{root}/VERSION"),
        ("main", "docs/06-planning/../../VERSION"),
        ("main", "scripts/architecture/ratchet.json"),
        ("main", f"{root}/scripts/architecture/ratchet.json"),
        ("feature/anything", "backend/internal/services/context_service.go"),
        ("bugfix/x", "docs/06-planning/NEXT.md"),
        ("", "backend/main.go"),
        ("main", "/tmp/scratch-note.md"),
        ("main", "../outside-the-repo.md"),
        ("main", os.path.join(os.path.dirname(root), "sibling-repo", "main.go")),
        ("main", os.path.join(os.path.expanduser("~"), ".claude", "scheduled-tasks", "x", "SKILL.md")),
    ]
    must_block = [
        ("main", "backend/internal/services/context_service.go"),
        ("main", "croqui-frontend/src/app/routes.tsx"),
        ("main", "CLAUDE.md"),
        ("main", "docs/README.md"),
        ("main", "tasks/some-slug/requirements.md"),
        ("main", "docs/06-planning-archive/NEXT.md"),
        ("main", "docs/marketing-assets/logo-spec.md"),
        ("main", "croqui-campaign-archive/00.md"),
        ("main", "croqui-frontend/src/App.tsx"),
        ("main", "tasks/archive-old/some-slug/Spec.md"),
        ("main", "tasks/archived/some-slug/Spec.md"),
        ("main", "VERSION.md"),
        ("main", "VERSION-old"),
        ("main", "auth-service/VERSION"),
        ("main", "VERSION/anything.go"),
        ("main", "scripts/architecture/check-ratchet.sh"),
        ("main", "scripts/architecture/ratchet.json.bak"),
        ("main", "scripts/ratchet.json"),
        ("main", "docs/06-planning/../../backend/main.go"),
        ("main", "docs/marketing/../../backend/main.go"),
        ("main", ""),
    ]
    return [(b, p, 0) for b, p in must_pass] + [(b, p, 2) for b, p in must_block]


@pytest.fixture
def sema_root(tmp_path):
    root = tmp_path / "sema"
    write(root, REL, SEMA_CONFIG)
    return str(root)


def test_t1_sema_corpus_from_config_on_disk(sema_root):
    # Catches any drift between Sema's carve-outs and "planning + archive + config.json":
    # `pc=None` makes decide() read the config from the tree, as the Edit hook does.
    misses = [(b, p, want, got) for b, p, want in t1_cases(sema_root)
              for got in [guard_main.decide(b, sema_root, p)[0]] if got != want]
    assert misses == []


def test_t1_without_config_only_planning_and_archive_pass(tmp_path):
    # Control: the T1 passes above come FROM config.json. Without it, Sema's extra paths are
    # code again (I1 shape: v2.0.0 behaviour), while planning and the archive still pass.
    root = str(tmp_path / "bare")
    os.makedirs(root)
    assert guard_main.decide("main", root, "VERSION")[0] == 2
    assert guard_main.decide("main", root, "croqui-campaign/x.md")[0] == 2
    assert guard_main.decide("main", root, "docs/06-planning/NEXT.md")[0] == 0
    assert guard_main.decide("main", root, "tasks/archive/s/Spec.md")[0] == 0


def test_t1_extra_file_that_is_a_directory_allows_only_itself(sema_root):
    # Edge 7: `extra_files: ["VERSION"]` with VERSION a directory -- the exact entry passes,
    # its contents do not (an exact file is never a directory prefix).
    os.makedirs(os.path.join(sema_root, "VERSION"))
    assert guard_main.decide("main", sema_root, "VERSION")[0] == 0
    assert guard_main.decide("main", sema_root, "VERSION/x.go")[0] == 2


def test_t1_block_message_names_config_sources(sema_root):
    # Catches a block message that hides where an exception came from: the operator must see
    # which list in which file to edit.
    code, msg = guard_main.decide("main", sema_root, "backend/main.go")
    assert code == 2
    assert "croqui-campaign (config.json extra_dirs)" in msg
    assert "VERSION (config.json extra_files, exact path)" in msg
    assert "config error" not in msg


def test_t1_rejected_config_is_named_and_applies_nothing(tmp_path):
    root = tmp_path / "typo"
    write(root, REL, {"schema": 1, "main_branch": {"extra_file": ["VERSION"]}})
    code, msg = guard_main.decide("main", str(root), "VERSION")
    assert code == 2
    assert "config error:" in msg and "unknown key `main_branch.extra_file`" in msg
    assert "its extensions are NOT applied" in msg


def test_t1_i7_config_adds_no_git_calls(tmp_path):
    # I7: the config is a FILE read. A git call added for it (e.g. `git show HEAD:config`
    # on the Edit path) would grow the hook's time budget, and a hook killed on budget ALLOWS.
    # A shim in front of the real git counts the calls of one whole hook run.
    root = tmp_path / "budget"
    git(tmp_path, "init", "-q", "-b", "main", str(root), check=True)
    write(root, REL, SEMA_CONFIG)
    # Committed too, so a variant reading the config from git decides the same and only
    # the call count tells it apart.
    git(root, "add", "-A")
    git(root, "commit", "-qm", "cfg", check=True)
    real_git = shutil.which("git")
    shim_dir = tmp_path / "shim"
    shim_dir.mkdir()
    log = tmp_path / "calls.log"
    (shim_dir / "git").write_text(f'#!/bin/sh\necho x >> "{log}"\nexec "{real_git}" "$@"\n')
    os.chmod(shim_dir / "git", 0o755)
    env = base_env(PATH=f"{shim_dir}{os.pathsep}{os.environ['PATH']}")
    for target, want in (("VERSION", 0), ("backend/main.go", 2)):
        if log.exists():
            log.unlink()
        payload = json.dumps({"tool_input": {"file_path": str(root / target)}})
        res = subprocess.run([sys.executable, MAIN_GUARD], input=payload, capture_output=True,
                             text=True, cwd=str(root), env=env, timeout=30)
        assert res.returncode == want, res.stderr
        calls = len(log.read_text().splitlines())
        assert 0 < calls <= guard_main.MAX_GIT_CALLS, calls


def test_d3_surrogate_in_config_is_a_named_error_in_the_hook(tmp_path):
    # Review D3 end to end: before the fix the surrogate passed validation and the hook died
    # in `realpath` with a traceback (exit 1 = fail-open for a Claude hook).
    root = tmp_path / "sur"
    git(tmp_path, "init", "-q", "-b", "main", str(root), check=True)
    os.makedirs(root / ".claude" / "solo-kanban")
    (root / REL).write_text('{"schema": 1, "main_branch": {"extra_files": ["\\ud800"]}}')
    payload = json.dumps({"tool_input": {"file_path": str(root / "VERSION")}})
    res = subprocess.run([sys.executable, MAIN_GUARD], input=payload, capture_output=True,
                         text=True, cwd=str(root), env=base_env(), timeout=30)
    assert res.returncode == 2, res.stderr
    assert "config error:" in res.stderr and "invalid path" in res.stderr
    assert "Traceback" not in res.stderr


# =========================================================================================
# T2 / T3 / D2 / D4 -- exempt worktrees, ported from Sema's forge carve-out H1-H12
# =========================================================================================

class Area:
    """Main repository with a started task, committed Sema config, and helpers to run the hook."""

    def __init__(self, tmp_path, config=SEMA_CONFIG, commit_config=True):
        self.area = tmp_path
        self.main = str(tmp_path / "repo")
        git(tmp_path, "init", "-q", "-b", "main", self.main, check=True)
        write(self.main, f"tasks/{SLUG}/spec.md")
        if config is not None:
            write(self.main, REL, config)
            if not commit_config:
                git(self.main, "add", f"tasks/{SLUG}/spec.md")
        if commit_config or config is None:
            git(self.main, "add", "-A")
        git(self.main, "commit", "-qm", "base", check=True)

    def worktree(self, rel, branch, repo=None):
        path = os.path.join(self.main, rel) if not os.path.isabs(rel) else rel
        res = git(repo or self.main, "worktree", "add", "-q", "-b", branch, path)
        if res.returncode != 0:
            raise RuntimeError(f"git worktree add {path}: {res.stderr.strip()}")
        return path

    @staticmethod
    def staged(tree, test="backend/thing_test.go"):
        """Test file staged in `tree`, then `--staged` from it: 0 pass, 1 refusal."""
        write(tree, test, "package backend\n")
        git(tree, "add", test)
        res = subprocess.run([sys.executable, REVIEW_GUARD, "--staged"], capture_output=True,
                             text=True, cwd=tree, input="", env=base_env(), timeout=60)
        return res

    @staticmethod
    def tool(tree, test="backend/x_test.go"):
        """PreToolUse path: a Write of a test file. 0 pass, 2 refusal."""
        payload = json.dumps({"tool_name": "Write",
                              "tool_input": {"file_path": os.path.join(tree, test)}})
        return subprocess.run([sys.executable, REVIEW_GUARD], input=payload, capture_output=True,
                              text=True, cwd=tree, env=base_env(), timeout=30)

    @staticmethod
    def marker(tree):
        gd = git(tree, "rev-parse", "--absolute-git-dir", check=True).stdout.strip()
        write(gd, "task-slug", SLUG + "\n")


@pytest.fixture
def area(tmp_path):
    return Area(tmp_path)


def test_t2_h1_h3_exempt_tree_is_not_armed(area):
    # H1-H3: the reason the exemption exists -- a pipeline without /deep-review commits tests.
    forge = area.worktree(f".forge/worktrees/{SLUG}", f"feature/{SLUG}")
    assert guard_review.is_exempt_worktree(forge) is True
    assert guard_review.exempt_worktree_dir(forge) == ".forge/worktrees"
    assert Area.tool(forge).returncode == 0
    res = Area.staged(forge)
    assert res.returncode == 0, res.stderr
    # H3-bis: the exemption leaves a measurable trace in --staged.
    assert f"exempt_worktree: {forge} (.forge/worktrees)" in res.stderr


def test_t2_h4_h5_h11_tree_outside_the_dir_is_armed(area):
    # H4/H5: the same task in a worktree elsewhere -- the gate holds. H11: no exemption trace.
    other = area.worktree(f".claude/worktrees/{SLUG}", f"bugfix/{SLUG}")
    assert guard_review.is_exempt_worktree(other) is False
    assert Area.tool(other).returncode == 2
    res = Area.staged(other)
    assert res.returncode == 1
    assert "exempt_worktree:" not in res.stderr


def test_t2_h6_main_tree_is_not_exempt(area):
    os.makedirs(os.path.join(area.main, ".forge", "worktrees"), exist_ok=True)
    assert guard_review.is_exempt_worktree(area.main) is False


def test_t2_h7_separate_repository_under_the_dir_is_not_exempt(area):
    # H7: the PATH matches, but it is a `git init`, not a worktree of this repository.
    impostor = os.path.join(area.main, ".forge", "worktrees", "impostor")
    git(area.area, "init", "-q", "-b", f"feature/{SLUG}", impostor, check=True)
    os.makedirs(os.path.join(impostor, "tasks", SLUG))
    assert guard_review.is_exempt_worktree(impostor) is False


def test_t2_h8_nested_worktree_is_not_exempt(area):
    # H8 / Edge 2: exactly ONE level inside the dir.
    nested = area.worktree(".forge/worktrees/a/b", "feature/nested")
    assert guard_review.is_exempt_worktree(nested) is False


def test_t2_h9_worktree_of_a_foreign_repository_is_not_exempt(area):
    # H9: same depth, `.git` is a pointer file, only `commondir` differs. The one case that
    # holds the check through git rather than path geometry.
    foreign = os.path.join(str(area.area), "foreign")
    git(area.area, "init", "-q", "-b", "main", foreign, check=True)
    write(foreign, f"tasks/{SLUG}/spec.md")
    write(foreign, REL, SEMA_CONFIG)
    git(foreign, "add", "-A")
    git(foreign, "commit", "-qm", "base", check=True)
    tree = area.worktree(os.path.join(area.main, ".forge", "worktrees", "foreign"),
                         f"feature/{SLUG}", repo=foreign)
    assert guard_review.is_exempt_worktree(tree) is False
    assert Area.staged(tree).returncode == 1


def test_t2_h10_h11_marker_cancels_the_exemption(area):
    # H10 / I4: the human pipeline's marker means /deep-review runs in this tree.
    forge = area.worktree(f".forge/worktrees/{SLUG}", f"feature/{SLUG}")
    Area.marker(forge)
    assert Area.tool(forge).returncode == 2
    res = Area.staged(forge)
    assert res.returncode == 1
    assert "exempt_worktree:" not in res.stderr  # H11


def test_t2_h12_worktree_of_a_bare_repository_is_not_exempt(area):
    # H12 / Edge 4: a bare repository has no main tree, so nothing can be read or exempted,
    # even though `dirname(commondir)` would match the geometry.
    bare = os.path.join(str(area.area), "bare.git")
    subprocess.run(["git", "clone", "-q", "--bare", area.main, bare], check=True, env=base_env())
    write(str(area.area), REL, SEMA_CONFIG)  # a config where geometry would look for it
    tree = os.path.join(str(area.area), ".forge", "worktrees", SLUG)
    res = git(bare, "worktree", "add", "-q", "-B", f"feature/{SLUG}", tree)
    assert res.returncode == 0, res.stderr
    assert guard_review.is_exempt_worktree(tree) is False
    assert Area.staged(tree).returncode == 1


def test_t3_deleting_the_config_rearms_on_the_next_call(area):
    # I5: no cache -- the exemption lives exactly as long as the main tree's file.
    forge = area.worktree(f".forge/worktrees/{SLUG}", f"feature/{SLUG}")
    assert Area.tool(forge).returncode == 0
    os.remove(os.path.join(area.main, REL))
    assert Area.tool(forge).returncode == 2
    assert guard_review.is_exempt_worktree(forge) is False


def test_t3_config_inside_the_worktree_cannot_exempt_it(tmp_path):
    # Self-exemption: only the MAIN tree's config counts. A worktree that writes its own
    # config.json naming its own directory stays armed.
    area = Area(tmp_path, config=None)
    tree = area.worktree(f".claude/worktrees/{SLUG}", f"feature/{SLUG}")
    write(tree, REL, {"schema": 1, "review_gate": {"exempt_worktree_dirs": [".claude/worktrees"]}})
    assert guard_review.is_exempt_worktree(tree) is False
    assert Area.tool(tree).returncode == 2


def test_t3_staged_ignores_an_uncommitted_config(tmp_path):
    # Spec residual risk 1: a config written through Bash disarms the Edit hook until the
    # commit, but --staged reads the integration branch from git, so the COMMIT is refused.
    area = Area(tmp_path, commit_config=False)
    forge = area.worktree(f".forge/worktrees/{SLUG}", f"feature/{SLUG}")
    assert Area.tool(forge).returncode == 0  # disk config: the Edit hook is disarmed
    res = Area.staged(forge)
    assert res.returncode == 1, res.stderr
    assert "exempt_worktree:" not in res.stderr


def test_d2_fifo_commondir_does_not_hang_the_hook(area):
    # Review D2: `commondir` read with plain open() blocks on a FIFO; the harness kills the
    # hook and ALLOWS the write. Now: no main tree -> not exempt -> armed -> exit 2, fast.
    forge = area.worktree(f".forge/worktrees/{SLUG}", f"feature/{SLUG}")
    gd = git(forge, "rev-parse", "--absolute-git-dir", check=True).stdout.strip()
    common = os.path.join(gd, "commondir")
    os.remove(common)
    os.mkfifo(common)
    code = ("import importlib.util, sys; s = importlib.util.spec_from_file_location('g', sys.argv[1]); "
            "m = importlib.util.module_from_spec(s); s.loader.exec_module(m); "
            "print(m.main_tree_of_worktree(sys.argv[2]))")
    res = subprocess.run([sys.executable, "-c", code, REVIEW_GUARD, forge], capture_output=True,
                         text=True, env=base_env(), timeout=10)
    assert res.stdout.strip() == "None", res.stderr
    assert Area.tool(forge).returncode == 2  # Area.tool has a timeout too


def test_d4_rejected_config_is_named_in_the_block_message(tmp_path):
    # Review D4: a typo in the main config re-arms the exempt tree; without the note the
    # operator sees "run /deep-review" and looks for the cause in the wrong place.
    broken = {"schema": 1, "review_gate": {"exempt_worktree_dir": [".forge/worktrees"]}}
    area = Area(tmp_path, config=broken)
    forge = area.worktree(f".forge/worktrees/{SLUG}", f"feature/{SLUG}")
    res = Area.tool(forge)
    assert res.returncode == 2
    assert "Project config rejected, exempt_worktree_dirs NOT applied:" in res.stderr
    assert "unknown key `review_gate.exempt_worktree_dir`" in res.stderr


def test_d4_rejected_config_is_named_once_in_staged(tmp_path):
    broken = {"schema": 1, "review_gate": {"exempt_worktree_dir": [".forge/worktrees"]}}
    area = Area(tmp_path, config=broken)
    forge = area.worktree(f".forge/worktrees/{SLUG}", f"feature/{SLUG}")
    write(forge, "backend/a_test.go", "package backend\n")
    git(forge, "add", "backend/a_test.go")
    res = Area.staged(forge, "backend/b_test.go")  # two test files, one main tree
    assert res.returncode == 1
    assert res.stderr.count("exempt_worktree: config rejected:") == 1, res.stderr
    assert "(no exemption applied)" in res.stderr


def test_d4_no_note_when_the_config_is_fine(area):
    # Control: the note appears only for a REJECTED config, not on every armed block.
    other = area.worktree(f".claude/worktrees/{SLUG}", f"bugfix/{SLUG}")
    res = Area.tool(other)
    assert res.returncode == 2
    assert "Project config rejected" not in res.stderr


def test_d3_surrogate_in_exempt_dirs_rearms_with_a_named_error(tmp_path):
    area = Area(tmp_path, config=None)
    write(area.main, REL, "")
    with open(os.path.join(area.main, REL), "w") as fh:
        fh.write('{"schema": 1, "review_gate": {"exempt_worktree_dirs": ["\\ud800"]}}')
    forge = area.worktree(f".forge/worktrees/{SLUG}", f"feature/{SLUG}")
    res = Area.tool(forge)
    assert res.returncode == 2
    assert "Project config rejected" in res.stderr and "invalid path" in res.stderr
    assert "Traceback" not in res.stderr


# =========================================================================================
# A6 -- the installed pre-commit runs the REAL guards
# =========================================================================================

def _installed_repo(tmp_path, with_config):
    env = base_env(SOLO_KANBAN_PLANNING_DIR="docs/planning")
    repo = str(tmp_path / "hooked")
    git(tmp_path, "init", "-q", "-b", "main", repo, check=True)
    write(repo, "docs/planning/NEXT.md")
    if with_config:
        write(repo, REL, {"schema": 1, "main_branch": {"extra_files": ["VERSION"]}})
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "base", check=True)
    res = subprocess.run([INSTALLER], cwd=repo, capture_output=True, text=True, env=env)
    assert res.returncode == 0, res.stderr
    return repo, env


def _commit(repo, env, rel, body="x\n"):
    write(repo, rel, body)
    subprocess.run(["git", "-C", repo, "add", rel], check=True, env=env)
    return subprocess.run(["git", "-C", repo, "commit", "-qm", f"add {rel}"],
                          capture_output=True, text=True, env=env, timeout=120)


def test_a6_precommit_blocks_code_on_the_integration_branch(tmp_path):
    # Review A6: before it the generated hook ran only planning gates, so a code commit to
    # main through Bash (where the Edit hook does not fire) passed every carrier.
    repo, env = _installed_repo(tmp_path, with_config=False)
    res = _commit(repo, env, "src/app.go")
    assert res.returncode != 0
    assert "BLOCKED: cannot edit main directly" in res.stderr
    assert "gate 'integration branch boundary' failed" in res.stderr


def test_a6_precommit_ignores_uncommitted_config_extension(tmp_path):
    # The config on disk names VERSION, but HEAD has no config: the commit is refused.
    repo, env = _installed_repo(tmp_path, with_config=False)
    write(repo, REL, {"schema": 1, "main_branch": {"extra_files": ["VERSION"]}})
    res = _commit(repo, env, "VERSION")
    assert res.returncode != 0
    assert "integration branch boundary" in res.stderr


def test_a6_precommit_honours_committed_config_extension(tmp_path):
    # Control for the case above: the same file passes once the config is committed.
    repo, env = _installed_repo(tmp_path, with_config=True)
    res = _commit(repo, env, "VERSION")
    assert res.returncode == 0, res.stderr


def test_a6_precommit_blocks_tests_before_the_review_verdict(tmp_path):
    repo, env = _installed_repo(tmp_path, with_config=False)
    subprocess.run(["git", "-C", repo, "checkout", "-q", "-b", "feature/t"], check=True, env=env)
    assert _commit(repo, env, "tasks/t/spec.md").returncode == 0  # task started; not a test
    res = _commit(repo, env, "pkg/a_test.go", "package pkg\n")
    assert res.returncode != 0
    assert "gate 'review verdict before tests' failed" in res.stderr


def test_a6_precommit_passes_code_on_a_feature_branch(tmp_path):
    # Control: the boundary guard must not block ordinary work, or the hook gets removed.
    repo, env = _installed_repo(tmp_path, with_config=False)
    subprocess.run(["git", "-C", repo, "checkout", "-q", "-b", "feature/x"], check=True, env=env)
    res = _commit(repo, env, "src/app.go")
    assert res.returncode == 0, res.stderr


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
