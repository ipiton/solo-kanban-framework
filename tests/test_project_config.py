#!/usr/bin/env python3
"""T4: `.claude/solo-kanban/config.json` -- parse, safe read, git read (project layer, v2.1).

What each block catches:
  - TABLE OF REFUSALS: every row of the Spec's failure table. A row that silently turns into
    "empty config, no error" is the defect class the table exists against: the extension
    disappears and nobody is told (the stderr of an Edit hook that exits 0 is seen by nobody).
  - PATH VALIDATION: `..`, `.`, absolute, empty, trailing `/` -- a path that escapes the root
    would widen a gate onto foreign files. Plus the lone surrogate of review D3: JSON admits
    it, and before the fix the hook crashed later in `realpath` instead of naming the error.
  - SAFE READ: FIFO / directory / huge / bad UTF-8 / no permission. A FIFO read with plain
    `open()` hangs the hook, and a killed hook means ALLOW -- so it runs in a subprocess with
    a timeout: a regression shows up as a failed test, not as a hung suite.
  - GIT READ (review D6): "no HEAD / no ref / no file" is an empty config, anything else is a
    named error -- under a NON-English locale, where git's texts are translated.
  - I3: a rejected config never allows more than no config at all.

Run: pytest tests/test_project_config.py
"""
import importlib.util
import json
import os
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(HERE)
LIB = os.path.join(PLUGIN, "bin", "lib")
sys.path.insert(0, LIB)
import sk_config  # noqa: E402

_spec = importlib.util.spec_from_file_location(
    "guard_main_branch_pc", os.path.join(PLUGIN, "hooks", "guard-main-branch.py"))
guard_main = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(guard_main)

REL = sk_config.PROJECT_CONFIG_REL
GIT_ENV = {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
           "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}


@pytest.fixture(autouse=True)
def clean_env(monkeypatch, tmp_path):
    """No developer config leaks in: plugin options and GIT_* are dropped."""
    for k in list(os.environ):
        if k.startswith(("SOLO_KANBAN_", "CLAUDE_PLUGIN_OPTION_", "CLAUDE_PROJECT_DIR", "GIT_")):
            monkeypatch.delenv(k)
    for k, v in GIT_ENV.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("HOME", str(tmp_path))


def parse(obj_or_text):
    text = obj_or_text if isinstance(obj_or_text, str) else json.dumps(obj_or_text)
    return sk_config.parse_project_config(text, "cfg")


def write_config(root, body):
    path = os.path.join(root, REL)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    mode = "wb" if isinstance(body, bytes) else "w"
    with open(path, mode) as fh:
        fh.write(body if not isinstance(body, dict) else json.dumps(body))
    return path


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)


# --- the happy path, so the refusals below are refusals of SOMETHING ---------------------

def test_valid_config_fills_every_list():
    # Catches a parser that drops a section: the refusal tests alone would stay green on a
    # parser that rejects everything.
    pc = parse({"schema": 1,
                "main_branch": {"extra_dirs": ["docs/marketing"], "extra_files": ["VERSION"]},
                "review_gate": {"exempt_worktree_dirs": [".forge/worktrees"]}})
    assert pc.error is None and pc.warnings == []
    assert pc.extra_dirs == ["docs/marketing"]
    assert pc.extra_files == ["VERSION"]
    assert pc.exempt_worktree_dirs == [".forge/worktrees"]


def test_sections_and_lists_are_optional():
    # Catches "missing section = error": the Spec makes every section optional.
    for obj in ({"schema": 1}, {"schema": 1, "main_branch": {}},
                {"schema": 1, "review_gate": {"exempt_worktree_dirs": []}}):
        pc = parse(obj)
        assert pc.error is None, obj
        assert pc.extra_dirs == pc.extra_files == pc.exempt_worktree_dirs == []


# --- table of refusals ---------------------------------------------------------------

