# Prompts for the Orqelo side

Run these in Claude Code on the Orqelo workspace, one at a time, in order. Each
one is self-contained (the session there can't see this repo). Review and merge
each before starting the next. Full background: `docs/ORQELO_INTEGRATION.md`.

None of these depends on the replace-vs-add-on decision. The feature key is
added off-ladder (no plan includes it), so nothing changes for tenants until
you grant it.

---

## Prompt 1 — Proxy to Social Studio (servers-backend)

```
Work in servers-backend/ only. Create a branch feat/social-studio-proxy.

Goal: an authenticated proxy so tenant-dashboard can call a separate service,
"Social Studio" (Django, runs on the private network at SOCIAL_STUDIO_URL), without
any CSP, cookie or CORS change.

Naming: "social" is already used (internal/social, /api/social, social_* keys).
Use social_studio / social-studio for everything new.

Build:
1. Feature key `social_studio`, NOT in FeatureMinPlan (off-ladder, like
   remove_branding_addon), so it's only granted by a tenant_feature_overrides row.
   Confirm it appears in GET /api/tenant/entitlements when granted (check
   Manifest.Set in internal/entitlements/resolution.go). Regenerate the
   frontend feature-key constants with cmd/dump-feature-keys if that's the flow.
2. Permissions social_studio:read, social_studio:write, social_studio:accounts:
   migration + seededRoleGrants (RBAC-002). Tenant Admin: all three.
   Member: read + write. Agent: none. Show me the grants before applying.
3. Route group /api/social-studio/* that forwards to SOCIAL_STUDIO_URL + /api/v1/*
   (same method, path suffix, query string, body, Content-Type). Middleware:
   SetTenantContext, RequirePlanFeature("social_studio"), and RequirePermission:
     GET -> social_studio:read
     POST/PUT/PATCH/DELETE -> social_studio:write
     /connect/* and DELETE /accounts/* -> social_studio:accounts
   authz.Declare every route (RBAC-001).
4. For each forwarded request, sign a new JWT (golang-jwt v5, HS256, secret
   SOCIAL_STUDIO_JWT_SECRET) and send it as Authorization: Bearer. Claims:
     sub: user ID as a STRING (the receiver rejects a numeric sub)
     tid: tenant ID (uint64 is fine)
     user_name: the user's display name
     name: tenant name
     tz: the tenant's IANA time zone (tenants.Timezone), e.g. "Asia/Beirut";
       omit if empty
     limits: {"accounts", "posts_per_month", "ai_captions_per_month"} — leave
       the object empty for now (empty = unlimited); we'll map plans later
     iss: SOCIAL_STUDIO_JWT_ISSUER (default "orqelo")
     aud: SOCIAL_STUDIO_JWT_AUDIENCE (default "orqelo-social")
     exp: now + 60s, iat: now
   Never forward the user's own cookies or Authorization header.
5. Forward X-Request-ID (ctxutil request id) and log it (OBS-002, zap).
6. Stream request bodies (multipart video uploads, up to ~1 GB) instead of
   buffering; use a client timeout suitable for uploads. Pass the upstream status
   and JSON body through unchanged (don't wrap in the response envelope). Return
   502 in the standard envelope if Social Studio is unreachable.
7. Audit (COMP-003): log connect and account-delete calls via AuditService.
8. Declare SOCIAL_STUDIO_URL, SOCIAL_STUDIO_JWT_SECRET, SOCIAL_STUDIO_JWT_ISSUER,
   SOCIAL_STUDIO_JWT_AUDIENCE in internal/secretsinventory/inventory.go (SEC-001).
   If SOCIAL_STUDIO_URL or the secret is empty, the routes return 503 — never
   pass open.
9. Tests: permission matrix per role, feature gate (403/upgrade when off),
   token claims (decode and assert sub is a string, exp ~60s), request-id
   forwarding, upstream-down 502, streaming of a large body (httptest server).
   Run the repo's gates that touch these areas (authz, secret inventory,
   correlation, RLS if you added tables).

Don't change CSP, CORS, cookies, or anything under internal/social/.
Don't commit secrets. When done, list files changed, gates run and results,
and anything you couldn't verify.
```

---

## Prompt 2 — Webhook receiver and owner alerts (servers-backend)

```
Work in servers-backend/ only. Branch feat/social-studio-webhooks.

Goal: receive signed events from Social Studio and alert the tenant's admins.

1. Public route POST /webhooks/social-studio (add it to
   internal/authz/public_routes.go; /webhooks/ is already CSRF-exempt).
2. Verify with the existing INT-004 v2 verifier (internal/webhookobs/contract.go,
   VerifyV2) using SOCIAL_STUDIO_WEBHOOK_SECRET, 5-minute tolerance. Sender headers:
     X-Webhook-Signature-V2: t=<unix>,v2=<hex HMAC-SHA256(secret, "<t>.<raw body>")>
     X-Webhook-Signature-V2-Previous: same with the previous secret, only while rotating
     X-Webhook-Timestamp, X-Webhook-Event-Id (stable across retries),
     X-Webhook-Delivery-Id (new per attempt), X-Webhook-Event-Type
   FIRST check contract.go: if the real header name for the previous-secret
   signature is not "X-Webhook-Signature-V2-Previous", tell me the exact name.
   Empty secret = reject everything (fail closed). Bad signature = 401.
3. Body: {"id": uuid, "type": str, "created_at": iso, "tenant_id": int, "data": {...}}
   Types: post_target.published, post_target.failed, post_target.in_inbox,
   account.needs_reauth, account.removed (data.reason "platform_data_deletion":
   the person asked Meta to delete their data). data has post_id, target_id, platform, account_name,
   caption_preview, error, external_url (targets) or account_id, platform,
   account_name, status (accounts). Unknown types: 200 and ignore.
4. Dedupe on X-Webhook-Event-Id with a unique row in webhook_events
   (tenant, provider "social_studio", event_id); a duplicate returns 200 without
   side effects. Check the tenant exists and is active.
5. Alerts, copying AIBudgetAlertService.sendAlert
   (internal/services/ai_budget_alert_service.go:171-240): tenant admins
   (tenant_admin/admin/owner), DedupKey = event id.
     post_target.failed     -> email + in-app ("Post failed on <platform> <account>: <error>")
     account.needs_reauth   -> email + in-app ("Reconnect <platform> <account>")
     account.removed        -> in-app ("<platform> <account> was removed at the owner's request")
     post_target.in_inbox   -> in-app only ("Finish posting in the TikTok app")
     post_target.published  -> in-app only
   Add en + ar text for these notifications wherever notification copy lives.
   Link target in the notification: /social-studio/posts?open=<post_id> or
   /social-studio/accounts.
6. Declare SOCIAL_STUDIO_WEBHOOK_SECRET in the secrets inventory. Log with
   request id; never log the body's error text at more than info.
7. Tests: valid signature, bad signature, stale timestamp, previous-secret
   signature during rotation, duplicate event id, unknown tenant, each type's
   notification (mock email/notification services).

When done, list files changed, gates run and results, and the confirmed
previous-signature header name.
```

---

## Prompt 3 — AI caption endpoint (servers-backend)

```
Work in servers-backend/ only. Branch feat/social-studio-ai.

Goal: let Social Studio generate captions through Orqelo's LLM layer so usage is
metered per tenant (model_usage_logs) and budgets apply.

1. Route POST /api/internal/social-studio/ai/caption, declared with
   authz.Declare as a shared-secret internal route.
   Auth: Authorization: Bearer <SOCIAL_STUDIO_AI_KEY>, constant-time compare.
   Empty SOCIAL_STUDIO_AI_KEY = 503 for every call. Do NOT copy the
   pass-open behaviour of INTERNAL_WEBHOOK_KEY.
2. X-Tenant-ID header: must parse to a uint64 > 0, the tenant must exist, be
   active, and have the social_studio feature (TenantHasFeature). Tenant 0 must
   be refused: it bypasses TEN-009, entitlement and residency in the router.
   Set the tenant context so RLS and routing see it. Read X-Request-ID.
3. Request JSON: {"system": str, "messages": [{"role": "user", "content": str}],
   "max_tokens": int (cap it, e.g. 2000)}. Validate sizes.
4. Call generationPipeline.ChatCompletion inside auxgate.Run with a new CallType
   "social_studio_caption", the tenant ID and plan. Respect the ai_inference
   kill switch. The model is chosen by Orqelo's routing; the caller sends none.
5. Response 200: {"data": {"content": str, "model": str,
   "usage": {"prompt_tokens": int, "completion_tokens": int}}}.
   Errors: tenant AI budget exhausted -> HTTP 402 (the caller shows "AI budget
   used up"); kill switch / provider down -> 503; bad input -> 400.
   If the budget enforcer already maps to a different status, keep 402 for this
   route anyway and tell me.
6. Add the QUAL-001 census line (scripts/qual001-ladder-coverage.txt) and make
   ci-check-guardrail-order pass. Declare SOCIAL_STUDIO_AI_KEY in the secrets
   inventory.
7. Tests: missing/wrong key, empty key config, tenant 0, tenant without the
   feature, budget exhausted -> 402, kill switch -> 503, happy path writes a
   model_usage_logs row with the tenant id.

When done, list files changed, gates run and results.
```

---

## Later (after the replace-vs-add-on decision)

- **Prompt 4 — Dashboard views** (tenant-dashboard): views, routes, nav, i18n
  and an API service for `/api/social-studio/*`. I'll write it from this repo's
  screens once prompt 1 is merged, so it matches the real proxy.
- **Prompt 5 — Plan limits, billing and tenant lifecycle**: map plans to the
  `limits` claim; if it's a paid add-on, the Stripe item + the missing webhook
  sync + purchase UI; and the suspend / resume / delete calls (integration plan
  §5), which hang off the same billing and tenant events.
- **Prompt 6 — Replace the old scheduler** (only if you choose replace).
