# Social Studio

Schedule and publish posts to Instagram, Facebook Pages, LinkedIn, YouTube,
TikTok and X from one calendar, in English and Arabic.

It runs two ways at once:
- **On its own**: people sign up (email + password, magic link, phone code,
  Google), get a trial, invite their team, and pay by manual invoice.
- **Inside Orqelo**: Orqelo signs users in with its own token and handles
  billing; this service is its "Social" tab.

## Documentation

| Doc | For |
|---|---|
| [docs/index.html](docs/index.html) | All the docs below in one page with a sidebar and search (open it in a browser; rebuild with `python scripts/build_docs.py` after editing a doc, CI checks it) |
| [docs/USER_GUIDE.md](docs/USER_GUIDE.md) | Using the app: sign-in, team, accounts, posting, calendar, approvals, analytics |
| [docs/INTEGRATIONS.md](docs/INTEGRATIONS.md) | Connecting platforms, storage, email/SMS, AI, payments, your own code |
| [docs/SETUP.md](docs/SETUP.md) | Creating each platform's developer app and testing with real accounts |
| [docs/APP_REVIEW.md](docs/APP_REVIEW.md) | Platform reviews before going live |
| [docs/ORQELO_INTEGRATION.md](docs/ORQELO_INTEGRATION.md) | What Orqelo builds to embed it |
| [deploy/RUNBOOK.md](deploy/RUNBOOK.md) | Deploying and operating it |

**Status:** every platform has a connect flow and a publishing adapter,
covered by tests against mocked API responses. None has been run against the
live APIs yet.

The rest of this file is the technical reference.

## Stack
Django 6.1 + DRF, Celery 5 + Redis, PostgreSQL, S3-compatible storage (MinIO locally).

## Run it

```bash
cp .env.example .env
# set TOKEN_ENCRYPTION_KEYS:
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
docker compose up --build
```

- UI (Caddy, proxies the API): http://localhost:8080
- API docs: http://localhost:8000/api/docs/
- MinIO console: http://localhost:9001 (minioadmin / minioadmin)

Without Docker: create a venv, `pip install -r requirements-dev.txt`, point
`DATABASE_URL` / `REDIS_URL` at local services, then run
`python manage.py migrate`, `python manage.py runserver`,
`celery -A config worker -l info` and `celery -A config beat -l info`.

Tests: `pytest` (needs Postgres, because the dispatcher uses `SKIP LOCKED`).

## Frontend (`frontend/`)
Vue 3 + Vite + TypeScript. Pages: **Posts** (month calendar and list with
Scheduled / Drafts / Failed / In app inbox / Published), **New post** (pick
accounts, format, caption, media upload, per-platform options, live checks per
account, AI captions per platform, an approximate preview per account,
schedule / add to queue / publish now / draft, duplicate an existing post),
**Import** (schedule many posts from a CSV, with a preview and per-row errors),
**Analytics** (views, likes, comments, shares per platform and top posts),
**Media** (library of uploads, reuse in the composer, delete unused),
**Settings** (weekly posting times for the queue), **Accounts** (connect, reconnect,
disconnect, expiry warnings).

```bash
cd frontend
npm install
npm run dev        # http://localhost:5173, proxies /api and /oauth to :8000
npm test           # unit tests (vitest)
npm run build      # type-check + production build into dist/
```

Local sign-in: create an account on the sign-up page (without SMTP, codes and
links are printed in the worker log). Or run `python manage.py dev_token`
(DEBUG only) and set the JWT it prints as `VITE_DEV_TOKEN`.

Inside Orqelo: serve `dist/` under a path (build with `VITE_BASE=/social/`)
behind the same domain as the API, and pass Orqelo's token in before mounting:

```ts
import { configure } from "./api";
configure({ getToken: () => orqeloSession.token, baseUrl: "https://social-api.example.com" });
```

Add the UI's host to `ORQELO_RETURN_URL_HOSTS` so OAuth can send users back
to the Accounts page. If the UI and API are on different origins, list the UI
origin in `CORS_ALLOWED_ORIGINS`.

### Languages (English / Arabic)
The UI ships in English and Arabic, with a right-to-left layout for Arabic.
Switch from the top bar or **Settings → Language**; the choice is kept in the
browser. Strings use the English text as the key (`$t("Save")`), and
`src/i18n/ar.ts` holds the Arabic. A missing Arabic string falls back to
English, and a test fails if any key has no Arabic entry. Dates and numbers
use Arabic month and day names with Western digits. Inside Orqelo, call
`setLocale("ar")` from `src/i18n` to follow Orqelo's language.

