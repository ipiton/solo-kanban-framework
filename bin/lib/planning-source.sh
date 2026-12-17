#!/usr/bin/env bash
# Planning source resolver: the only legitimate access to the planning corpora.
#
# WHY. Pipeline oracles used to address a FILE, while a source is a SET of files whose
# layout changes, and changes by a SILENT action. Two measured failures:
#   - a journal rotation moved the monthly journals into archive/ => DONE.md was left with 0
#     closure lines against 1261 in the archives; 15 places went blind, including a gate
#     inside the quality-gates run;
#   - a split of the tech-debt inventory created tech-debt/P*.md => a check read the index,
#     saw 1.3% of the corpus, and stayed blind for 71 days.
# Both times it was not a line that broke but the world around it. The resolver keeps the
# layout in one place and exposes it (`--layout`), so gates never grow a second copy of the rule.
#
# SECOND PROPERTY, JUST AS IMPORTANT: the window has an error state. A silent zero is not
# acceptable: "no work found" and "corpus not read" must differ by EXIT CODE, otherwise the
# consumer takes a channel failure for a fact.
#
# Usage:
#   planning-source.sh --layout                          - layout: <kind>\t<glob>, one per line
#   planning-source.sh --canon                           - entry shapes: <kind>\t<ERE>, one per line
#   planning-source.sh --catalog-root                    - absolute root of the <kind>/<SLUG>.md catalog
#   planning-source.sh <kind> sources                    - source paths, freshest first
#   planning-source.sh <kind> grep <ERE>                 - search across all sources of the kind
#   planning-source.sh <kind> entries [--since D] [--limit N]  - entries (dated kinds only)
#
#   kind: closures | tech-debt | bugs | backlog | epics | decisions
#
# Planning dir: env SOLO_KANBAN_PLANNING_DIR, else CLAUDE_PLUGIN_OPTION_PLANNING_DIR, else
# docs/planning (a relative value is resolved against the git top level of
# $CLAUDE_PROJECT_DIR or the cwd).
#
# Exit codes (contract; the consumer MUST tell 1 from 3):
#   0 - source healthy, result non-empty
#   1 - source healthy, no result  -> TRUSTED zero
#   3 - source UNHEALTHY (no files / no canonical entries) -> zero is UNTRUSTED
#   2 - usage error, INCLUDING an unknown kind
#
# An unknown kind gives 2, not an empty list with 0: otherwise the resolver itself becomes
# a source of the silent zero it exists to prevent.

set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(git -C "${CLAUDE_PROJECT_DIR:-$PWD}" rev-parse --show-toplevel 2>/dev/null)" \
    || REPO_ROOT="$(cd "${CLAUDE_PROJECT_DIR:-$PWD}" && pwd)"
