# Integrations

How Social Studio connects to the outside world, and what each connection
needs on the server. For using the app, see [USER_GUIDE.md](USER_GUIDE.md).

| Doc | For |
|---|---|
| [SETUP.md](SETUP.md) | Step by step: create each platform's developer app and test with real accounts |
| [APP_REVIEW.md](APP_REVIEW.md) | What each platform's review asks for before real customers can connect |
| [ORQELO_INTEGRATION.md](ORQELO_INTEGRATION.md) | Running Social Studio inside Orqelo |
| [../deploy/RUNBOOK.md](../deploy/RUNBOOK.md) | Deploying and operating it |
| API reference | `<api>/api/docs/` (OpenAPI: `<api>/api/schema/`, also `docs/api/openapi.yaml`) |

All settings below are environment variables (see `.env.example`). Portal
menus and platform rules change: when a step here doesn't match, check the
platform's own docs.

---

## 1. How it fits together

```
 Browser (Vue app) ──► API (Django) ──► Worker (Celery) ──► Instagram / Facebook / TikTok
        │                 │   │                               YouTube / LinkedIn / X
        │                 │   └── PostgreSQL, Redis
        │                 └────── S3-compatible bucket (all media, reports, exports)
        └── sign-in: email, phone code, Google  ·  or a token from Orqelo
```

- People sign in to Social Studio directly, or arrive from Orqelo with an
  Orqelo token. Both work at the same time.
- Each social account is connected by OAuth from the **Accounts** page. The
  platform redirects back to `<api>/oauth/<provider>/callback`.
- The worker publishes at the scheduled time, retries what can be retried,
  and polls platforms that process video.

## 2. Social platforms

Every provider is off until its client ID and secret are set (the Connect
button then answers "not configured").

