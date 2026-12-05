# Testing with real platform apps

A checklist to take Orqelo Social from mocked tests to real posts. Do the
platforms one at a time; Meta first, since it covers Facebook and Instagram.

Portal menus and labels change often. If a step doesn't match what you see,
search the platform's developer docs for the product named here.

## 0. Run it with a public HTTPS URL

Meta downloads media from a public URL, and TikTok only accepts `https`
redirect URIs, so testing needs a tunnel.

1. Start the stack: `docker compose up --build` (UI + API on http://localhost:8080),
   or run Django, Celery worker, Celery beat and `npm run dev` by hand (see README).
2. Start a tunnel to the UI port, e.g. `cloudflared tunnel --url http://localhost:8080`
   or `ngrok http 8080`. Note the https URL, below called `https://TUNNEL`.
3. Media must be public too. Either tunnel MinIO (port 9000) as well and set
   `MEDIA_PUBLIC_BASE_URL=https://MINIO-TUNNEL/orqelo-social`, or point `S3_*`
   at a real bucket with public reads (Cloudflare R2 public bucket, S3 + CloudFront).
4. In `.env`:
   ```
   DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1,TUNNEL-HOST
   ORQELO_RETURN_URL_HOSTS=localhost,TUNNEL-HOST
   ```
5. Sign in to the UI with `python manage.py dev_token` (needs `DJANGO_DEBUG=true`).

Each platform below needs its redirect URI set to `https://TUNNEL/oauth/<provider>/callback`
both in the platform's portal and in `.env`.

## 1. Meta (Facebook Page + Instagram)

You need: a Facebook Page you manage, and an Instagram professional
(business) account linked to that Page.

1. developers.facebook.com → create an app (Business type).
2. Add **Facebook Login** (or Facebook Login for Business). Under its settings,
   add `https://TUNNEL/oauth/meta/callback` to Valid OAuth Redirect URIs.
   - With Login for Business, create a configuration with the permissions below
     and put its ID in `META_LOGIN_CONFIG_ID`.
3. Permissions requested (see `META_OAUTH_SCOPES`): `pages_show_list`,
   `pages_read_engagement`, `pages_manage_posts`, `business_management`,
   `instagram_basic`, `instagram_content_publish`; with `ANALYTICS_META` also
   `instagram_manage_insights` and `pages_read_user_engagement`. If a Page is
   managed through a business portfolio and Instagram publishing is refused,
   Meta's docs say `ads_management` and `ads_read` are needed too: add them via
   `META_OAUTH_SCOPES` only if that happens.
   In development mode, app admins/testers can use them without App Review.
4. `.env`: `META_APP_ID`, `META_APP_SECRET`, `META_OAUTH_REDIRECT_URI`.
   App settings → Basic → **Data Deletion Request URL**:
   `https://TUNNEL/oauth/meta/data-deletion` (Meta needs it for App Review).
5. UI → Accounts → Meta → Connect. Expect your Page and its Instagram account.
6. Test in this order, scheduling each 2 minutes ahead:
   - Facebook text post, then single photo
   - Instagram single image, then carousel (2 images)
   - Instagram story, Facebook photo story
   - Reel (short vertical video) to both
7. Before going live: App Review for each permission, Business Verification.

What to watch: Instagram fetches media by URL; if the URL isn't public you'll
see a container status of ERROR in the target's error message.

## 2. LinkedIn (personal profile)

1. linkedin.com/developers → create an app (needs a LinkedIn Page to associate).
2. Products: **Sign In with LinkedIn using OpenID Connect** and **Share on LinkedIn**.
3. Auth tab → Authorized redirect URLs: `https://TUNNEL/oauth/linkedin/callback`.
4. `.env`: `LINKEDIN_CLIENT_ID`, `LINKEDIN_CLIENT_SECRET`,
   `LINKEDIN_OAUTH_REDIRECT_URI`. Check `LINKEDIN_API_VERSION` against
   LinkedIn's versioning page.
5. Connect, then test: text post → single image → 2-image post → short video.

Company Pages: request the **Community Management API** product for the app.
After LinkedIn approves it, set `LINKEDIN_ORGANIZATIONS=true` and reconnect;
your Pages appear as separate accounts.

First thing to verify: the image upload. The adapter sends the bytes with
`PUT` to the `uploadUrl`; if LinkedIn rejects it, that's the line to change
(`apps/publishing/adapters/linkedin.py`, `put_bytes`).

## 3. YouTube

1. console.cloud.google.com → new project → enable **YouTube Data API v3**.
2. OAuth consent screen: External, add yourself as a test user, add scopes
   `youtube.upload` and `youtube.readonly`.
3. Credentials → OAuth client ID → Web application → redirect URI
   `https://TUNNEL/oauth/youtube/callback`.
4. `.env`: `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `YOUTUBE_OAUTH_REDIRECT_URI`.
5. Connect, then upload a short vertical video with privacy **Unlisted** first.

What to watch: whether the video ends up private even though you chose
public/unlisted. If so, the Google project needs an API compliance audit
before uploads can be public. Also note the daily upload quota.

## 4. TikTok

1. developers.tiktok.com → create an app → add **Login Kit** and
   **Content Posting API**.
2. Redirect URI: `https://TUNNEL/oauth/tiktok/callback` (must be https).
3. Scopes: `user.info.basic`, `video.upload` (add `video.publish` only for direct post).
4. `.env`: `TIKTOK_CLIENT_KEY`, `TIKTOK_CLIENT_SECRET`, `TIKTOK_OAUTH_REDIRECT_URI`,
   keep `TIKTOK_DIRECT_POST=false`.
5. Connect, post a short video. Expected result: target status **Sent to app
   inbox**, and a notification in the TikTok app to finish the post.
6. Later: submit the app for audit; after approval set `TIKTOK_DIRECT_POST=true`.
7. Photo posts: in the TikTok portal, verify the domain (DNS) or URL prefix of
   `MEDIA_PUBLIC_BASE_URL`, then set `TIKTOK_PHOTOS=true`. A tunnel URL changes
   on restart, so use a stable storage domain for this.

## 5. X (Twitter)

1. console.x.com → create an app → **User authentication settings**: OAuth 2.0,
   type **Web App (confidential client)**, permissions **Read and write**.
2. Callback URL: `https://API/oauth/x/callback` (exact match).
3. Scopes asked: `tweet.read tweet.write users.read media.write offline.access`.
4. `.env`: `X_CLIENT_ID`, `X_CLIENT_SECRET` (the OAuth 2.0 ones, not the API
   key), `X_OAUTH_REDIRECT_URI`.
5. Billing: X API is pay-per-use. Buy credits and set a spending limit in the
   console. At the time of writing a post costs $0.015 and a post with a link
   $0.20 (docs.x.com/x-api/getting-started/pricing). Link tracking adds links,
   so set `X_ALLOW_LINKS=false` if that cost matters. When credits run out the
   posts retry and then fail with "X API credits are used up".
6. Connect, post text, then an image, then a short video.

## When something fails

- The post drawer shows each account's error text as the platform returned it.
- Every attempt is logged in Django admin → Publish attempts.
- `celery -A config worker -l info` prints each publish and retry.
- A target stuck in "publishing" for 20 minutes is marked failed and not
  retried automatically: check the platform before re-scheduling it.
