# 0002. Sign the per-transaction access context

**Status:** accepted

## Context

Row-level security needs to know who is asking. The API pools connections as one database role,
so the user has to be passed per transaction. The common pattern is
`SET LOCAL app.user_clearance = '3'`, read by the policy with `current_setting()`. Anything that
can run SQL as the app role, such as an injection bug or a future query builder that interpolates
input, can then set its own clearance.

## Decision

The API sets one custom setting per transaction, `rag.ctx`, to `base64(payload).hmac_sha256(payload)`.
The payload holds the username, clearance rank, departments, groups and an expiry 5 minutes out.

- `rag_ctx()` is a `SECURITY DEFINER` function owned by `rag_owner`. It reads the key from
  `rag_secrets`, verifies the HMAC and the expiry, and returns the payload, or `NULL` if any check
  fails.
- `rag_secrets` has RLS enabled with no policies and no grants, so `rag_app` can't read the key
  even if someone grants it access to the table later.
- The setting is transaction-local (`set_config(..., true)`), so it can't leak to the next request
  on a pooled connection.
- The seed job writes the key from `CONTEXT_SIGNING_KEY`. The API signs with the same value.

## Consequences

- SQL running as `rag_app` can't raise its own access: forging a context needs the key, which only
  the API process and the owner hold.
- The key is a secret to rotate: change `CONTEXT_SIGNING_KEY`, rerun the seed job, restart the
  API. Contexts signed with the old key stop verifying, which fails closed (empty results), not open.
- A compromised API process can still sign any context. RLS here protects against query bugs and
  SQL injection, not against an attacker with code execution in the API. That boundary is
  recorded in the [threat model](../security.md).

## Alternatives considered

- **Unsigned `SET LOCAL`.** Simple, but trusts every statement the app role runs.
- **One database role per user or per clearance level.** Strong isolation, but role management
  in Postgres doesn't scale to departments × groups, and connection pooling gets worse.
- **Verifying the user's JWT in SQL.** Ties the database to the identity provider's token format
  and key rotation. A short-lived internal context keeps those concerns in the API.