| Provider | Redirect URI to register | Settings | Notes |
|---|---|---|---|
| Meta (Facebook Pages + Instagram) | `<api>/oauth/meta/callback` | `META_APP_ID`, `META_APP_SECRET`, `META_OAUTH_REDIRECT_URI`, optional `META_LOGIN_CONFIG_ID`, `META_OAUTH_SCOPES`, `META_GRAPH_VERSION` | Data deletion URL: `<api>/oauth/meta/data-deletion`. Instagram must be a professional account linked to a Page. |
| LinkedIn | `<api>/oauth/linkedin/callback` | `LINKEDIN_CLIENT_ID`, `LINKEDIN_CLIENT_SECRET`, `LINKEDIN_OAUTH_REDIRECT_URI`, `LINKEDIN_API_VERSION` | Personal profiles. Company Pages need LinkedIn's Community Management API, then `LINKEDIN_ORGANIZATIONS=true`. |
| YouTube | `<api>/oauth/youtube/callback` | `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `YOUTUBE_OAUTH_REDIRECT_URI` | Google project with YouTube Data API v3. Uploads stay private until Google's API audit. |
| TikTok | `<api>/oauth/tiktok/callback` (https only) | `TIKTOK_CLIENT_KEY`, `TIKTOK_CLIENT_SECRET`, `TIKTOK_OAUTH_REDIRECT_URI` | Posts go to the TikTok app as drafts. After TikTok's audit: `TIKTOK_DIRECT_POST=true`. Photo posts need the media domain verified: `TIKTOK_PHOTOS=true`. |
| X | `<api>/oauth/x/callback` | `X_CLIENT_ID`, `X_CLIENT_SECRET`, `X_OAUTH_REDIRECT_URI`, `X_MAX_CHARS`, `X_ALLOW_LINKS` | OAuth 2.0 confidential client (PKCE). Pay-per-use API billed to you; posts with links cost more. |

Optional features that need extra platform permissions (each one off by default):

| Setting | Turns on | Needs |
|---|---|---|
| `ANALYTICS_META=true` | Instagram and Facebook numbers in Analytics | `instagram_manage_insights`, `pages_read_user_engagement` |
| `INSTAGRAM_FIRST_COMMENT=true` | First comment under Instagram posts | Instagram comment permission |
| `COMMENTS_INBOX=true` | Comments inbox (Facebook, Instagram, YouTube) | `instagram_manage_comments`, `pages_manage_engagement`, `youtube.force-ssl` |

After changing scopes, people must reconnect their accounts.

Tokens are encrypted at rest with `TOKEN_ENCRYPTION_KEYS` (Fernet keys,
comma-separated; the first one encrypts, all of them decrypt, so you can
rotate).

## 3. Media storage

Everything (uploads, thumbnails, crops, reports, exports) goes to an
S3-compatible bucket: AWS S3, Cloudflare R2, Backblaze B2, MinIO. The
servers keep nothing on disk.

| Setting | |
|---|---|
| `S3_ENDPOINT_URL`, `S3_REGION`, `S3_BUCKET`, `S3_ACCESS_KEY`, `S3_SECRET_KEY` | The bucket |
| `MEDIA_PUBLIC_BASE_URL` | Public address of the bucket. Platforms download media from here, so it must be reachable from the internet. |
| `S3_DIRECT_UPLOADS=true` | Browsers upload straight to the bucket (recommended for big videos) |

Bucket CORS for the app's origin: `PUT` (direct uploads) and `GET` (cropping
and video thumbnails of library files). Block public reads on `*/reports/*`
and `*/exports/*`; those are downloaded through short-lived links.

## 4. Sign-in providers

| What | Settings |
|---|---|
| App address and name | `STUDIO_APP_URL` (links in emails), `STUDIO_APP_NAME`, `STUDIO_SIGNUP` (false = invite only) |
| Session keys | `STUDIO_JWT_KEY` (32+ random bytes), `STUDIO_COOKIE_SECURE=true` in production |
| Email (confirmations, links, invitations, alerts) | `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `EMAIL_USE_TLS`, `DEFAULT_FROM_EMAIL`: any SMTP provider. Without `EMAIL_HOST`, emails are only printed in the worker log. |
| Phone codes by SMS | `OTP_CHANNEL=twilio_sms`, `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, and `TWILIO_FROM` or `TWILIO_MESSAGING_SERVICE_SID` |
| Phone codes by WhatsApp | `OTP_CHANNEL=whatsapp`, `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_TOKEN`, `WHATSAPP_OTP_TEMPLATE` (an approved authentication template with a copy-code button), `WHATSAPP_OTP_LANG_EN` / `_AR` |
| Google sign-in | `GOOGLE_LOGIN_CLIENT_ID` / `GOOGLE_LOGIN_CLIENT_SECRET` (default: the YouTube client) and `GOOGLE_LOGIN_REDIRECT_URI`; register `<api>/api/v1/auth/google/callback/` on the Google client |

`OTP_CHANNEL=console` (the default) only logs codes: development only.

The app and the API must be on the same site (same domain, or the API
proxied under the app's domain): the session cookie is scoped to
`/api/v1/auth/`.

## 5. AI captions

| Setting | |
|---|---|
| `AI_PROVIDER=anthropic` | `ANTHROPIC_API_KEY` and `AI_CAPTIONS_MODEL` (a model ID) |
| `AI_PROVIDER=openai` | `OPENAI_API_KEY` and `AI_CAPTIONS_MODEL`. Uses the Chat Completions API. `OPENAI_BASE_URL` (default `https://api.openai.com/v1`) points it at any other service with the same API; if that service rejects `max_completion_tokens`, set `OPENAI_MAX_TOKENS_PARAM=max_tokens`. Pick a fast non-reasoning model: reasoning models spend part of the token budget thinking. |
| `AI_PROVIDER=orqelo` | `ORQELO_AI_URL` and `ORQELO_AI_KEY`: Orqelo makes the call and counts the cost |

Without them the AI button says it isn't set up. Monthly limits come from the
plan (`ai_captions_per_month`).

## 6. Plans and payments

Manual for now. Plans, requests and workspaces are managed in the app's
admin panel at `/staff` (see the runbook; give yourself access with
`python manage.py make_staff <email>`). A workspace's limits come from its plan: `accounts`, `posts_per_month`,
`ai_captions_per_month`, `seats`.

| Setting | |
|---|---|
| `STUDIO_TRIAL_DAYS`, `STUDIO_TRIAL_PLAN` | Trial length and which plan's limits it gets |
| `STUDIO_FREE_PLAN` | Plan code workspaces move to after the trial or an unpaid plan (default `free`; empty = read-only instead) |
| `STUDIO_SALES_EMAIL` | Receives "Choose plan" requests |
| `STUDIO_SALES_CONTACT` | Shown on the plans page (WhatsApp link or email) |

After a payment: admin panel → the workspace → "Payment received: switch on",
or `python manage.py set_plan <workspace id> <plan code> --months 1`.

## 7. Legal pages

`/privacy` and `/terms` are filled from `STUDIO_LEGAL_NAME`,
`STUDIO_LEGAL_COUNTRY` and `STUDIO_CONTACT_EMAIL`. Give the platforms these
addresses in their app settings. Have a lawyer review the text first.

## 8. Using the API from your own code

Everything the app does goes through the same REST API, documented at
`<api>/api/docs/`.

**Sign in and get a token** (Social Studio accounts):

```bash
curl -s -X POST https://API/api/v1/auth/login/ \
  -H 'Content-Type: application/json' -H 'X-Requested-With: fetch' \
  -d '{"email": "you@example.com", "password": "…"}'
# → {"access": "<token>", "me": {...}}   (the token lasts 15 minutes)
```

Then send `Authorization: Bearer <token>` on every call. Renew with
`POST /api/v1/auth/refresh/` (uses the `ss_refresh` cookie set at sign-in,
and the `X-Requested-With: fetch` header). The token is tied to one
workspace; `POST /api/v1/auth/switch/ {"workspace": "ws_…"}` gives one for
another.

**Schedule a post:**

```bash
curl -s -X POST https://API/api/v1/posts/ \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"caption": "Fresh bread today", "account_ids": [12, 15],
       "media_ids": [40], "scheduled_at": "2026-12-20T09:00:00+02:00"}'
```

Upload media first with `POST /api/v1/media/` (multipart, field `file`), or
`POST /api/v1/media/upload-url/` + PUT + `POST /api/v1/media/complete/` for
direct uploads. List accounts with `GET /api/v1/accounts/`.

What a token can do follows the person's role (viewers read only, only owners
and admins connect accounts and change settings). Requests are rate-limited
per workspace (`THROTTLE_*` settings); a `429` says when to try again.

## 9. Orqelo

Social Studio can also run inside Orqelo, with Orqelo handling sign-in and
billing. Short version (details in [ORQELO_INTEGRATION.md](ORQELO_INTEGRATION.md)):

| Direction | How |
|---|---|
| Orqelo → Social Studio, per user | A JWT signed with `ORQELO_JWT_KEY` (`ORQELO_JWT_ISSUER`, `ORQELO_JWT_AUDIENCE`) with the tenant, user, time zone, permissions and plan limits |
| Social Studio → Orqelo | Signed webhooks to `ORQELO_WEBHOOK_URL` (`ORQELO_WEBHOOK_SECRET`): post published / failed, account needs reconnecting, approvals, plan limits |
| Orqelo → Social Studio, per tenant | `<api>/api/internal/tenants/{tid}/…` with `ORQELO_INTERNAL_KEY`: suspend, resume, delete, export |
| Connect return | The browser comes back to a page on a host in `ORQELO_RETURN_URL_HOSTS` |

Workspaces made by signing up here get emails instead of webhooks.

## 10. Monitoring

| | |
|---|---|
| `GET /healthz` | Liveness |
| `GET /metrics` | Prometheus metrics, with `Authorization: Bearer <METRICS_TOKEN>` (404 when unset) |
| `SENTRY_DSN` | Error reporting (`SENTRY_ENVIRONMENT`, `SENTRY_TRACES_SAMPLE_RATE`) |
| Django admin → Publish attempts | Every publish try and the platform's answer |
