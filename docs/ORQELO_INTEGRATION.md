# Orqelo integration plan

Ready-to-run prompts for each step: [ORQELO_PROMPTS.md](ORQELO_PROMPTS.md).

What Orqelo has to build so that this service (working name **Social Studio**)
runs inside Orqelo. It is based on `ORQELO_FACTS.md` (2026-12-04). Paths such as
`SB/…` and `TD/…` refer to that file's abbreviations (`servers-backend/`,
`tenant-dashboard/`).

Parts marked **(decision)** depend on whether Social Studio replaces Orqelo's
existing scheduler (`SB/internal/social/feed/`, `social_scheduled_posts`) or sits
next to it. Everything else is needed either way.

## Naming

"social" is taken in Orqelo (package, tables, `/api/social`, `/social/*`,
`social_*` keys, `social:templates:*`). Use **`social_studio`** everywhere on the
Orqelo side:

| Thing | Name |
|---|---|
| Feature key | `social_studio` |
| Permissions | `social_studio:read`, `social_studio:write`, `social_studio:accounts` |
| Backend route group | `/api/social-studio/*` |
| Dashboard routes | `/social-studio/*` |
| i18n keys | `socialStudio.*` |
| Env vars | `SOCIAL_STUDIO_*` |

## Architecture (recommended)

```
tenant-dashboard (native Vue views)
   │ cookie auth, CSRF, X-Tenant-ID          ← unchanged Orqelo client
   ▼
Orqelo backend  /api/social-studio/*         ← new proxy: gates + mints a token
   │ Authorization: Bearer <60-second JWT>, X-Request-ID
   ▼
Social Studio API (this repo, private network)
   │ signed webhooks (INT-004 v2)
   ▼
Orqelo backend  /webhooks/social-studio      ← new receiver: email + in-app alert
```

Why: Orqelo blocks framing and new browser origins in four places (nginx,
ingress, backend, `index.html`), and its `__Host-` cookies can't reach another
host. A server-side proxy needs none of those changes, and the browser never
holds a Social Studio token.

Two things must still be public on the Social Studio side:
- the OAuth callbacks `/oauth/{meta,linkedin,youtube,tiktok}/callback`, which the
  platforms redirect the user's browser to (e.g. `https://studio.orqelo.com/oauth/...`);
- media files (`MEDIA_PUBLIC_BASE_URL`), because Instagram and TikTok fetch them
  by URL. Use a separate R2 bucket with public read, not Orqelo's buckets.

## Orqelo backend work

### 1. Proxy `/api/social-studio/*` → Social Studio `/api/v1/*`
- `authz.Declare` every route (RBAC-001); add `RequirePlanFeature("social_studio")`
  and `RequirePermission`:
  - `GET` → `social_studio:read`
  - `POST/PUT/PATCH/DELETE` on posts, media, import, queue → `social_studio:write`
  - `/connect/*` and `DELETE /accounts/*` → `social_studio:accounts`