@pytest.mark.parametrize("text, needle", [
    ("{not json", "not valid JSON"),
    ("[]", "root must be a JSON object"),
    ('"x"', "root must be a JSON object"),
    ("{}", "`schema` must be the integer 1"),
    ('{"schema": "1"}', "`schema` must be the integer 1"),
    ('{"schema": true}', "`schema` must be the integer 1"),  # bool is an int subclass
    ('{"schema": 0}', "`schema` must be the integer 1"),
    ('{"schema": 1.0}', "`schema` must be the integer 1"),
    ('{"schema": 2}', "config requires a newer plugin"),     # Edge 6
    ('{"schema": 1, "main_branch": []}', "`main_branch` must be an object"),
    ('{"schema": 1, "review_gate": "x"}', "`review_gate` must be an object"),
    ('{"schema": 1, "main_branch": {"extra_dirs": "docs"}}', "must be an array of strings"),
    ('{"schema": 1, "main_branch": {"extra_files": [1]}}', "invalid path"),
    ('{"schema": 1, "main_branch": {"extra_file": ["VERSION"]}}', "unknown key `main_branch.extra_file`"),
    ('{"schema": 1, "review_gate": {"exempt_dirs": ["x"]}}', "unknown key `review_gate.exempt_dirs`"),
])
def test_refusal_rows_are_errors_with_empty_lists(text, needle):
    # Catches a row of the failure table degrading to "no file": the error must be NAMED and
    # every list empty, so a broken config can only lose extensions, never add them.
    pc = parse(text)
    assert pc.error is not None and needle in pc.error, pc.error
    assert pc.extra_dirs == pc.extra_files == pc.exempt_worktree_dirs == []


def test_deep_nesting_never_raises():
    # Catches a RecursionError escaping `parse_project_config` ("never raises" is the
    # contract: an exception in the hook is a crash, not a named refusal). Whether the
    # interpreter's json hits its recursion limit depends on the Python version (3.13+
    # parses this depth), so the outcome is either "nesting too deep" or an ordinary parse
    # in which the deep value is just an ignored unknown key.
    deep = "[" * 100000 + "]" * 100000
    pc = parse('{"schema": 1, "deep": ' + deep + ', "main_branch": {"extra_files": ["VERSION"]}}')
    if pc.error is not None:
        assert pc.error == "nesting too deep" and pc.extra_files == []
    else:
        assert pc.extra_files == ["VERSION"]
        assert pc.warnings == ["unknown top-level key `deep` ignored"]


def test_refusal_keeps_good_lists_from_earlier_sections_out():
    # Catches a partial result: a valid `main_branch` followed by a broken `review_gate` must
    # not leave `extra_dirs` active (the file is rejected AS A WHOLE).
    pc = parse({"schema": 1, "main_branch": {"extra_dirs": ["docs/marketing"]},
                "review_gate": {"exempt_worktree_dirs": [".."]}})
    assert pc.error is not None
    assert pc.extra_dirs == []


def test_unknown_top_level_key_is_a_warning_and_known_keys_apply():
    # Catches the opposite over-strictness: a future top-level key must not kill today's config.
    pc = parse({"schema": 1, "future_section": {}, "main_branch": {"extra_files": ["VERSION"]}})
    assert pc.error is None
    assert pc.extra_files == ["VERSION"]
    assert pc.warnings == ["unknown top-level key `future_section` ignored"]


# --- path validation -----------------------------------------------------------------

BAD_PATHS = ["..", ".", "/abs", "", "a/", "a/../b", "a/./b", "a//b", "../up", "a\\b", "a\x00b",
             "\ud800"]  # lone surrogate: review D3


@pytest.mark.parametrize("bad", BAD_PATHS, ids=repr)
@pytest.mark.parametrize("section, key", [("main_branch", "extra_dirs"),
                                          ("main_branch", "extra_files"),
                                          ("review_gate", "exempt_worktree_dirs")])
def test_invalid_path_rejects_the_file(section, key, bad):
    # Catches a path escaping the root (or `.`, the root itself -- Edge 5) being accepted for
    # any of the three lists; each list goes through the same check.
    pc = parse({"schema": 1, section: {key: [bad]}})
    assert pc.error is not None and "invalid path" in pc.error, pc.error


def test_lone_surrogate_from_json_text_is_a_named_error():
    # Review D3: the surrogate arrives through a JSON escape in the FILE text, not a Python
    # literal. Before the fix it passed validation and crashed the hook in `realpath`.
    text = '{"schema": 1, "review_gate": {"exempt_worktree_dirs": ["\\ud800"]}}'
    pc = parse(text)
    assert pc.error is not None and "invalid path" in pc.error


