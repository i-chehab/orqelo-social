# Orqelo Social

Multi-platform post scheduler, built as a separate service for Orqelo.
Orqelo calls it over a REST API with a JWT, and shows it as a "Social" tab.

**Status:** Instagram, Facebook Page and LinkedIn (personal profile)
publishing, plus the Meta and LinkedIn connect flows, are implemented and
covered by tests against mocked API responses (not yet run against the live
APIs). YouTube and TikTok are stubs that reject scheduling with a clear error.

## Stack
Django 6.1 + DRF, Celery 5 + Redis, PostgreSQL, S3-compatible storage (MinIO locally).

## Run it

```bash
cp .env.example .env
# set TOKEN_ENCRYPTION_KEYS:
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
docker compose up --build
```

- API docs: http://localhost:8000/api/docs/
- MinIO console: http://localhost:9001 (minioadmin / minioadmin)

Without Docker: create a venv, `pip install -r requirements-dev.txt`, point
`DATABASE_URL` / `REDIS_URL` at local services, then run
`python manage.py migrate`, `python manage.py runserver`,
`celery -A config worker -l info` and `celery -A config beat -l info`.

Tests: `pytest` (needs Postgres, because the dispatcher uses `SKIP LOCKED`).

## Auth (Orqelo -> this service)
Orqelo signs a JWT with `ORQELO_JWT_KEY` (HS256) containing
`sub` (user ID), `tid` (tenant ID), `iss`, `aud`, `exp`, and optionally `name`.
The tenant row is created on first request. Move to RS256 with Orqelo's public
key once Orqelo exposes one.

## How publishing works

```
Post (caption, media, format, scheduled_at)
 └─ PostTarget per account: draft → scheduled → queued → publishing → published
                                                     ↘ processing (poll) ↗   ↘ failed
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
photo story, video story (≤60 s), reel (3–90 s). A plain feed video is not
supported yet (Meta's video-post endpoint needs the Resumable Upload API);
use the reel format. Meta caps API-published reels at 30 per Page per 24 h.

LinkedIn (personal profile): text, single image, single video (3 s–30 min,
≤500 MB, chunked upload), multi-image (2–20 images). No stories or reels.
Company pages need `w_organization_social` (separate LinkedIn review) and
aren't supported yet.

Meta downloads all media itself: `MEDIA_PUBLIC_BASE_URL` must be public, and
for videos the host's robots.txt must allow `facebookexternalhit/1.1`.

## Connecting accounts
Same flow for every provider (`meta`, `linkedin`):
`POST /api/v1/connect/{provider}/` with `{"return_url": ...}` returns
`authorize_url`; the provider redirects to `/oauth/{provider}/callback`; the
browser lands on `return_url?{provider}=connected&count=N` or
`?{provider}=error&reason=...`. The signed `state` is bound to the provider
and expires after 15 minutes.

### LinkedIn
Products on the LinkedIn app: "Sign In with LinkedIn using OpenID Connect"
and "Share on LinkedIn" (scopes `openid profile w_member_social`). Add
`LINKEDIN_OAUTH_REDIRECT_URI` to the app's authorized redirect URLs.
Tokens last 60 days; LinkedIn gives refresh tokens only to approved partners,
so an expired account is flagged `needs_reauth` and the user reconnects.
`LINKEDIN_API_VERSION` (YYYYMM) must be a version LinkedIn still supports;
they sunset about a year after release.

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
| Method | Path | |
|---|---|---|
| POST | `/api/v1/connect/{provider}/` | `meta` or `linkedin`; returns the consent URL |
| GET | `/oauth/{provider}/callback` | public; the provider redirects here |
| GET/POST/DELETE | `/api/v1/accounts/` | POST is a manual token register for testing |
| GET/POST | `/api/v1/media/` | multipart upload (jpeg, png, mp4, mov) |
| CRUD | `/api/v1/posts/` | `account_ids`, `media_ids`, `format`, `caption`, `scheduled_at` |
| POST | `/api/v1/posts/{id}/cancel/` | |
| POST | `/api/v1/posts/{id}/publish-now/` | |

## Next steps
1. Test the Meta and LinkedIn flows end to end with real apps.
2. LinkedIn company pages (w_organization_social).
3. YouTube Shorts adapter. Check whether unverified projects still get forced private.
4. TikTok: inbox/draft upload until the Content Posting API audit passes.
5. Facebook feed video via the Resumable Upload API.
6. Per-Page reel quota, media cleanup task, token health check, Sentry.

`META_GRAPH_VERSION` defaults to v26.0, the version used in Meta's docs when
this was written. Check Meta's changelog before going live.