- Mint a token per request (golang-jwt v5, HS256, secret
  `SOCIAL_STUDIO_JWT_SECRET` = this service's `ORQELO_JWT_KEY`):

  | Claim | Value |
  |---|---|
  | `sub` | user ID **as a string** (PyJWT rejects a numeric `sub`) |
  | `tid` | tenant ID (integer is fine) |
  | `user_name` | the user's display name (shown in the post activity log) |
  | `name` | tenant name |
  | `tz` | the tenant's IANA time zone (`tenants.Timezone`), e.g. `Asia/Beirut` |
  | `limits` | `{"accounts", "posts_per_month", "ai_captions_per_month"}` from the plan; omit a key for unlimited |
  | `iss` | `ORQELO_JWT_ISSUER` (default `orqelo`) |
  | `aud` | `ORQELO_JWT_AUDIENCE` (default `orqelo-social`) |
  | `exp` | now + 60 s |

- Forward `X-Request-ID` (this service echoes it and logs it on every line).
- Stream multipart bodies for `/media/` and `/import/` (videos up to the
  platform limits; check nginx `client_max_body_size` on the Orqelo side).
- Responses are DRF JSON, not Orqelo's envelope. Either pass them through and
  read them as-is in the dashboard service, or wrap them in the proxy; pick one.

### 2. Webhook receiver `POST /webhooks/social-studio`
- Public route in `SB/internal/authz/public_routes.go`; the `/webhooks/` prefix is
  already CSRF-exempt.
- Verify with the existing `VerifyV2` (`SB/internal/webhookobs/contract.go`) and
  `SOCIAL_STUDIO_WEBHOOK_SECRET`. Social Studio sends:
  `X-Webhook-Signature-V2: t=<unix>,v2=<hex>` over `"<t>.<raw body>"`,
  `X-Webhook-Signature-V2-Previous` while rotating, `X-Webhook-Timestamp`,
  `X-Webhook-Event-Id` (stable across retries), `X-Webhook-Delivery-Id`,
  `X-Webhook-Event-Type`.
  **Check** that the `-Previous` header name matches `contract.go`; this side
  followed the fact sheet's description.
- Dedupe on `X-Webhook-Event-Id` with a unique row in `webhook_events`
  (tenant, provider `social_studio`, event_id). Answer 2xx for duplicates.
- Body: `{"id", "type", "created_at", "tenant_id": <int>, "data": {...}}`. Types:
  `post_target.published`, `post_target.failed`, `post_target.in_inbox`,
  `account.needs_reauth`, `account.removed` (`data.reason`:
  `platform_data_deletion`, when the person asked Meta to delete their data).
  Also `plan.limit_near` / `plan.limit_reached` (`data`: `key` = accounts |
  posts_per_month | ai_captions_per_month, `used`, `limit`, `period` "YYYY-MM"
  UTC or "" for accounts). Sent once per key, level and month, only when the
  `limits` claim sets that key. Good place for an upgrade nudge.
- Notify the tenant admins by copying `AIBudgetAlertService.sendAlert`
  (`SB/internal/services/ai_budget_alert_service.go:171-240`): email + in-app,
  `DedupKey` = event ID. Suggested rules: always for `failed` and
  `needs_reauth`; `in_inbox` in-app only; `published` nothing (or in-app).
- WhatsApp to owners doesn't exist in Orqelo yet; leave it for later.

### 3. AI captions endpoint `POST /api/internal/social-studio/ai/caption`
Lets this service use Orqelo's LLM layer instead of its own Anthropic key, so
usage lands in `model_usage_logs` and tenant budgets apply. This service already
has the client (`AI_PROVIDER=orqelo`, `ORQELO_AI_URL`, `ORQELO_AI_KEY`).
- Auth: `Authorization: Bearer <SOCIAL_STUDIO_AI_KEY>`, compared in constant
  time. **Fail closed when the env var is empty**: don't copy
  `INTERNAL_WEBHOOK_KEY`, which passes open.
- `X-Tenant-ID` must be > 0 and the tenant must have `social_studio`. Tenant 0
  bypasses the noisy-neighbour, entitlement and residency rungs, so refuse it.
- Request: `{"system": str, "messages": [{"role": "user", "content": str}], "max_tokens": int}`.
- Run `generationPipeline.ChatCompletion` inside `auxgate.Run` with a new
  `CallType` (e.g. `social_studio_caption`). Respect the `ai_inference` kill
  switch, and add the QUAL-001 census line.
- Response: `{"data": {"content", "model", "usage": {"prompt_tokens", "completion_tokens"}}}`.
- Errors: **402 when the tenant's AI budget is used up** (this service shows "AI
  budget used up"); 429/5xx mean busy. If Orqelo's budget error uses another
  status, change the mapping in `apps/ai/llm.py`.

### 4. Entitlement, permissions and billing
- Feature key `social_studio`:
  - **(decision)** add-on: off-ladder key (not in `FeatureMinPlan`), granted by a
    `tenant_feature_overrides` row, like `remove_branding_addon`;
  - **(decision)** plan feature: add it to `FeatureMinPlan` at a tier.
  - Either way, confirm it shows up in `GET /api/tenant/entitlements`.
- Permissions: a migration plus `seededRoleGrants` (RBAC-002). Tenant Admin gets
  all three; Member gets `read` and `write` (your call); Agent gets none.
- If it's a paid add-on, copy `SB/pkg/billing/branding_addon.go` with
  `STRIPE_SOCIAL_STUDIO_ADDON_PRICE_ID`, **and** build the missing pieces that
  branding also lacks: the caller of the toggle, the Stripe webhook leg that
  revokes the override when the subscription item goes away, and a purchase UI.

### 5. Tenant lifecycle calls
Orqelo calls this service with `Authorization: Bearer <SOCIAL_STUDIO_INTERNAL_KEY>`
(this service's `ORQELO_INTERNAL_KEY`):
- add-on cancelled, tenant suspended or delinquent → `POST /api/internal/tenants/{tid}/suspend/`
- add-on back on → `POST /api/internal/tenants/{tid}/resume/`
- tenant deleted → `DELETE /api/internal/tenants/{tid}/` (202, runs in the background)
- data request / tenant leaving → `POST /api/internal/tenants/{tid}/export/`
  (`{"include_media": true}`; 202 with `id`), then poll
  `GET /api/internal/tenants/{tid}/export/{id}/` until `status` is `ready` and
  hand over `download_url` (valid 15 minutes; ask again for a fresh one; the
  file is kept 7 days). Do this before calling DELETE.

Call them from the same places that change the `social_studio` override or delete
a tenant, through an outbox or retry, since they must not be lost.

### 6. Repo gates
- Declare every new env var in `SB/internal/secretsinventory/inventory.go`
  (SEC-001): `SOCIAL_STUDIO_URL`, `SOCIAL_STUDIO_JWT_SECRET`,
  `SOCIAL_STUDIO_WEBHOOK_SECRET`, `SOCIAL_STUDIO_AI_KEY`,
  `SOCIAL_STUDIO_INTERNAL_KEY`, and the Stripe price ID
  if used. None of them goes in a `VITE_*` variable.
- Any new Orqelo table: RLS policy in the same migration plus a WF-001 line.
- Audit log (COMP-003) for connect/disconnect account actions in the proxy.
- Update the residency claim register (REG-001): Social Studio stores OAuth tokens
  (encrypted) and media.

## Dashboard work (tenant-dashboard)
- New views under `TD/src/views/social-studio/`, routes via
  `defineProtectedRoute` with `requiredFeature: social_studio` and the
  permissions above, and a nav section in `TD/src/config/navigation.ts`.
- Port this repo's screens (Posts calendar/list + drawer with activity, Composer,
  Accounts, Media, Analytics, Import, Settings/queue) onto Orqelo's own UI kit
  (radix-vue wrappers, Tailwind tokens, lucide icons), vue-i18n (`en.json`,
  `ar.json`) and vue-query. Prefer logical Tailwind utilities (`ms-`/`me-`/`ps-`)
  so RTL works.
- The Arabic strings in `frontend/src/i18n/ar.ts` can move into `ar.json`.
- Any per-tenant localStorage key goes in `TENANT_SCOPED_*_STORAGE_KEYS`.
- **(decision)** If replacing: hide `/social/scheduler` behind the new feature
  and migrate `social_scheduled_posts`; Social Studio has no X (Twitter) adapter
  yet.

## Deployment
- Database: a **separate database** with its own owner role (Django migrations
  need ownership; Orqelo's database enforces RLS and non-owner roles). The same
  cluster is fine.
- Redis: **its own** instance with `maxmemory-policy noeviction` and AOF (see
  `docker-compose.yml`). Never Orqelo's LRU cache Redis. The worker logs a
  warning at startup if the broker can evict keys.
- Same Docker network as Orqelo's backend; only the OAuth callbacks and the
  media bucket are public.
- `ORQELO_RETURN_URL_HOSTS=app.orqelo.com` so OAuth sends users back to the
  dashboard.

## What this repo already did for this plan
- Webhooks use the INT-004 v2 headers, with secret rotation via
  `ORQELO_WEBHOOK_SECRET_PREVIOUS`; `tenant_id` is sent as a number.
- Accepts integer `tid`, and the optional `user_name` claim (stored on activity).
- `X-Request-ID` is kept or generated, returned, and logged on every line.
- `AI_PROVIDER=orqelo` client for the endpoint in §3.
- Compose Redis runs with `noeviction` + AOF.
- Suspend / resume / delete endpoints for §5, and Meta's data-deletion callback
  (`/oauth/meta/data-deletion`, sends `account.removed`).
- Disconnect revokes access at YouTube, TikTok and Meta where safe.
