# Runbook: Social Studio on the Orqelo host

For the Docker Compose host that runs Orqelo staging (DigitalOcean, behind
Cloudflare). Files: `deploy/docker-compose.orqelo.yml`, `deploy/env.orqelo.example`,
`deploy/nginx/social-studio.conf`, `deploy/backup.sh`.

**Not yet tried on a real host.** In development the compose file renders, the
nginx block passes `nginx -t` and routes correctly, gunicorn starts with its
config, and a backup restores with identical row counts. The API image is
built in GitHub Actions (`.github/workflows/image.yml`), started there with
DEBUG off, migrated, and walked by the smoke kit before it is pushed to
`ghcr.io/i-chehab/orqelo-social-api`.

## What runs

| Service | Role | Reachable from |
|---|---|---|
| `social-api` | Django + gunicorn (gthread, 300 s timeout for big uploads) | Docker network only, as `http://social-api:8000` |
| `social-worker` | Celery: publishing, analytics, webhooks, cleanup | — |
| `social-beat` | Celery beat: the schedule. **Exactly one.** | — |
| `social-migrate` | runs migrations, then exits; the others wait for it | — |
| `social-db` | Postgres 17, own volume | — |
| `social-redis` | broker, `noeviction` + AOF, password | — |

Public, through Orqelo's nginx: only `/oauth/*` (platform callbacks, Meta data
deletion) and `/healthz` on `studio.orqelo.com`. The API, `/metrics` and
`/admin` are not public.

## First deploy

1. DNS: `studio.orqelo.com` → the host (through Cloudflare, like the others).
   Certificate in Orqelo's nginx `ssl/` folder.
2. R2: a new bucket (e.g. `orqelo-social-studio`) with a **public custom
   domain** (e.g. `media-studio.orqelo.com`): Instagram and TikTok fetch media
   by URL. An R2 API token scoped to that bucket only.
3. On the host:
   ```bash
   git clone git@github.com:i-chehab/orqelo-social.git /opt/orqelo-social
   cd /opt/orqelo-social
   cp deploy/env.orqelo.example deploy/.env.orqelo && chmod 600 deploy/.env.orqelo
   # fill it in; ORQELO_NETWORK from `docker network ls` (Orqelo's compose network)
   # GHCR packages start private: log in once with a token that has read:packages
   # (or make the package public in GitHub → Packages → settings).
   echo "$GHCR_TOKEN" | docker login ghcr.io -u i-chehab --password-stdin
   docker compose -f deploy/docker-compose.orqelo.yml --env-file deploy/.env.orqelo pull
   docker compose -f deploy/docker-compose.orqelo.yml --env-file deploy/.env.orqelo up -d
   docker compose -f deploy/docker-compose.orqelo.yml --env-file deploy/.env.orqelo ps
   ```
4. Orqelo's nginx: add `deploy/nginx/social-studio.conf`, make sure the nginx
   container is on the same network, then `nginx -t` and reload.
5. Orqelo's backend env: `SOCIAL_STUDIO_URL=http://social-api:8000` and the
   shared secrets (same values as in `.env.orqelo`).
6. Platform consoles: the four redirect URIs on `https://studio.orqelo.com/oauth/<provider>/callback`,
   and Meta's Data Deletion Request URL `https://studio.orqelo.com/oauth/meta/data-deletion`.
7. Check:
   ```bash
   curl -fsS https://studio.orqelo.com/healthz                  # {"ok": true}
   docker compose ... exec social-api python manage.py check --deploy
   # expected: only W005/W021 (HSTS subdomains/preload: Orqelo's call for orqelo.com)
   docker compose ... logs -f social-worker social-beat         # beat ticks every 30 s
   ```
8. Cron the backup (below) and add the Prometheus scrape (below).

## Where files live

Everything users upload, and the monthly PDF reports, go to the S3-compatible
bucket (`S3_*` settings); the containers keep nothing on disk (Django's default
file storage is set to refuse). Media must be publicly readable because the
platforms download it from `S3_PUBLIC_BASE_URL`. Reports are under
`<tenant>/reports/` with a random 128-bit name and are only linked through the
API; if your provider supports it, block public reads on `*/reports/*` (for
example a bucket policy on that prefix) so they're private even if a key leaks.