@pytest.mark.parametrize("good", ["VERSION", "docs/marketing", ".forge/worktrees",
                                  "scripts/architecture/ratchet.json", "a b/c", "кириллица"])
def test_valid_paths_pass(good):
    # Catches over-rejection: dot-prefixed dirs, spaces and non-ASCII are legitimate.
    assert parse({"schema": 1, "main_branch": {"extra_dirs": [good]}}).error is None


# --- safe read from disk --------------------------------------------------------------

def test_missing_file_is_empty_config_without_error(tmp_path):
    # I1: no file -> v2.0.0 behaviour, nothing printed as an error.
    pc = sk_config.load_project_config(tmp_path)
    assert pc.error is None and pc.extra_dirs == [] and pc.path.endswith(REL)


def test_load_reads_a_valid_file(tmp_path):
    write_config(tmp_path, {"schema": 1, "main_branch": {"extra_files": ["VERSION"]}})
    assert sk_config.load_project_config(tmp_path).extra_files == ["VERSION"]


@pytest.mark.parametrize("body, needle", [
    (b"x" * (sk_config.CONFIG_READ_LIMIT + 1), f"larger than {sk_config.CONFIG_READ_LIMIT}"),
    (b'{"schema": 1, "x": "\xff\xfe"}', "not valid UTF-8"),
])
def test_unreadable_contents_are_errors(tmp_path, body, needle):
    # Catches a size cap or strict decoding removed: a huge file eats the hook budget
    # (budget exceeded = ALLOW), and `errors="replace"` would parse garbage as a config.
    write_config(tmp_path, body)
    pc = sk_config.load_project_config(tmp_path)
    assert pc.error is not None and needle in pc.error


def test_directory_at_config_path_is_an_error(tmp_path):
    os.makedirs(os.path.join(tmp_path, REL))
    pc = sk_config.load_project_config(tmp_path)
    assert pc.error == "not a regular file"


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores file permissions")
def test_unreadable_permissions_are_an_error(tmp_path):
    path = write_config(tmp_path, {"schema": 1})
    os.chmod(path, 0)
    try:
        pc = sk_config.load_project_config(tmp_path)
    finally:
        os.chmod(path, 0o644)
    assert pc.error is not None and "cannot open" in pc.error


def test_fifo_at_config_path_does_not_hang(tmp_path):
    # Catches `open()` without O_NONBLOCK: it blocks until a writer appears, the harness kills
    # the hook, and a killed hook ALLOWS the edit. Subprocess + timeout: a regression fails
    # here instead of hanging the suite.
    path = os.path.join(tmp_path, REL)
    os.makedirs(os.path.dirname(path))
    os.mkfifo(path)
    code = ("import sys; sys.path.insert(0, sys.argv[1]); import sk_config; "
            "print(sk_config.load_project_config(sys.argv[2]).error)")
    res = subprocess.run([sys.executable, "-c", code, LIB, str(tmp_path)],
                         capture_output=True, text=True, timeout=10)
    assert res.stdout.strip() == "not a regular file", res.stderr


def test_symlinked_config_outside_the_tree_is_read(tmp_path):
    # Edge 1: the config is project content with the trust of the repository itself; a
    # symlink to a shared file is a legitimate layout, not an error.
    shared = tmp_path / "shared.json"
    shared.write_text(json.dumps({"schema": 1, "main_branch": {"extra_files": ["VERSION"]}}))
    root = tmp_path / "repo"
    os.makedirs(root / os.path.dirname(REL))
    os.symlink(shared, root / REL)
    assert sk_config.load_project_config(root).extra_files == ["VERSION"]


# --- read from git (review D6) ---------------------------------------------------------

@pytest.fixture
def german(monkeypatch):
    """A locale in which git translates its messages (checked: `ungültiger Objektname`).
    The function must force LC_ALL=C itself; before the fix "no file" read as a failure."""
    monkeypatch.setenv("LC_ALL", "de_DE.UTF-8")
    monkeypatch.setenv("LANG", "de_DE.UTF-8")


def _repo(tmp_path, name="repo"):
    repo = tmp_path / name
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
    return repo


def test_git_repo_without_head_is_empty(tmp_path, german):
    pc = sk_config.load_project_config_from_git(_repo(tmp_path), "HEAD")
    assert pc.error is None and pc.extra_files == []


