---
id: USERS-ME-LAST-LOGIN
slug: users-me-last-login
stream: API
type: feature
status: complete
created_at: 2026-04-12
updated_at: 2026-04-13
based_on:
  - requirements.md
  - research.md
---

# Specification: Add `last_login_at` to `/users/me`

**Version:** 1.0
**Status:** Implemented

## Summary

Surface the existing `users.last_login_at` column on the authenticated profile endpoint as an ISO-8601 timestamp (or `null`). Single-handler, additive change.

## Requirements Coverage

| Requirement / Criterion | Covered by |
|---|---|
| Field present in `/users/me` | `dto.UserMe.LastLoginAt`, handler assignment |
| ISO-8601 UTC format | Standard `*time.Time` JSON marshalling (RFC 3339) |
| `null` for never-logged-in users | Pointer + no `omitempty` |
| OpenAPI updated | `openapi/users.yaml` patch |
| Tests cover present/null/format | `dto_test.go`, `handler_test.go` |

## Current State

- **Code:** `internal/api/users/handler.go` builds `dto.UserMe` from `db.User`. `dto.UserMe` already exposes `created_at`, `updated_at`, `email_verified_at`.
- **Data:** `users.last_login_at TIMESTAMPTZ NULL` exists since auth-v3. Populated by `auth/login.go` on each successful login.
- **Tests:** `dto_test.go` and `handler_test.go` cover existing fields with table-driven cases.
- **Docs:** `openapi/users.yaml` declares the `UserMe` schema.

## Design Premises

| Premise | Confirmed by | Class | If wrong |
|---|---|---|---|
| `last_login_at` is written on every successful login, not only on first login | `auth/login.go:57` sets it unconditionally before issuing the session | code-read | the field shows the first login, not the last — misleading "last seen" |
| No other consumer deserializes `UserMe` strictly (rejecting unknown fields) | grep for `UserMe` across the whole repository: only the handler, its tests, and the generated frontend SDK | call-path-traced | an additive field breaks a strict client |
| Legacy users with `NULL` are a minority that the UI can show as "never" | frontend owner confirmed the empty state exists in the profile mock | assumed | many profiles show "never"; UI copy may need a follow-up — carried in Open Questions |

## Target Design

`dto.UserMe` gains one field, `LastLoginAt *time.Time`, mapped 1:1 from `db.User.LastLoginAt` in the existing handler. OpenAPI schema gains one property. No service-layer change. No new package, no new helper.

## API Contracts

### GET /users/me

- **Auth:** existing user session.
- **Ownership:** unchanged — endpoint always returns the calling user.
- **Request:** unchanged.
- **Response:** existing `UserMe` shape plus:

  ```json
  {
    "last_login_at": "2026-04-12T18:34:11Z"
  }
  ```

  Or `"last_login_at": null` for users who have never logged in.
- **Errors:** unchanged.

## Data Model / Migrations

Not applicable. Column exists and is populated.

## Component Architecture

- `internal/api/users/dto.go` — add `LastLoginAt *time.Time \`json:"last_login_at"\`` to `UserMe`.
- `internal/api/users/handler.go` — assign `out.LastLoginAt = user.LastLoginAt` after existing assignments.
- `openapi/users.yaml` — add `last_login_at` property to `UserMe` schema.

## Security Design

- [x] Ownership validation required — already enforced by `RequireAuth` middleware on `/users/me`.
- [x] Input validation — not applicable, read-only field.
- [x] Sensitive data not logged — `last_login_at` is not PII per privacy policy section 3.2.
- [x] Rate limiting — inherited from existing endpoint, no change.
- [x] Auth/RBAC path defined — unchanged.

## Invariants

- [x] Field is always present in the response — `null` or ISO-8601, never missing.
- [x] Field is read-only — no PATCH path exposes it.
- [x] Existing clients that ignore unknown fields keep working — additive change.

## Edge Cases

1. User has never logged in → `last_login_at: null`.
2. User just logged in this request → `last_login_at` reflects the prior login, not the current one (the column is updated *after* the response is built for the auth handler, not for `/users/me`).
3. Timezone — column is `TIMESTAMPTZ`, output is UTC `Z` suffix.

## Impact Analysis

- **Affected modules:** `internal/api/users/`, `openapi/`.
- **Breaking changes:** none (additive).
- **New dependencies:** none.
- **Risks:** none material. Clients with strict schema validation must regenerate from the updated OpenAPI — coordinated with frontend.

## Rollout / Rollback

- **Rollout:** Standard deploy. Frontend ticket FE-2104 picks up the field next sprint.
- **Rollback:** Revert single PR — clients ignore the missing field.
- **Feature flag:** none.

## Observability

- **Logs:** unchanged.
- **Metrics:** unchanged.
- **Alerts:** unchanged.

## Deep Review

- **Required by the Step Matrix (type x size):** yes (`feature` / small is `deep-review -> write-tests`).
- **Tests will be written (a test file or new test declarations):** yes -> review is required.
- **Decision:** required. Ran after `implement`, before `write-tests`; verdict `pass` (one nit dropped), recorded in `review-verdict.json`.

## Open Questions

- [x] Should the field be omitted when null, or always present? → Always present per research decision; matches frontend preference.
- [x] Share of legacy users with `NULL` (premise 3, `assumed`) → not measured; UI shows "never" and the frontend owner accepted that. Revisit only if support reports confusion.