Workspace exports (Settings > Export the workspace, or Orqelo's internal API)
are zips under `<tenant>/exports/`, written by the worker straight into the
bucket as a multipart upload (no temp files; about one 16 MB part in memory).
Downloads use 15-minute presigned links, so block public reads on
`*/exports/*` too. Files are deleted after 7 days (beat job `exports-expire`).
A big workspace with media can take a while: the task may run up to 3 hours.

## Sign-in (standalone)

People can sign up at `/signup` and sign in with email + password, an email
link, a phone code or Google. Set in production:

- `STUDIO_APP_URL` (the app's https address: email links point there),
  `STUDIO_COOKIE_SECURE=true`, `STUDIO_JWT_KEY` (32+ random bytes; rotating it
  signs everyone out of their current 15-minute tokens, not their sessions).
- Email: `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`,
  `DEFAULT_FROM_EMAIL` (any SMTP provider). Without `EMAIL_HOST` emails are only
  printed in the worker log, and `check --deploy` fails on purpose. Emails and phone codes are sent by the worker.
- Phone codes: `OTP_CHANNEL=twilio_sms` (Twilio SID, token, and `TWILIO_FROM` or
  a messaging service) or `OTP_CHANNEL=whatsapp` (WhatsApp Cloud API number,
  token, and an approved authentication template with a copy-code button). The
  default `console` only logs the code: never leave it in production.
- Google: add `<api>/api/v1/auth/google/callback/` to the Google OAuth client's
  redirect URIs (`GOOGLE_LOGIN_*` default to the YouTube client).
- The refresh cookie is scoped to `/api/v1/auth/`; the app and the API must be
  on the same site (same domain, or the API proxied under the app's domain).
- Orqelo sign-in keeps working when `ORQELO_JWT_KEY` is set.

## Plans and payments (standalone, manual for now)

New workspaces get a free trial (`STUDIO_TRIAL_DAYS`, the `STUDIO_TRIAL_PLAN`
plan's limits). When it ends, or a paid plan is 3 days past its paid-until
date, the workspace moves to the free plan (`STUDIO_FREE_PLAN`, code `free`:
2 accounts, 30 posts a month, 1 person, no AI captions) and the owner gets an
email. With `STUDIO_FREE_PLAN=` empty there's no free plan and those
workspaces become read-only instead. Over the free plan's account limit,
nothing new can be scheduled until accounts are disconnected; posts already
scheduled still go out. The starting plans are placeholders:
set real names, prices and limits in the admin panel (below), Plans tab.

When someone picks a plan in the app, it shows up under Plan requests in the
admin panel (and is emailed to `STUDIO_SALES_EMAIL`). After the payment
arrives (OMT, Whish, bank transfer…), open the workspace, pick the plan and
the months paid, and press "Payment received: switch on". Or run:

    python manage.py set_plan <workspace id> <plan code> --months 1

### Admin panel (`/staff`)

The page for whoever runs the product. Give yourself access once (sign up in
the app first, with the email you'll use):

    python manage.py make_staff you@example.com          # --remove to take it away

An "Admin panel" link then appears in the top bar. It has:

- **Overview**: paying workspaces, trials, monthly revenue (the price of every
  active plan, not money received), new workspaces, open plan requests, trials
  ending and renewals due this week.
- **Workspaces**: search by name, ID, email or phone; filter by status. Open
  one to see its usage and people, switch a plan on after a payment, extend a
  trial, cancel a plan (read-only, they can still export), or suspend it
  (nobody signs in, nothing publishes; for abuse or disputes). Resuming marks
  posts whose time passed as missed instead of sending them late.
- **Plan requests**: open ones first; close one without changing the plan.
- **People**: everyone with an account; block someone (signs them out
  everywhere) or unblock.
- **Plans**: edit names, prices and limits, add plans, hide one from the
  plans page. New limits apply to every workspace on the plan at once.

Plan changes show in the customer's activity log as done by the "Social
Studio team", and every staff action is in the server log with the staff
member's ID. The Django admin (`/admin/`) still works for anything else.

Renewing extends from the current paid-until date. An hourly job moves
unpaid workspaces to "payment due" (3 days' grace) and then "ended".
`STUDIO_SALES_CONTACT` (a WhatsApp link or an email) is shown on the plans page.

## Direct uploads (optional, recommended for big videos)

With `S3_DIRECT_UPLOADS=true` the browser PUTs each file straight into the
bucket using a presigned URL from `POST /api/v1/media/upload-url/`, then calls
`/api/v1/media/complete/`; the server reads the file's type, size and
duration from the bucket (a few ranged reads) and deletes anything that isn't
what was announced. Uploads that never complete are deleted by the daily
media cleanup after their 1-hour ticket expires.

The bucket needs CORS for the dashboard's origin, for example (S3 / R2 JSON).
GET is for the browser to read library images and videos into a canvas
(cropping an image, making a video thumbnail); without it those two features
only work on files just picked from the computer.

```json
[{"AllowedOrigins": ["https://app.orqelo.com"], "AllowedMethods": ["PUT", "GET"],
  "AllowedHeaders": ["Content-Type"], "MaxAgeSeconds": 3600}]
```

The URL is signed with SigV4 including Content-Type and Content-Length. AWS S3
checks signed headers; whether every S3-compatible provider enforces the
length isn't something we verified, which is why the server also checks the
size on complete and cleans up abandoned uploads. Not tested against a real
bucket from here (the dev stack uses moto, which doesn't check signatures).

## Public link-in-bio pages

`/l/<slug>/` and `/l/<slug>/go/<link>` are public (GET only) and served on the
same host as the OAuth callbacks (see `deploy/nginx/social-studio.conf`).
Nothing else under that host is public.

## Publishing capacity

`python manage.py loadtest_publish` runs the dispatcher and the publish task
against a fake platform (each call sleeps `--latency-ms`) with `--workers`
threads, on the real database, and checks every post went out exactly once
even when each task is delivered twice. It cleans up after itself.

Measured on the dev machine (local Postgres, 2026-12-05):

| targets | workers | platform call | time | per minute |
|---|---|---|---|---|
| 300 | 8 | 200 ms | 8.3 s | ~2,170 |
| 1,500 | 16 | 50 ms | 9.6 s | ~9,330 |
| 2,000 | 16 | 0 ms | 14.1 s | ~8,520 (our overhead only) |
| 1,000 | 4 | 500 ms | 129 s | ~465 |

Our side costs ~7 queries per post and a few milliseconds; the limit is how
long the platform calls take. Rough sizing: posts per minute ≈
`WORKER_CONCURRENCY × 60 ÷ seconds per platform call`. Real calls vary a lot
(an image post is about a second; video uploads take longer, and Instagram
and TikTok processing is polled later instead of holding a worker), so raise
`WORKER_CONCURRENCY` or add workers if posts at busy times (e.g. 9:00) start
late. The dispatcher hands out up to 2,000 due posts per 30-second run.

## Smoke test (after every deploy)

`scripts/orqelo_smoke.py` talks to Social Studio exactly the way Orqelo's proxy
does (same token shape, a fresh 60-second token per request) and walks the main
API: health, refused tokens, config and time zone, a media upload, a draft post
created, edited, found by an Arabic search and deleted, analytics with a +02:00
date, CSV export, and the internal API refusing a tenant token. Nothing is
published and everything it creates is deleted. CI runs the same walk against
the code (tests/test_smoke_kit.py), so a failure here points at the deployment.

```bash
docker compose -f docker-compose.orqelo.yml exec social-api \
  python scripts/orqelo_smoke.py api --base http://127.0.0.1:8000 \
  --secret "$ORQELO_JWT_KEY" --tenant <a test tenant id> --tz Asia/Beirut
```

Add `--no-upload` to skip the S3 write. The draft-post steps need one connected
account on that tenant; without one they are reported as SKIP.

To watch webhooks with Orqelo's verification rules (before Orqelo's receiver is
live, or to debug it), point `ORQELO_WEBHOOK_URL` at the listener:

```bash
python scripts/orqelo_smoke.py webhooks --port 9099 --secret "$ORQELO_WEBHOOK_SECRET"
```

## Deploy a new version

Wait for the commit's **Image** workflow to go green (it pushed the image), then:

```bash
cd /opt/orqelo-social && git pull              # compose/nginx/runbook changes
# set IMAGE_TAG in deploy/.env.orqelo to the commit's 7-char sha (or a v* tag)
docker compose -f deploy/docker-compose.orqelo.yml --env-file deploy/.env.orqelo pull
docker compose -f deploy/docker-compose.orqelo.yml --env-file deploy/.env.orqelo up -d
```
Then run the smoke test above. Building on the host still works
(`... up -d --build`) if GHCR is unavailable.
`social-migrate` runs first; the API, worker and beat restart after it
succeeds. The worker gets 2 minutes to finish an upload in progress.
A target that was mid-publish when its worker died is marked failed after 20
minutes and never retried on its own, so nothing posts twice.

Rollback: set `IMAGE_TAG` back to the previous sha and the same `pull` + `up -d`. If the
new version ran a migration, restore the backup taken before the deploy
(migrations are not written to be reversed).

## Backups

```bash
deploy/backup.sh                      # ./backups/social-YYYYmmdd-HHMM.sql.gz, keeps 14 days
# cron: 17 3 * * *  cd /opt/orqelo-social && deploy/backup.sh >> /var/log/social-backup.log 2>&1
```
Copy `backups/` off the host too. Media lives in R2 and isn't in these backups.

Restore:
```bash
docker compose ... stop social-api social-worker social-beat
zcat backups/social-<stamp>.sql.gz | docker compose ... exec -T social-db psql -U social -d social -v ON_ERROR_STOP=1
docker compose ... start social-api social-worker social-beat
```
Keep `TOKEN_ENCRYPTION_KEYS` with the backups (separately): without the key,
the restored account tokens can't be decrypted and every account must reconnect.

## Monitoring

Prometheus scrapes `http://social-api:8000/metrics` with
`Authorization: Bearer $METRICS_TOKEN` (the README lists metrics and suggested
alerts). Errors go to Sentry if `SENTRY_DSN` is set. Logs: `docker compose ...
logs`; each line carries `rid=` (the request ID Orqelo sent).

## Rotating secrets

| Secret | How |
|---|---|
| `TOKEN_ENCRYPTION_KEYS` | put the new key **first**, keep the old one after a comma, deploy; tokens re-encrypt as they refresh. Drop the old key only after every account has refreshed or reconnected. |
| `ORQELO_WEBHOOK_SECRET` | move the current value to `ORQELO_WEBHOOK_SECRET_PREVIOUS`, set the new one, deploy; update Orqelo; then clear `_PREVIOUS`. |
| `ORQELO_JWT_KEY`, `ORQELO_INTERNAL_KEY`, `METRICS_TOKEN` | no overlap: change both sides together, in a quiet minute. |
| Platform app secrets | change in the console and `.env.orqelo`, deploy. |

## When something is wrong

| Symptom | Look at |
|---|---|
| Posts stay "scheduled" past their time | `dispatch_lag_seconds`; is `social-beat` running (one copy)? Is the tenant suspended? |
| Posts stay "queued" | `queue_wait_seconds`; worker logs; Redis up? |
| Worker logs "Broker Redis uses maxmemory-policy=..." | the broker can drop jobs: fix the Redis config |
| Orqelo gets no alerts | `webhooks_pending`, `webhooks_given_up`; `ORQELO_WEBHOOK_URL` reachable from `social-api`? |
| Proxied calls from Orqelo get 400 | `social-api` missing from `DJANGO_ALLOWED_HOSTS` |
| OAuth returns `?error=` | the reason in the URL; redirect URI in the platform console must match exactly |
| Instagram/TikTok can't fetch media | `MEDIA_PUBLIC_BASE_URL` must be public https; open one file's URL in a browser |