## Contract with Orqelo
What Orqelo has to build (proxy, webhook receiver, AI endpoint, entitlement,
dashboard views, deployment) is in
[docs/ORQELO_INTEGRATION.md](docs/ORQELO_INTEGRATION.md).

### Auth (Orqelo → this service)
Orqelo's backend proxies the dashboard's calls and signs a short-lived JWT with
`ORQELO_JWT_KEY` (HS256) containing `sub` (user ID, as a string), `tid` (tenant
ID; Orqelo's integers are fine), `iss`, `aud`, `exp`, and optionally `name`
(tenant), `user_name` (shown in the activity log), `tz` (the business's IANA
time zone: the calendar, composer, posting times and CSV import use it instead
of the browser's) and `limits`. The tenant row
is created on first request. An incoming `X-Request-ID` is echoed back and
added to every log line.

### Plan limits (in the JWT)
`"limits": {"accounts": 5, "posts_per_month": 300, "ai_captions_per_month": 100}`
— any missing key means unlimited. Stored on the tenant on each request.
- `accounts`: reconnecting always works; new accounts over the limit are
  skipped during connect (`?{provider}=connected&count=N&skipped=M`).
- `posts_per_month`: counted per account, by the month (UTC) a post is
  scheduled for; drafts and cancelled posts don't count. Checked when scheduling.
- `ai_captions_per_month`: one per caption request.
- `GET /api/v1/usage/` returns used vs limit for each.

### Events (this service → Orqelo)
Set `ORQELO_WEBHOOK_URL` + `ORQELO_WEBHOOK_SECRET`. Events:
`post_target.published`, `post_target.failed`, `post_target.in_inbox`,
`account.needs_reauth` (sent once per transition), `account.removed`
(`data.reason`: `platform_data_deletion`). JSON body:
`{"id", "type", "created_at", "tenant_id", "data": {...}}`.
`tenant_id` is a number when Orqelo's ID is numeric. Headers follow Orqelo's
INT-004 v2 contract, so its `VerifyV2` can check them:
`X-Webhook-Signature-V2: t=<unix>,v2=<hex HMAC-SHA256(secret, "<t>.<raw body>")>`,
`X-Webhook-Timestamp`, `X-Webhook-Event-Id` (stable across retries; dedupe on
it), `X-Webhook-Delivery-Id` (new per attempt) and `X-Webhook-Event-Type`.
While rotating, set `ORQELO_WEBHOOK_SECRET_PREVIOUS` to also send
`X-Webhook-Signature-V2-Previous`. Delivery is at-least-once with
retries (`WEBHOOK_MAX_ATTEMPTS`) plus a resend sweep every 5 minutes.

### Tenant lifecycle (Orqelo → this service)
With `Authorization: Bearer <ORQELO_INTERNAL_KEY>` (routes answer 503 while it's
unset):
- `POST /api/internal/tenants/{tid}/suspend/`: users are refused and nothing
  publishes. Works before the tenant's first visit too.
- `POST /api/internal/tenants/{tid}/resume/`: back on; posts whose time passed
  meanwhile are marked failed ("Missed"), never sent late.
- `DELETE /api/internal/tenants/{tid}/`: 202; in the background, revoke every
  connection, delete the media files, then all of the tenant's rows. Skipped if
  the tenant was resumed before the job ran.

### AI captions
`POST /api/v1/ai/captions/` with `{caption, platforms, format, language}`
(`language`: auto / ar / en / ar+en) returns one caption per platform (plus a
title for YouTube). `AI_PROVIDER=anthropic` (default) calls the Anthropic
Messages API with `ANTHROPIC_API_KEY` and `AI_CAPTIONS_MODEL` (no default
model: set it explicitly). `AI_PROVIDER=orqelo` calls Orqelo's LLM layer at
`ORQELO_AI_URL` with `ORQELO_AI_KEY` and the tenant's ID, so Orqelo meters it
and picks the model; that Orqelo endpoint still has to be built (see the
integration doc). The prompt tells the model to keep the draft's facts and
language/dialect. Usage (tokens, model) is stored per tenant in `AIUsage`. In the composer, results land in
per-account captions the user can edit before posting.

## How publishing works

```
Post (caption, media, format, scheduled_at)
 └─ PostTarget per account: draft → scheduled → queued → publishing → published
                                                     ↘ processing (poll) ↗   ↘ in_inbox (TikTok draft)
                                                                              ↘ failed
```

- `dispatch_due_targets` (beat, every 30 s) moves due targets to `queued`
  using `SELECT … FOR UPDATE SKIP LOCKED`, then enqueues them.
- `publish_target` claims a target with a conditional UPDATE, so two workers
  can't publish the same target.
- Retryable errors (network, 5xx, rate limits) back off: 30 s, 1 m, 2 m … up to
  `PUBLISH_MAX_ATTEMPTS`.
- Token errors mark the account `needs_reauth`.
- A target stuck in `publishing` for 20 min is marked failed and is **not**
  retried, because the platform may already have posted it.
- Every attempt is logged in `PublishAttempt`.

## Adapters
`apps/publishing/adapters/`. Each implements `validate(target)` and
`publish(target) -> PublishResult`. `publish` must be safe to call again: it
resumes from `target.state` (e.g. a container ID being processed).

Instagram: feed image, carousel (2–10), reel, story. Stories need a business account.

Facebook Page: text/link post, single photo, multi-photo (images only),
single video (MP4, via the Resumable Upload API with the long-lived user token
saved at connect time; accounts connected before this need one reconnect),
photo story, video story (≤60 s), reel (3–90 s). Meta caps API-published reels at 30 per Page per 24 h.

LinkedIn (personal profile): text, single image, single video (3 s–30 min,
≤500 MB, chunked upload), multi-image (2–20 images). No stories or reels.
Company Pages: set `LINKEDIN_ORGANIZATIONS=true` once LinkedIn approves the
Community Management API for the app. Connect then also asks for
`w_organization_social` + `rw_organization_admin` and adds every Page where the
member is an approved ADMINISTRATOR or CONTENT_ADMINISTRATOR; posts to those
go out with the organization as author.

YouTube: one video, uploaded with the resumable protocol in 8 MB chunks; after
an interruption it asks YouTube how many bytes arrived and resumes from there.
`feed` and `reel` both upload a video (YouTube decides what's a Short).
Options: `title` (else the caption's first line, max 100 chars), `privacy`
(public/unlisted/private, default public), `made_for_kids`, `tags`,
`category_id`. Each upload costs quota from a project's daily upload bucket.
Whether uploads from an unverified Google project are forced to private is
not stated on the current videos.insert page; check this in testing.

TikTok: one video (mp4/mov/webm), uploaded with FILE_UPLOAD in 10 MB chunks
(no domain verification needed). By default it goes to the creator's TikTok
inbox as a draft (target status `in_inbox`); they finish posting in the app.
Set `TIKTOK_DIRECT_POST=true` only after TikTok approves the audit; direct
posts check the allowed `privacy_level` first (unaudited apps: `SELF_ONLY`).
Photo posts (1–35 images, feed or carousel) work once `TIKTOK_PHOTOS=true`:
TikTok only pulls images from a URL whose domain or prefix you verified in its
developer portal, so `MEDIA_PUBLIC_BASE_URL` must be on that domain.

Meta downloads all media itself: `MEDIA_PUBLIC_BASE_URL` must be public, and
for videos the host's robots.txt must allow `facebookexternalhit/1.1`.

## Connecting accounts
Same flow for every provider (`meta`, `linkedin`, `youtube`, `tiktok`, `x`):
`POST /api/v1/connect/{provider}/` with `{"return_url": ...}` returns
`authorize_url`; the provider redirects to `/oauth/{provider}/callback`; the
browser lands on `return_url?{provider}=connected&count=N` or
`?{provider}=error&reason=...`. The signed `state` is bound to the provider
and expires after 15 minutes.

**Disconnecting** (`DELETE /api/v1/accounts/{id}/`) revokes our access at the
platform where it can (YouTube, TikTok, Meta), then deletes the tokens and the
account's post records. The revoke is skipped while another connected account
uses the same identity (same Meta user, or the same TikTok/YouTube account in
another tenant), and its failure never blocks the disconnect. LinkedIn tokens are
only deleted. A disconnect is refused while a post to that account is publishing.

**Meta data deletion:** set the app's Data Deletion Request URL to
`/oauth/meta/data-deletion`. A valid `signed_request` deletes every account that
person connected (any tenant), sends `account.removed` to Orqelo, and answers
with a status URL and confirmation code. The person is stored only as a hash.

### LinkedIn
Products on the LinkedIn app: "Sign In with LinkedIn using OpenID Connect"
and "Share on LinkedIn" (scopes `openid profile w_member_social`). Add
`LINKEDIN_OAUTH_REDIRECT_URI` to the app's authorized redirect URLs.
Tokens last 60 days; LinkedIn gives refresh tokens only to approved partners,
so an expired account is flagged `needs_reauth` and the user reconnects.
`LINKEDIN_API_VERSION` (YYYYMM) must be a version LinkedIn still supports;
they sunset about a year after release.

### YouTube
Google Cloud project with the YouTube Data API v3 enabled and an OAuth client
of type "Web application"; add `YOUTUBE_OAUTH_REDIRECT_URI`. We request
offline access, store the refresh token, and refresh the access token (about
1 hour) before each upload.

### TikTok
TikTok app with Login Kit and the Content Posting API. Redirect URIs must be
https, so use a tunnel locally. Access tokens last about 2 hours and refresh
tokens about 180 days; each refresh returns a new refresh token, which we store.

### Meta (Facebook Pages + Instagram)
1. Orqelo calls `POST /api/v1/connect/meta/` with `{"return_url": "https://app.orqelo.com/social"}`
   and redirects the browser to the returned `authorize_url`.
2. Meta redirects to `/oauth/meta/callback`. We exchange the code, upgrade to a
   long-lived user token, and store every Page the user manages plus the
   Instagram business account linked to each Page (Page tokens from a
   long-lived user token have no expiry date).
3. The browser lands on `return_url?meta=connected&count=N`, or
   `?meta=error&reason=user_denied|no_pages|token_exchange_failed|...`.

`return_url` must be on a host in `ORQELO_RETURN_URL_HOSTS` (https only, except
localhost). The `state` is signed and expires after 15 minutes.

Meta app setup: create a Business app, add Facebook Login (or Facebook Login for
Business and set `META_LOGIN_CONFIG_ID`), add `META_OAUTH_REDIRECT_URI` to Valid
OAuth Redirect URIs, and request the permissions in `META_OAUTH_SCOPES`
through App Review before going live.

## API (v1)
The schema is committed at [docs/api/openapi.yaml](docs/api/openapi.yaml)
(regenerate: `python manage.py spectacular --file docs/api/openapi.yaml`), and
`npm run gen:api` turns it into TypeScript types at
`frontend/src/generated/openapi.d.ts`, for the tenant-dashboard port too.
`frontend/src/generated/contract.ts` fails the build if the UI's own types in
`api.ts` name a field the API doesn't have or an enum differs. CI fails if
either generated file is stale. Swagger UI: `/api/docs/`.

Link to a post: `/posts?open=<post id>` opens its drawer (unknown IDs show a
notice).

| Method | Path | |
|---|---|---|
| POST | `/api/v1/connect/{provider}/` | `meta`, `linkedin`, `youtube`, `tiktok`; returns the consent URL |
| GET | `/oauth/{provider}/callback` | public; the provider redirects here |
| GET/POST/DELETE | `/api/v1/accounts/` | POST is a manual token register for testing |
| POST | `/api/v1/import/` | CSV bulk scheduling (multipart `file`, `timezone`, `commit=false` to preview) |
| GET | `/api/v1/analytics/?from=&to=` | totals per platform + top posts (published in range) |
| GET/PUT | `/api/v1/queue/slots/` | weekly posting times (PUT replaces all) |
| GET | `/api/v1/queue/next/?account_ids=1,2` | next free posting time for those accounts |
| GET/POST/DELETE | `/api/v1/media/` | library (`?kind=`, `?unused=true`, `used_in` count); multipart upload (jpeg, png, mp4, mov); delete only if unused |
| CRUD | `/api/v1/posts/` | `account_ids`, `media_ids`, `format`, `caption`, `scheduled_at` |
| POST | `/api/v1/posts/{id}/cancel/` | |
| GET | `/api/v1/posts/{id}/activity/` | who created, edited, cancelled or published the post, newest first |
| POST | `/api/v1/posts/{id}/publish-now/` | |

## Next steps
1. Test every platform end to end with real apps.
2. Wire the frontend into Orqelo (token hand-off, hosting path).
3. LinkedIn and TikTok analytics (each needs another permission).

## Bulk import (CSV)
Columns: `scheduled_at` (local time in the chosen zone, or ISO 8601),
`accounts` (names separated by `|`; `platform:name` when names clash),
`caption`, `format`, `media` (file names or IDs from the media library; the
server never downloads URLs). Max 500 rows / 1 MB. Rows go through the same
checks as the composer, including plan limits; preview rolls everything back,
import saves the valid rows and skips the rest.

## Activity log
Every post keeps a timeline, shown in the post drawer: created (as a draft, scheduled,
or from a CSV import), edited (what changed: caption, media, accounts added or removed,
per-account captions, options, rescheduled or moved to drafts), publish now, cancelled,
and per account: published, sent to the TikTok inbox, or failed with the error. User
actions store the Orqelo user ID (`sub`); the UI shows "You" for the signed-in user and
"User {id}" for others until Orqelo provides display names. Publisher events show as
"System". The log is deleted with the post, and a failure to write it never blocks
publishing.

## Analytics
Hourly job takes a snapshot of each published post about 1 day and 7 days
after publishing (`PostMetric`, kinds `d1`/`d7`). Collected today:
- **YouTube**: views, likes, comments (`videos.list` statistics, existing scope).
- **Instagram** (`ANALYTICS_META=true`, adds `instagram_manage_insights` to the
  Meta scopes; needs App Review): views, reach, likes, comments, shares, saved
  for posts and reels. Carousels have no insights; story insights only live
  24 h, so both are skipped.
- **Facebook** (`ANALYTICS_META=true`): reactions, comments, shares for photo
  and text posts.
- LinkedIn and TikTok: not yet (each needs another permission).
Metrics a platform doesn't report are left out (shown as "—"), not counted as 0.

## Platform reviews
[docs/APP_REVIEW.md](docs/APP_REVIEW.md): per platform, what works before
review, what to submit (permissions with justifications, screencast scripts),
what's still missing here (TikTok direct-post UI), and a suggested order.

## Deploying next to Orqelo
[deploy/RUNBOOK.md](deploy/RUNBOOK.md): compose file for the Orqelo host (own
Postgres and Redis, private network, nothing published), nginx block exposing
only the OAuth callbacks, env template, backups and restore, secret rotation,
and what to check when something is wrong.

## Monitoring (Prometheus)
Set `METRICS_TOKEN` and scrape `GET /metrics` with `Authorization: Bearer <token>`
(unset: 404). Values are read from the database on each scrape, so they are
right across all web and Celery processes. All gauges, prefixed `orqelo_social_`:

| Metric | Meaning |
|---|---|
| `targets{status}` | post targets in each status |
| `dispatch_lag_seconds` | oldest due target not yet picked up (beat or dispatcher stuck) |
| `queue_wait_seconds` | oldest queued target waiting for a worker (workers down or busy) |
| `published_24h{platform}`, `failed_24h{platform}` | outcomes in the last 24 h |
| `accounts{platform,status}` | connected accounts, incl. `needs_reauth` |
| `webhooks_pending`, `webhooks_pending_oldest_seconds`, `webhooks_given_up` | delivery to Orqelo |

Suggested alerts (tune to taste): `dispatch_lag_seconds > 120`,
`queue_wait_seconds > 600`, `webhooks_given_up > 0`,
`webhooks_pending_oldest_seconds > 900`, and `failed_24h` well above its usual level.

## Error tracking
Set `SENTRY_DSN` to send errors to Sentry (Django + Celery). User info,
request bodies and local variables are not collected, so tokens stay out of
reports.

## Background jobs (Celery beat)
- every 30 s: dispatch due posts
- every 5 min: re-send webhooks whose delivery was lost
- hourly: flag accounts whose token expired and can't refresh (`needs_reauth`)
- daily: delete uploads never attached to a post after `MEDIA_ORPHAN_DAYS` (7)

Facebook reels: when a Page has hit `FACEBOOK_REELS_PER_DAY` (30) in the last
24 h, the target goes back to `scheduled` for when a slot frees up, without
counting as a failed attempt.

`META_GRAPH_VERSION` defaults to v26.0, the version used in Meta's docs when
this was written. Check Meta's changelog before going live.
