# Review checklists by competency

Each domain reviewer reads **only its own section**. Add project-specific axes to the project's own
rule files; this file is the generic baseline. Every axis is a question to answer from the code,
not a pattern to grep for.

**correctness:**
- Does each changed function do what its name, docs and callers assume (inputs, outputs, edge cases: empty, nil/null, zero, max, duplicates)?
- Are errors handled rather than ignored or swallowed; are they wrapped with context; does a failure leave state half-written?
- Off-by-one, inverted conditions, wrong operator precedence, shadowed variables, unchecked type assertions or casts.
- Do changed signatures or semantics break any caller (grep ALL call sites, not just the module)?
- Resource lifecycle: files, connections, handles, goroutines/threads/timers closed or cancelled on every path.

**security:**
- Authentication and authorization on every new or changed entry point; ownership filter on every query touching user-owned data.
- Untrusted input reaching a query, shell, path, template, URL fetch or deserializer without validation or parameterization (injection, traversal, SSRF).
- Secrets, tokens, personal data in logs, errors, URLs or committed files; full tokens logged instead of a prefix.
- Cryptography and session handling: password hashing, token lifetime, comparison in constant time, cookie flags.
- New dependencies and their provenance; permissions widened without need.

**performance:**
- Queries or calls inside loops (N+1); missing pagination or limits on unbounded results; missing indexes for new filters.
- Work repeated per request that could be cached or hoisted; large allocations or copies on hot paths.
- Blocking calls on latency-sensitive paths; missing timeouts.
- Frontend: needless re-renders, unbounded lists, duplicate fetches.

**architecture:**
- File or module growing past the project's size limits; catch-all modules.
- Layering and dependency direction respected; no inline construction of collaborators that should be injected.
- Abstractions justified by more than one use (no single-implementation interfaces without a reason, no speculative flexibility).
- Duplication that encodes ONE decision and must change together vs. incidental similarity (leave the latter).
- Deprecated paths used instead of the supported layer.

**data-migrations:**
- Migration is reversible or its one-way nature is stated; safe on existing rows (defaults, NOT NULL, backfills); safe to run while the old code is still serving.
- Locks and table rewrites on large tables; index creation strategy.
- Data-access code matches the new schema; constraints back the invariants the code assumes (uniqueness, foreign keys).
- Ownership/tenant columns present and filtered in every new query.

**resilience:**
- Every external call has a timeout, bounded retry with backoff, and a defined behaviour on failure.
- Mutating operations are idempotent or deduplicated; repeated delivery of a message or request is safe.
- Shared state, goroutines/threads/async tasks: races, lock ordering, unbounded queues, leaked workers.
- Graceful shutdown drains in-flight work; health checks reflect real readiness.
- Fallbacks that silently disable a protection (fail-open) without an observable signal.
- New failure modes have logs/metrics that would reveal them.

**tests:**
- Do tests assert behaviour or only mirror the implementation; would they fail if the feature broke?
- Edge cases and error paths covered; no tests that pass vacuously (empty loops, swallowed assertions, mocks that return what the code expects by construction).
- Determinism: no sleeps, wall-clock, ordering or shared-state dependence; fixtures isolated.
- Deleted or weakened assertions and skipped tests in the diff.
- Test data and names match what the code under test actually does.

**interfaces:** (public API, wire contracts, UI)
- Response and request shapes match the documented contract and generated clients/types; error format consistent.
- Backward compatibility for existing consumers; versioning of breaking changes.
- UI: loading, empty and error states; accessibility basics; text and i18n handled the project's way; no duplicated fetches.
- Input validation at the boundary; output encoding.
