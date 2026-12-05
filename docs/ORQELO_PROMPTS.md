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

## Prompt 4 — Dashboard views (tenant-dashboard), in three sessions

The port is big, so it's split: **4a** foundation + Posts + Accounts, **4b**
Composer + Media, **4c** Analytics, Import, Settings. Run them one after the
other (each builds on the last), after prompt 1 is merged.

Before 4a, put the reference implementation where the session can read it
(it can't see this repo otherwise):

```bash
git clone https://github.com/i-chehab/orqelo-social ~/social-studio-ref   # or: git -C ~/social-studio-ref pull
```

### Prompt 4a — foundation, Posts, Accounts

```
Goal: Social Studio screens inside tenant-dashboard, talking to the backend
proxy /api/social-studio/* (merged: feat/social-studio-proxy). This session
builds the foundation, the Posts screens and Accounts. Commits need my OK.

Reference implementation (read-only, do not copy its styling):
~/social-studio-ref/frontend/src  (Vue 3 + TS; views/, components/, lib/, api.ts,
i18n/ar.ts) and the API contract ~/social-studio-ref/docs/api/openapi.yaml.
Its paths are /api/v1/<rest>; through Orqelo they are /api/social-studio/<rest>
(same rest, same trailing slashes, same query strings).

Port the behaviour, rebuild the UI with tenant-dashboard's own kit (radix-vue
wrappers, Tailwind tokens, lucide icons), vue-i18n (en.json + ar.json under
socialStudio.*), vue-query, and the existing API client (cookie auth, CSRF,
X-Tenant-ID). Use logical Tailwind utilities (ms-/me-/ps-/pe-/start-/end-) so
Arabic RTL works. The Arabic strings in ~/social-studio-ref/frontend/src/i18n/ar.ts
are reviewed: reuse them.

1. Feature + routes: views under src/views/social-studio/, routes /social-studio/*
   via defineProtectedRoute with requiredFeature social_studio and permissions
   social_studio:read (pages), :write (compose/edit actions), :accounts (Accounts
   connect/disconnect). Nav section in src/config/navigation.ts. Hide write
   buttons when the user lacks :write; hide connect/disconnect without :accounts.
2. API service src/services/socialStudio/: generate types from openapi.yaml with
   openapi-typescript into a generated file (add an npm script and a CI check that
   it's current, like the reference's gen:api). Keep the reference's error shapes
   (DRF field errors, {detail}, 409 on publishing posts, 429 throttles).
3. Business time zone: port lib/tz.ts as is (it has tests; port them). All
   calendar days, times shown and times sent use GET /config/ `timezone`, not the
   browser's. Show the zone name next to times when it differs from the browser.
4. Posts: calendar (month), list with search q / account / status filters and
   bulk actions (POST /posts/bulk/), drawer with targets, retry, cancel,
   publish-now and the activity timeline (GET /posts/{id}/activity/). Drag a
   scheduled post to another day keeps its time of day (lib/tz sameTimeOnDay), and
   Shift+arrow keys do the same from the keyboard (not Alt: Alt+arrows is browser
   Back). The drawer is a modal: Esc closes, focus is trapped and returned.
   Attention banner + nav badge from GET /attention/ (failed / in TikTok inbox /
   needs reconnect in the last 7 days, waiting for approval, sent back), polled
   every 60 s while visible.
   Approval (when GET /config/ require_approval): "Waiting for approval" and
   "Sent back" tabs/badges, the drawer's approve / send-back-with-note panel for
   can_approve users (POST /posts/{id}/approve/, /reject/). Repeating posts:
   the drawer's "Repeats every N weeks" line with Stop repeating
   (POST /posts/{id}/stop-repeat/) and the link to the earlier copy; a marker
   on repeating posts in the calendar.
   Bulk edit for selected posts (POST /posts/bulk-edit/: shift_minutes,
   add_text, add/remove accounts; dry_run for the preview, then apply; show
   each skipped post with its reason). Holidays on the calendar: port
   lib/seasons.ts with its tests and draw the sets from GET /config/
   calendar_seasons (Ramadan/Eid marked "approximate date").
   Plan-limit banner from attention.limits (80% / 100%, dismissable per
   limit, level and month, as components/LimitBanner.vue).
   Phones (< 760 px): tapping a calendar day lists its posts and notes under
   the grid with big tap targets; nav scrolls sideways; tables scroll inside
   their card. No horizontal page scroll at 390 px.
5. Accounts: list, usage (GET /usage/), connect via POST /connect/{provider}/
   with return_url = absolute URL of the Accounts page, then window.location to
   authorize_url. On return, read ?{provider}=connected&count=N&skipped=M or
   ?{provider}=error&reason=... (see AccountsView.vue REASONS), toast, and strip
   the query. Disconnect = DELETE /accounts/{id}/ (409 while a post is publishing:
   show the message). Show needs_reauth accounts with a Reconnect button.
   Providers: meta, linkedin, youtube, tiktok, x (X uses PKCE on the server;
   nothing different on your side).
   app.orqelo.com must be in Social Studio's ORQELO_RETURN_URL_HOSTS.
6. Per-tenant localStorage keys (calendar/list view, filters) go in
   TENANT_SCOPED_*_STORAGE_KEYS.
7. Port the reference unit tests for what you ported (tz, activity, attention,
   dates); add component tests in the repo's style. Run the dashboard's lint,
   type check, i18n coverage and ONB/a11y gates.

Out of scope here: Composer, Media, Analytics, Import, Settings (4b, 4c). Link
"New post" to /social-studio/compose even though it lands in 4b.

Report: files, gates, screenshots of calendar + drawer in en and ar, anything you
couldn't match.
```

### Prompt 4b — Composer, Media

```
Continue the Social Studio port (4a merged). Same rules as 4a: reference in
~/social-studio-ref/frontend/src, Orqelo's UI kit, vue-i18n socialStudio.*,
logical Tailwind for RTL, commits need my OK.

1. Media library (MediaView.vue, components/MediaLibrary.vue): upload with
   progress (multipart POST /media/, up to 1 GB video, 8 MB image; JPEG/PNG/MP4/
   MOV; the server re-measures and may answer 400), grid, kind/unused filters,
   search (?q=) and tag chips (GET /media/tags/, ?tag=), per-file rename/tags
   (PATCH /media/{id}/), select several and add tags (POST /media/bulk-tag/),
   delete (400 with a detail when the file is used in a post). The picker is a modal (Esc, focus trap).
2. Composer (ComposerView.vue + lib/compose.ts, platforms.ts, tiktok.ts,
   media.ts, snippets.ts): port lib/ files with their tests unchanged in
   behaviour. Keep ALL of these, they are platform rules, not style:
   - Per-platform checks before scheduling (mediaSpecProblem/checkPlatform):
     Instagram JPEG only, image ratio 4:5..1.91:1, reels 3 s-15 min/300 MB,
     stories 3-60 s/100 MB; Facebook reels >= 540x960; caption limits.
   - TikTok (required by TikTok's direct-post audit): show the creator's
     nickname/avatar from GET /accounts/{id}/tiktok-creator/ before posting;
     privacy level has NO default and must be picked from the creator's
     allowed options; comments/duet/stitch default OFF and are disabled when the
     creator has them off; max video duration from creator info; commercial
     content toggle with "Your brand" / "Branded content" and the label TikTok
     will show; branded content can't be private; the consent sentence (Music Usage
     Confirmation, plus the Branded Content Policy link when branded content is
     on), worded as in ComposerView.vue.
   - "Made with AI" checkbox (sends is_aigc / containsSyntheticMedia /
     is_ai_generated / made_with_ai via options).
   - X: count characters with lib/x.ts (links = 23, CJK/emoji = 2) against
     config x_max_chars; block links when config x_allow_links is false;
     1 video or 1 GIF alone, or up to 4 images.
   - Alt text per image (media_alt); LinkedIn link posts need a title; Instagram
     reel cover frame slider (cover_ms) for reels and single-video feed posts;
     Instagram first comment (only when config instagram_first_comment).
   - Repeat every N weeks + optional until date (repeat_weeks, repeat_until).
   - When config require_approval and not can_approve: the main button says
     "Submit for approval" and Publish now is hidden.
   - Saved text (snippets) menu; AI captions (POST /ai/captions/; 503 detail is
     user-facing, e.g. budget used up / not turned on).
   - Schedule in the business time zone, "next free slot" from GET /queue/next/,
     preview per platform (components/PostPreview.vue).
   - "Best time" button next to the date (GET /queue/best/): set the time and
     show why (source best_time: day + hour + average interactions, in the
     shown time zone; source queue: "not enough data, next posting time").
   - Crop an image before posting (components/CropDialog.vue + lib/crop.ts
     with tests): 1:1, 4:5, 9:16, 16:9, 1.91:1, zoom and position; the result
     is uploaded as a new JPEG and replaces the image, keeping its alt text.
   - Editing a post that has started publishing is locked (the reference's
     `locked`).
3. Tests: port compose/tiktok/platforms/media tests; component tests for the
   TikTok section (no default privacy, interactions off, consent text present).

Report: files, gates, screenshots (composer en/ar, TikTok section), gaps.
```

### Prompt 4c — Analytics, Import, Settings

```
Finish the Social Studio port (4b merged). Same rules as before.

1. Analytics (AnalyticsView.vue): 7/30/90-day ranges, totals per platform
   (only metrics a platform reported; "not collected" for platforms without a
   fetcher), top posts, Best times card (GET /analytics/ best_times in the
   business time zone, with its "not enough posts" state), Export CSV
   (GET /analytics/export/ -> download the blob with the server's filename).
2. Import (ImportView.vue + lib/csv.ts): CSV bulk import with the preview and
   per-row errors from POST /import/ (commit=false previews, then commit=true), time zone defaulting to the
   business zone.
3. Settings (SettingsView.vue): posting queue slots (GET/PUT /queue/slots/),
   saved text (snippets CRUD), the Approval switch (PATCH /config/
   {require_approval}; shown when approvals_supported, editable when
   can_approve), business time zone display (it comes from the
   tenant's Orqelo settings; link there instead of editing it here).
4. Newer screens and pieces, same rules:
   - Problems page (GET /problems/): failures grouped by kind with the
     explanation and fix from lib/problems.ts, Reconnect / Edit / Retry.
   - Comments inbox (only when config comments_inbox): GET /comments/,
     reply, mark done, refresh; nav count from attention.comments_open.
   - Calendar notes (GET/POST/PATCH/DELETE /calendar-notes/) as bars in the
     month view, with the add/edit dialog.
   - Post templates: composer picker, "Save as template", /compose?template=,
     and the Settings list (GET/POST/PATCH/DELETE /templates/).
   - Link tracking in Settings (PATCH /config/ utm_domains, utm_campaign) and
     the composer's tracked-links hint + campaign field.
   - Analytics: comparison with the previous period and best post per
     platform (comparison, top_by_platform).
   - Analytics: "Hashtags that worked" (GET /analytics/hashtags/) and the
     Monthly reports card (GET/POST /reports/, download GET /reports/{id}/
     as a blob, DELETE; automatic switch via PATCH /config/
     monthly_report_language). Composer: hashtag chips from the same API.
   - Media: select several files -> "Schedule as N posts" dialog
     (POST /posts/bulk-create/ with dry_run for the preview times).
   - Settings: Link in bio editor (GET/PUT /bio/). The public page itself
     stays on Social Studio's host (/l/<slug>/); just link to public_url.
   - Settings: Holidays on the calendar (PATCH /config/ calendar_seasons,
     checkboxes, approvers only).
   - Settings: Export the workspace (GET/POST /exports/, poll while pending
     or running, Download = GET /exports/{id}/file/ -> window.location to
     its url). Approvers only.
   - Activity page (ActivityView.vue + lib/audit.ts): GET /activity/ with
     action / from / to / "only mine" filters and "Show older" (before
     cursor), Export CSV (GET /activity/export/). Link it from Settings.
5. Remove anything left from the reference that doesn't apply inside Orqelo
   (its own token handling, VITE_DEV_TOKEN, standalone login screen).
6. Full pass: i18n coverage (en + ar) for socialStudio.*, a11y gate, RTL
   screenshots of every Social Studio page, and a short e2e (Playwright or the
   repo's tool) that opens each page with the feature granted and checks it
   renders without console errors.

Report: files, gates, screenshots, and a list of every reference feature with
"ported / changed / dropped (why)".
```

## Follow-up A — approvals (servers-backend), after prompts 1–3 are merged

Social Studio can hold posts for approval, but only once Orqelo says who may
approve. Until then the setting is hidden and nothing changes.

```
Social Studio now supports approval before publishing. Orqelo needs to send
who can approve, and alert people. Commits need my OK.

1. New permission social_studio:approve (same pattern as the other three:
   seededRoleGrants, migration for global and per-tenant roles, RBAC matrix).
   Grants: super_admin, admin/Tenant Admin yes; user/Member and agent no.
2. In the Social Studio proxy's token, add the claim
     perms: the user's social_studio:* permissions, as a JSON array of strings,
            e.g. ["social_studio:read","social_studio:write","social_studio:approve"]
   Always send it (an empty array is fine). Extend the exact-claim-set test.
3. In the Social Studio webhook receiver, handle three new event types (today
   they're ignored with 200). Body data: post_id, author_id (Orqelo user id,
   string), author_name, caption_preview, scheduled_at, platforms; post.approved
   and post.rejected also carry approver_name and note.
     post.approval_requested -> in-app + email to users holding
                                social_studio:approve in that tenant
                                ("<author> sent a post for approval")
     post.rejected           -> in-app + email to author_id only
                                ("Your post was sent back: <note>")
     post.approved           -> in-app to author_id only
   Same DedupKey scheme (event id + user id), same text caps and HTML escaping,
   SendEmailForUser, en + ar strings. Link to /social-studio/posts?open=<post_id>.
4. Tests for each type, including: an author who isn't in the tenant any more
   gets nothing and the event still returns 200.
Run the usual gates (RBAC-001/002/007, census, secret inventory, i18n coverage).
```

## Follow-up B — plan limit alerts (servers-backend), with Prompt 5

Only useful once Orqelo sends the `limits` claim (Prompt 5). The app already
shows a banner at 80% and 100%; this lets Orqelo email the owner too.

```
Social Studio now sends two more webhook types. Commits need my OK.

In the Social Studio webhook receiver, handle:
  plan.limit_near     data: key, used, limit, period
  plan.limit_reached  data: key, used, limit, period
key is accounts | posts_per_month | ai_captions_per_month; period is "YYYY-MM"
(UTC) or "" for accounts. Each is sent once per key, level and month.
Send in-app + email to tenant admins (same DedupKey scheme as the other types,
en + ar strings), with a link to the tenant's plan / billing page:
  near:    "Social Studio: <used> of <limit> <thing> used this month"
  reached: "Social Studio: your plan's <limit> <thing> are used up"
Tests for both types and for an unknown key (log, 200, no alert).
Run the usual gates.
```

## Later (after the replace-vs-add-on decision)
- **Prompt 5 — Plan limits, billing and tenant lifecycle**: map plans to the
  `limits` claim; if it's a paid add-on, the Stripe item + the missing webhook
  sync + purchase UI; and the suspend / resume / delete calls (integration plan
  §5), which hang off the same billing and tenant events.
- **Prompt 6 — Replace the old scheduler** (only if you choose replace).
