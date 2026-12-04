# Orqelo Social

Multi-platform post scheduler, built as a separate service for Orqelo.
Orqelo calls it over a REST API with a JWT, and shows it as a "Social" tab.

**Status:** scaffold. Instagram publishing is implemented and covered by tests
against mocked Graph API responses. Facebook, LinkedIn, YouTube and TikTok are
stubs that reject scheduling with a clear error.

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

Instagram: feed image, carousel (2–10), reel, story. Media must be at a public
URL, since Meta downloads it. Stories need a business account.

## API (v1)
| Method | Path | |
|---|---|---|
| GET/POST/DELETE | `/api/v1/accounts/` | POST is a temporary manual token register |
| GET/POST | `/api/v1/media/` | multipart upload (jpeg, png, mp4, mov) |
| CRUD | `/api/v1/posts/` | `account_ids`, `media_ids`, `format`, `caption`, `scheduled_at` |
| POST | `/api/v1/posts/{id}/cancel/` | |
| POST | `/api/v1/posts/{id}/publish-now/` | |

## Next steps
1. Meta OAuth connect/callback (Facebook Login for Business): store page +
   IG business account, long-lived token, refresh job.
2. Facebook Page adapter (same Meta app and App Review as Instagram).
3. LinkedIn adapter (personal first; company pages need w_organization_social).
4. YouTube Shorts adapter. Check whether unverified projects still get forced private.
5. TikTok: inbox/draft upload until the Content Posting API audit passes.
6. Token refresh task, media cleanup task, per-tenant rate limits, Sentry.

Check each platform's current docs and the Graph API version
(`META_GRAPH_VERSION`) before going live; the defaults here are not verified
against the latest release.