def test_git_missing_ref_is_empty(tmp_path, german):
    repo = _repo(tmp_path)
    (repo / "a").write_text("x")
    git(repo, "add", "a")
    git(repo, "commit", "-qm", "base")
    pc = sk_config.load_project_config_from_git(repo, "trunk")
    assert pc.error is None


def test_git_file_absent_in_ref_is_empty(tmp_path, german):
    repo = _repo(tmp_path)
    (repo / "a").write_text("x")
    git(repo, "add", "a")
    git(repo, "commit", "-qm", "base")
    assert sk_config.load_project_config_from_git(repo, "HEAD").error is None
    # On disk but not committed: git's text differs ("exists on disk, but not in").
    write_config(repo, {"schema": 1, "main_branch": {"extra_files": ["VERSION"]}})
    pc = sk_config.load_project_config_from_git(repo, "HEAD")
    assert pc.error is None and pc.extra_files == [], "uncommitted config must not apply"


def test_git_not_a_repository_is_a_named_error(tmp_path, german):
    # Catches the opposite drift: widening the "missing" whitelist until real failures
    # read as "no config" too.
    pc = sk_config.load_project_config_from_git(tmp_path, "HEAD")
    assert pc.error is not None and pc.error.startswith("git show failed")


def test_git_committed_config_is_parsed(tmp_path, german):
    repo = _repo(tmp_path)
    write_config(repo, {"schema": 1, "review_gate": {"exempt_worktree_dirs": [".forge/worktrees"]}})
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "cfg")
    pc = sk_config.load_project_config_from_git(repo, "main")
    assert pc.error is None and pc.exempt_worktree_dirs == [".forge/worktrees"]
    assert pc.path == f"main:{REL}"


@pytest.mark.parametrize("body, needle", [
    (b'{"schema": 1, "main_branch": {"extra_file": []}}', "unknown key"),
    (b"x" * (sk_config.CONFIG_READ_LIMIT + 1), "larger than"),
    (b"\xff\xfe", "not valid UTF-8"),
])
def test_git_committed_broken_config_is_an_error(tmp_path, german, body, needle):
    # Same table as the disk read: the git carrier must not be laxer than the file carrier.
    repo = _repo(tmp_path)
    write_config(repo, body)
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "cfg")
    pc = sk_config.load_project_config_from_git(repo, "HEAD")
    assert pc.error is not None and needle in pc.error


# --- I3: a rejected config allows nothing more than no config ---------------------------

BROKEN_CONFIGS = [
    "{not json",
    '{"schema": 2, "main_branch": {"extra_dirs": ["src"]}}',
    '{"schema": 1, "main_branch": {"extra_dirs": ["src"], "extra_file": ["VERSION"]}}',
    '{"schema": 1, "main_branch": {"extra_dirs": ["src", ".."]}}',
    '{"schema": 1, "main_branch": {"extra_files": ["VERSION"]}, "review_gate": {"exempt_worktree_dirs": ["."]}}',
]
TARGETS = ["src/app.go", "VERSION", "docs/planning/NEXT.md", "docs/marketing/x.md",
           "tasks/archive/s/Spec.md", "tasks/s/Spec.md", "README.md", "src"]


@pytest.mark.parametrize("broken", BROKEN_CONFIGS)
def test_i3_rejected_config_is_subset_of_no_config(monkeypatch, tmp_path, broken):
    # Catches any path through which a rejected file still contributes: e.g. lists filled
    # before the error was found, or `decide()` using `pc.extra_dirs` without checking `error`.
    monkeypatch.setenv("SOLO_KANBAN_PLANNING_DIR", "docs/planning")
    monkeypatch.setenv("SOLO_KANBAN_INTEGRATION_BRANCH", "main")
    monkeypatch.setenv("SOLO_KANBAN_MAIN_BRANCH_EXTRA_PATHS", "docs/marketing")
    pc_bad = parse(broken)
    assert pc_bad.error is not None
    none = sk_config.ProjectConfig()
    for t in TARGETS:
        allowed_bad = guard_main.decide("main", str(tmp_path), t, pc_bad)[0] == 0
        allowed_none = guard_main.decide("main", str(tmp_path), t, none)[0] == 0
        assert not (allowed_bad and not allowed_none), t