PLANNING_DIR="${SOLO_KANBAN_PLANNING_DIR:-${CLAUDE_PLUGIN_OPTION_PLANNING_DIR:-docs/planning}}"
case "$PLANNING_DIR" in
    /*) ;;
    *) PLANNING_DIR="$REPO_ROOT/$PLANNING_DIR" ;;
esac

# Layout via `case`, NOT via `declare -A`: /bin/bash on macOS is 3.2, which has no
# associative arrays at all (`declare: -A: invalid option`), verified.
# Globs are relative to PLANNING_DIR. Declaration order = output order.
kind_globs() {
    case "$1" in
        closures)    printf '%s\n' 'DONE.md' 'archive/DONE-*.md' ;;
        # File-per-entry catalogs: one file per entry, no monolith.
        tech-debt)   printf '%s\n' 'entries/tech-debt/*.md' ;;
        bugs)        printf '%s\n' 'entries/bugs/*.md' ;;
        backlog)     printf '%s\n' 'entries/backlog/*.md' ;;
        # Epics are catalog entries; the epic charters stay in the planning root.
        epics)       printf '%s\n' 'entries/epics/*.md' ;;
        decisions)   printf '%s\n' 'DECISIONS.md' 'archive/DECISIONS-*.md' ;;
        *) return 1 ;;
    esac
}

# Canonical entry shape of a corpus. Empty => the kind has no entry shape and its health is
# measured by the presence of files, not by their content.
kind_canon_re() {
    case "$1" in
        closures)    printf '%s' '^- 20[0-9]{2}-[0-9]{2}-[0-9]{2} —' ;;
        tech-debt)   printf '%s' '^- \[P[1-5]\]' ;;
        bugs|backlog)
                     printf '%s' '^- \[(P[1-5]|S[1-3]|Critical|High|Medium|Low)\]' ;;
        epics)       printf '%s' '^- \[Epic\]' ;;
        # DECISIONS is kept as HEADINGS, not bullet entries - verified on a real file
        # (58 headings against 0 bullets). A first edition put the general entry contract
        # here, and the resolver declared a live corpus unhealthy.
        # The numeric qualifier `(N)` is a LIVE form, not an edge case: several decisions of
        # one day are told apart by it (`date (N) -`). Without it the canon is narrower than
        # the corpus, and the error goes TOWARD SILENCE: entries are undercounted => the file
        # falls below the coverage-gate threshold => the corpus stops being a corpus
        # silently (fail-open, the very class the gate exists against).
        decisions)   printf '%s' '^## 20[0-9]{2}-[0-9]{2}-[0-9]{2}( \([0-9]+\))? —' ;;
        *) return 1 ;;
    esac
}

# Dated kinds - only they support `entries` (a feed by date).
kind_is_dated() { [ "$1" = "closures" ]; }

usage() {
    sed -n '/^# Usage:/,/^# An unknown kind/p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
}

# Canonical shapes of all kinds, one per line. Like --layout, this exports the RULE: the
# consumer (the coverage gate) must ask, not keep a copy - a copy is the very mechanism of
# divergence the resolver exists to remove.
cmd_canon() {
    local k re
    for k in closures tech-debt bugs backlog epics decisions; do
        re=$(kind_canon_re "$k")
        [ -n "$re" ] && printf '%s\t%s\n' "$k" "$re"
    done
}

cmd_layout() {
    local k g
    for k in closures tech-debt bugs backlog epics decisions; do
        while IFS= read -r g; do
            [ -n "$g" ] && printf '%s\t%s\n' "$k" "$g"
        done < <(kind_globs "$k")
    done
}

collect_sources() {
    local kind="$1" g f
    while IFS= read -r g; do
        [ -n "$g" ] || continue
        # Freshest first within each glob: archive names are dated, sort -r gives descending
        # order. For single files the sort degenerates harmlessly.
        while IFS= read -r f; do
            [ -n "$f" ] && printf '%s\n' "$f"
        done < <(ls -1 "$PLANNING_DIR"/$g 2>/dev/null | sort -r)
    done < <(kind_globs "$kind")
}

# Source health: files exist AND (if the kind declares an entry shape) entries exist.
# 0 - healthy, 3 - not.
assert_source_healthy() {
    local kind="$1"
    # No mapfile: bash 3.2 does not have it.
    local -a sources=()
    local _line
    while IFS= read -r _line; do sources+=( "$_line" ); done < <(collect_sources "$kind")

    if [ "${#sources[@]}" -eq 0 ]; then
        echo "SOURCE '$kind' UNHEALTHY: no files in $PLANNING_DIR" >&2
        echo "  Expected: $(kind_globs "$kind" | tr '\n' ' ')" >&2
        return 3
    fi

    local canon
    canon=$(kind_canon_re "$kind")
    [ -z "$canon" ] && return 0

    local total
    total=$(grep -hcE "$canon" "${sources[@]}" 2>/dev/null | awk '{s+=$1} END{print s+0}')
    if [ "$total" -eq 0 ]; then
        echo "SOURCE '$kind' UNHEALTHY: 0 canonical entries in ${#sources[@]} file(s)." >&2
        echo "  Files: ${sources[*]}" >&2
        echo "  A zero result is UNTRUSTED - it is a channel failure, not an absence of work." >&2
        return 3
    fi
    return 0
}

cmd_sources() {
    local kind="$1"
    assert_source_healthy "$kind" || return 3
    collect_sources "$kind"
}

cmd_grep() {
    local kind="$1" pattern="${2:-}"
    if [ -z "$pattern" ]; then
        echo "planning-source.sh $kind grep: no pattern given" >&2
        usage >&2
        return 2
    fi
    assert_source_healthy "$kind" || return 3

    local -a sources=()
    local _line
    while IFS= read -r _line; do sources+=( "$_line" ); done < <(collect_sources "$kind")

    # Always -H: without a file name a match from an archive is indistinguishable from a current one.
    grep -niE -H "$pattern" "${sources[@]}"
    local grc=$?
    # grep exit codes are TOLD APART, not collapsed into 1. A prior form
    # `if grep; then return 0; fi; return 1` answered "zero is TRUSTED" even for a broken
    # pattern (grep exit 2) - a channel failure passed off as a trustworthy absence of
    # results, the very class the resolver exists against, reproduced inside it.
    case "$grc" in
        0) return 0 ;;
        1) echo "No matches. Source '$kind' is healthy (checked), zero is TRUSTED." >&2
           return 1 ;;
        *) echo "planning-source.sh $kind grep: grep rejected the pattern (code $grc) - no result obtained." >&2
           echo "  This is a usage error, NOT an empty result: check the ERE '$pattern'." >&2
           return 2 ;;
    esac
}

cmd_entries() {
    local kind="$1"; shift
    if ! kind_is_dated "$kind"; then
        echo "planning-source.sh $kind entries: entries of kind '$kind' are not dated - 'entries' is not applicable." >&2
        echo "  Dated kinds: closures. For the others use 'grep'." >&2
        return 2
    fi
    local since="" limit=""
    while [ $# -gt 0 ]; do
        case "$1" in
            --since) since="${2:-}"; shift 2 || return 2 ;;
            --limit) limit="${2:-}"; shift 2 || return 2 ;;
            *) echo "planning-source.sh entries: unknown argument '$1'" >&2; usage >&2; return 2 ;;
        esac
    done
    if [ -n "$since" ] && ! printf '%s' "$since" | grep -qE '^20[0-9]{2}-[0-9]{2}-[0-9]{2}$'; then
        echo "planning-source.sh entries: --since expects YYYY-MM-DD, got '$since'" >&2
        return 2
    fi
    if [ -n "$limit" ] && ! printf '%s' "$limit" | grep -qE '^[1-9][0-9]*$'; then
        echo "planning-source.sh entries: --limit expects a positive integer, got '$limit'" >&2
        return 2
    fi
    assert_source_healthy "$kind" || return 3

    local -a sources=()
    local _line
    while IFS= read -r _line; do sources+=( "$_line" ); done < <(collect_sources "$kind")

    # Sorting is EXPLICIT and stable: the order inside a file is not strictly descending
    # (measured: 3 violations in archives). `-s` keeps the original order for equal dates.
    local canon out
    canon=$(kind_canon_re "$kind")
    out=$(grep -hE "$canon" "${sources[@]}" 2>/dev/null | sort -t' ' -k2,2r -s)

    [ -n "$since" ] && out=$(printf '%s\n' "$out" | awk -v s="$since" '{ if ($2 >= s) print }')
    [ -n "$limit" ] && out=$(printf '%s\n' "$out" | head -n "$limit")

    if [ -z "$out" ]; then
        echo "No entries. Source '$kind' is healthy (checked), zero is TRUSTED." >&2
        return 1
    fi
    printf '%s\n' "$out"
    return 0
}

case "${1:-}" in
    --layout|layout) cmd_layout; exit 0 ;;
    --canon|canon)   cmd_canon; exit 0 ;;
    # Root of the file-per-entry catalog - absolute, with the same override as the sources:
    # the consumer (`plan.py`) keeps no copy of the planning-dir rule.
    --catalog-root|catalog-root) printf '%s\n' "${PLANNING_DIR}/entries"; exit 0 ;;
    -h|--help|help)  usage; exit 0 ;;
esac

KIND="${1:-}"
if ! kind_globs "$KIND" >/dev/null 2>&1; then
    echo "planning-source.sh: unknown kind '${KIND:-<empty>}'" >&2
    echo "  Known: closures tech-debt bugs backlog epics decisions" >&2
    usage >&2
    exit 2
fi
shift

case "${1:-}" in
    sources) shift; cmd_sources "$KIND" "$@" ;;
    grep)    shift; cmd_grep "$KIND" "$@" ;;
    entries) shift; cmd_entries "$KIND" "$@" ;;
    *) echo "planning-source.sh $KIND: unknown subcommand '${1:-<empty>}'" >&2; usage >&2; exit 2 ;;
esac
