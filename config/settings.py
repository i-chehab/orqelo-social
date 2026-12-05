from datetime import timedelta
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

import environ

BASE_DIR = Path(__file__).resolve().parent.parent

env = environ.Env()
environ.Env.read_env(BASE_DIR / ".env", overwrite=False)

SECRET_KEY = env("DJANGO_SECRET_KEY")
DEBUG = env.bool("DJANGO_DEBUG", default=False)
# POST /api/v1/accounts/ (register a token by hand) is for development only. In
# Orqelo it would let anyone with plain write access add an account without the
# social_studio:accounts permission the /connect/ flow needs.
ALLOW_MANUAL_ACCOUNTS = env.bool("ALLOW_MANUAL_ACCOUNTS", default=DEBUG)
ALLOWED_HOSTS = env.list("DJANGO_ALLOWED_HOSTS", default=["localhost", "127.0.0.1"])

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.postgres",
    "corsheaders",
    "rest_framework",
    "drf_spectacular",
    "apps.tenants",
    "apps.accounts",
    "apps.posts",
    "apps.publishing",
    "apps.events",
    "apps.ai",
    "apps.slots",
    "apps.analytics",
    "apps.comments",
    "apps.bio",
    "apps.audit",
    "apps.exports",
    "apps.identity",
    "apps.billing",
]

MIDDLEWARE = [
    "config.request_id.RequestIDMiddleware",  # first, so every log line carries the ID
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",  # serves admin/DRF static files
    "corsheaders.middleware.CorsMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

DATABASES = {"default": env.db("DATABASE_URL")}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True
STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {
    # Media only ever goes to S3-compatible storage (apps/posts/storage.py).
    "default": {"BACKEND": "config.no_local_storage.NoLocalStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}

# --- CORS --------------------------------------------------------------
# Only needed when the UI is served from a different origin than the API.
# Auth is a bearer token (no cookies), so credentials stay off.
CORS_ALLOWED_ORIGINS = env.list("CORS_ALLOWED_ORIGINS", default=[])
CORS_URLS_REGEX = r"^/api/.*$"

# --- HTTPS / security (production) --------------------------------------
if not DEBUG:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_SSL_REDIRECT = env.bool("SECURE_SSL_REDIRECT", default=True)
    # The API and /metrics are called service-to-service on a private network
    # (Orqelo's backend, Prometheus) over plain HTTP. Redirecting them would
    # break those calls and protect nothing: a bearer token sent over HTTP is
    # already sent. Browser-facing routes (/oauth/, /admin/) still redirect.
    SECURE_REDIRECT_EXEMPT = [r"^healthz$", r"^metrics$", r"^api/"]
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = env.int("SECURE_HSTS_SECONDS", default=60 * 60 * 24 * 30)
    SECURE_CONTENT_TYPE_NOSNIFF = True
    CSRF_TRUSTED_ORIGINS = env.list("CSRF_TRUSTED_ORIGINS", default=[])

# --- API ---------------------------------------------------------------
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["apps.tenants.auth.OrqeloJWTAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["apps.tenants.auth.IsTenantMember"],
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "DEFAULT_THROTTLE_CLASSES": ["apps.tenants.throttles.TenantThrottle"],
    "DEFAULT_THROTTLE_RATES": {
        "tenant": env("THROTTLE_TENANT", default="600/min"),
        "ai": env("THROTTLE_AI", default="20/min"),
        "upload": env("THROTTLE_UPLOAD", default="60/min"),
        "connect": env("THROTTLE_CONNECT", default="20/min"),
        "auth": env("THROTTLE_AUTH", default="30/min"),
        "auth_session": env("THROTTLE_AUTH_SESSION", default="120/min"),
    },
    "PAGE_SIZE": 50,
}
SPECTACULAR_SETTINGS = {
    "TITLE": "Orqelo Social API",
    "DESCRIPTION": "Multi-platform social post scheduler (Orqelo add-on).",
    "VERSION": "0.1.0",
    # Stable enum names in the schema (and the generated TS types), so adding
    # another model with a same-named field doesn't rename existing ones.
    "ENUM_NAME_OVERRIDES": {
        "MediaAssetKindEnum": "apps.posts.models.MediaAsset.Kind",
        "SnippetKindEnum": "apps.posts.models.Snippet.Kind",
        "ActivityActionEnum": "apps.posts.models.PostActivity.Action",
        "BulkActionEnum": ["cancel", "delete"],
        "ApprovalEnum": "apps.posts.models.Post.Approval",
        "PostFormatEnum": "apps.posts.models.Post.Format",
        "ReportLanguageEnum": ["en", "ar"],
        "LanguageEnum": ["auto", "en", "ar", "ar+en"],
        "RoleEnum": "apps.identity.models.Membership.Role",
        "InviteRoleEnum": ["admin", "editor", "viewer"],
    },
}

# Tokens issued by Orqelo. HS256 with a shared secret for now; switch to RS256
# + Orqelo's public key once Orqelo exposes a JWKS endpoint.
# --- Social Studio's own sign-in (apps/identity) ------------------------
STUDIO_APP_NAME = env("STUDIO_APP_NAME", default="Social Studio")
STUDIO_APP_URL = env("STUDIO_APP_URL", default="http://localhost:5173")  # links in emails
STUDIO_SIGNUP = env.bool("STUDIO_SIGNUP", default=True)  # false: invite-only
STUDIO_JWT_KEY = env("STUDIO_JWT_KEY", default="") or SECRET_KEY + ":studio-jwt"
STUDIO_ACCESS_TTL = timedelta(minutes=env.int("STUDIO_ACCESS_MINUTES", default=15))
STUDIO_REFRESH_TTL = timedelta(days=env.int("STUDIO_REFRESH_DAYS", default=30))
STUDIO_REFRESH_COOKIE = "ss_refresh"
STUDIO_COOKIE_SECURE = env.bool("STUDIO_COOKIE_SECURE", default=not DEBUG)
STUDIO_TRIAL_DAYS = env.int("STUDIO_TRIAL_DAYS", default=14)
STUDIO_TRIAL_PLAN = env("STUDIO_TRIAL_PLAN", default="pro")  # limits during the trial
# Where a workspace goes when its trial ends or its paid plan runs out (code of
# a plan with price 0). Empty = no free plan: those workspaces become read-only.
STUDIO_FREE_PLAN = env("STUDIO_FREE_PLAN", default="free")
STUDIO_SALES_EMAIL = env("STUDIO_SALES_EMAIL", default="")  # gets plan requests
STUDIO_LEGAL_NAME = env("STUDIO_LEGAL_NAME", default="")       # the company behind the product (privacy, terms)
STUDIO_LEGAL_COUNTRY = env("STUDIO_LEGAL_COUNTRY", default="")  # governing law in the terms
STUDIO_CONTACT_EMAIL = env("STUDIO_CONTACT_EMAIL", default="")  # privacy / support contact
STUDIO_SALES_CONTACT = env("STUDIO_SALES_CONTACT", default="")  # shown on the plans page (WhatsApp link, email…)
# Google sign-in (OpenID Connect). Defaults to the YouTube OAuth client; add
# the callback <api>/api/v1/auth/google/callback/ to its redirect URIs.
GOOGLE_LOGIN_CLIENT_ID = env("GOOGLE_LOGIN_CLIENT_ID", default="") or env("GOOGLE_CLIENT_ID", default="")
GOOGLE_LOGIN_CLIENT_SECRET = env("GOOGLE_LOGIN_CLIENT_SECRET", default="") or env("GOOGLE_CLIENT_SECRET", default="")
GOOGLE_LOGIN_REDIRECT_URI = env("GOOGLE_LOGIN_REDIRECT_URI",
                                default="http://localhost:8000/api/v1/auth/google/callback/")
# Phone codes: console (dev, logged), twilio_sms, or whatsapp (Cloud API,
# an approved authentication template with a copy-code button).
OTP_CHANNEL = env("OTP_CHANNEL", default="console")
TWILIO_ACCOUNT_SID = env("TWILIO_ACCOUNT_SID", default="")
TWILIO_AUTH_TOKEN = env("TWILIO_AUTH_TOKEN", default="")
TWILIO_FROM = env("TWILIO_FROM", default="")
TWILIO_MESSAGING_SERVICE_SID = env("TWILIO_MESSAGING_SERVICE_SID", default="")
WHATSAPP_PHONE_NUMBER_ID = env("WHATSAPP_PHONE_NUMBER_ID", default="")
WHATSAPP_TOKEN = env("WHATSAPP_TOKEN", default="")
WHATSAPP_OTP_TEMPLATE = env("WHATSAPP_OTP_TEMPLATE", default="")
WHATSAPP_OTP_LANGUAGES = {"en": env("WHATSAPP_OTP_LANG_EN", default="en"),
                          "ar": env("WHATSAPP_OTP_LANG_AR", default="ar")}
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 10}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
# Email (Django 6.1 MAILERS). SMTP when EMAIL_HOST is set, else printed to the console (dev).
MAILERS = {"default": {
    "BACKEND": "django.core.mail.backends.smtp.EmailBackend",
    "OPTIONS": {"host": env("EMAIL_HOST"), "port": env.int("EMAIL_PORT", default=587),
                "username": env("EMAIL_HOST_USER", default=""), "password": env("EMAIL_HOST_PASSWORD", default=""),
                "use_tls": env.bool("EMAIL_USE_TLS", default=True), "timeout": 20},
} if env("EMAIL_HOST", default="") else {"BACKEND": "django.core.mail.backends.console.EmailBackend"}}
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", default="Social Studio <no-reply@localhost>")

ORQELO_JWT = {
    "ALGORITHM": env("ORQELO_JWT_ALGORITHM", default="HS256"),
    "KEY": env("ORQELO_JWT_KEY", default=""),  # empty = Orqelo sign-in off
    "ISSUER": env("ORQELO_JWT_ISSUER", default="orqelo"),
    "AUDIENCE": env("ORQELO_JWT_AUDIENCE", default="orqelo-social"),
    "LEEWAY": timedelta(seconds=30),
}

# Fernet keys, comma-separated. First key encrypts; all keys decrypt (rotation).
TOKEN_ENCRYPTION_KEYS = env.list("TOKEN_ENCRYPTION_KEYS")

# Shared cache (rate limits). Redis by default so limits hold across workers.
CACHES = {"default": env.cache("CACHE_URL", default=env("REDIS_URL", default="redis://localhost:6379/0").replace("redis://", "rediscache://", 1))}

# --- Celery ------------------------------------------------------------
CELERY_BROKER_URL = env("REDIS_URL", default="redis://localhost:6379/0")
CELERY_RESULT_BACKEND = None
CELERY_TASK_ACKS_LATE = True
CELERY_WORKER_PREFETCH_MULTIPLIER = 1
CELERY_TASK_TIME_LIMIT = 15 * 60
CELERY_BEAT_SCHEDULE = {
    "dispatch-due-posts": {
        "task": "apps.publishing.tasks.dispatch_due_targets",
        "schedule": 30.0,
    },
    "token-health": {
        "task": "apps.publishing.tasks.token_health_sweep",
        "schedule": 60 * 60.0,
    },
    "webhook-resend": {
        "task": "apps.events.webhooks.resend_pending_webhooks",
        "schedule": 5 * 60.0,
    },
    "collect-metrics": {
        "task": "apps.analytics.tasks.collect_metrics",
        "schedule": 60 * 60.0,
    },
    "monthly-reports": {
        "task": "apps.analytics.tasks.monthly_reports",
        "schedule": 60 * 60.0,
    },
    "sync-comments": {
        "task": "apps.comments.tasks.sync_comments",
        "schedule": 30 * 60.0,
    },
    "repeat-posts": {
        "task": "apps.posts.tasks.spawn_repeats",
        "schedule": 10 * 60.0,
    },
    "media-cleanup": {
        "task": "apps.publishing.tasks.cleanup_orphan_media",
        "schedule": 24 * 60 * 60.0,
    },
    "plan-sweep": {
        "task": "apps.billing.tasks.plan_sweep",
        "schedule": 60 * 60.0,
    },
    "exports-expire": {
        "task": "apps.exports.tasks.expire_exports",
        "schedule": 6 * 60 * 60.0,
    },
}

# --- Media storage (S3-compatible: MinIO locally, R2/S3 in prod) --------
# Instagram fetches media by URL, so MEDIA_PUBLIC_BASE_URL must be reachable
# from the internet in production.
S3 = {
    "ENDPOINT_URL": env("S3_ENDPOINT_URL", default="http://localhost:9000"),
    "ACCESS_KEY": env("S3_ACCESS_KEY", default="minioadmin"),
    "SECRET_KEY": env("S3_SECRET_KEY", default="minioadmin"),
    "BUCKET": env("S3_BUCKET", default="orqelo-social"),
    # Cloudflare R2: "auto" (the SDK needs a region; R2 ignores it). Empty = SDK default.
    "REGION": env("S3_REGION", default=""),
    "PUBLIC_BASE_URL": env("MEDIA_PUBLIC_BASE_URL", default="http://localhost:9000/orqelo-social"),
}
# Browser uploads go straight to the bucket with a presigned PUT (the server
# only checks the result). Needs CORS on the bucket for the dashboard origin;
# when off, files are posted to the API as before.
S3_DIRECT_UPLOADS = env.bool("S3_DIRECT_UPLOADS", default=False)

# --- Platforms ---------------------------------------------------------
# Check the current Graph API version in Meta's changelog before going live.
META_GRAPH_VERSION = env("META_GRAPH_VERSION", default="v26.0")
META_APP_ID = env("META_APP_ID", default="")
META_APP_SECRET = env("META_APP_SECRET", default="")
# Public URL of /oauth/meta/callback; must match the app's Valid OAuth Redirect URIs.
META_OAUTH_REDIRECT_URI = env("META_OAUTH_REDIRECT_URI", default="http://localhost:8000/oauth/meta/callback")
# Facebook Login for Business: if set, the dialog uses this configuration ID
# instead of the scope list below.
META_LOGIN_CONFIG_ID = env("META_LOGIN_CONFIG_ID", default="")
# Only what publishing uses: Meta's App Review rejects unneeded permissions.
# Pages posts, photos, videos, reels and stories: pages_show_list,
# pages_read_engagement, pages_manage_posts (Video API / Reels / Stories docs).
# Instagram (Facebook Login): instagram_basic, instagram_content_publish,
# pages_read_engagement, plus business_management for Pages in a business portfolio.
# Analytics (ANALYTICS_META) adds the read permissions it needs.
META_OAUTH_SCOPES = env.list("META_OAUTH_SCOPES", default=[
    "pages_show_list",
    "pages_read_engagement",
    "pages_manage_posts",
    "business_management",
    "instagram_basic",
    "instagram_content_publish",
    *(["instagram_manage_insights", "pages_read_user_engagement"]
      if env.bool("ANALYTICS_META", default=False) else []),
    # POST /{ig-media-id}/comments (IG Comments reference: instagram_manage_comments
    # with Facebook Login; instagram_business_manage_comments with Instagram Login).
    *(["instagram_manage_comments"] if env.bool("INSTAGRAM_FIRST_COMMENT", default=False)
      or env.bool("COMMENTS_INBOX", default=False) else []),
    # Reply to Page comments from the inbox (Graph API comments reference).
    *(["pages_manage_engagement"] if env.bool("COMMENTS_INBOX", default=False) else []),
])
# LinkedIn app (linkedin.com/developers): products "Sign In with LinkedIn using
# OpenID Connect" + "Share on LinkedIn". Tokens last 60 days; refresh tokens are
# only issued to approved partners, so users reconnect when a token expires.
LINKEDIN_CLIENT_ID = env("LINKEDIN_CLIENT_ID", default="")
LINKEDIN_CLIENT_SECRET = env("LINKEDIN_CLIENT_SECRET", default="")
LINKEDIN_OAUTH_REDIRECT_URI = env(
    "LINKEDIN_OAUTH_REDIRECT_URI", default="http://localhost:8000/oauth/linkedin/callback"
)
LINKEDIN_OAUTH_SCOPES = env.list("LINKEDIN_OAUTH_SCOPES", default=["openid", "profile", "w_member_social"])
# YYYYMM. Versions are sunset about a year after release; check LinkedIn's
# versioning page and bump this before it expires.
LINKEDIN_API_VERSION = env("LINKEDIN_API_VERSION", default="202611")
# Company Pages: needs LinkedIn's Community Management API product approved for
# the app (w_organization_social + rw_organization_admin). Off until then.
LINKEDIN_ORGANIZATIONS = env.bool("LINKEDIN_ORGANIZATIONS", default=False)

# X (Twitter) OAuth 2.0 app, confidential client (Developer Console > Keys and
# tokens). Pay-per-use: X bills the app per post, and a post with a link costs
# about 13x one without (docs.x.com/x-api/getting-started/pricing).
X_CLIENT_ID = env("X_CLIENT_ID", default="")
X_CLIENT_SECRET = env("X_CLIENT_SECRET", default="")
X_OAUTH_REDIRECT_URI = env("X_OAUTH_REDIRECT_URI", default="http://localhost:8000/oauth/x/callback")
# Weighted character limit (X counts links as 23, most CJK and emoji as 2).
# Premium accounts can post longer; the default fits every account.
X_MAX_CHARS = env.int("X_MAX_CHARS", default=280)
# false: refuse X posts containing a link (each one costs the app more).
X_ALLOW_LINKS = env.bool("X_ALLOW_LINKS", default=True)

# Google Cloud OAuth client (web application) with the YouTube Data API enabled.
GOOGLE_CLIENT_ID = env("GOOGLE_CLIENT_ID", default="")
GOOGLE_CLIENT_SECRET = env("GOOGLE_CLIENT_SECRET", default="")
YOUTUBE_OAUTH_REDIRECT_URI = env(
    "YOUTUBE_OAUTH_REDIRECT_URI", default="http://localhost:8000/oauth/youtube/callback"
)
YOUTUBE_OAUTH_SCOPES = env.list("YOUTUBE_OAUTH_SCOPES", default=[
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",  # to read the channel name/ID
    # commentThreads.list / comments.insert for the comments inbox
    *(["https://www.googleapis.com/auth/youtube.force-ssl"] if env.bool("COMMENTS_INBOX", default=False) else []),
])

# TikTok app (developers.tiktok.com): Login Kit + Content Posting API.
# Redirect URIs must be https. Leave TIKTOK_DIRECT_POST off until the app
# passes TikTok's audit: until then videos go to the creator's inbox as drafts.
TIKTOK_CLIENT_KEY = env("TIKTOK_CLIENT_KEY", default="")
TIKTOK_CLIENT_SECRET = env("TIKTOK_CLIENT_SECRET", default="")
TIKTOK_OAUTH_REDIRECT_URI = env(
    "TIKTOK_OAUTH_REDIRECT_URI", default="https://localhost/oauth/tiktok/callback"
)
TIKTOK_DIRECT_POST = env.bool("TIKTOK_DIRECT_POST", default=False)
# Photo posts: TikTok pulls images from MEDIA_PUBLIC_BASE_URL, whose domain or
# URL prefix must be verified in the TikTok developer portal first.
TIKTOK_PHOTOS = env.bool("TIKTOK_PHOTOS", default=False)

# Hosts allowed in return_url (where the user lands after connecting).
ORQELO_RETURN_URL_HOSTS = env.list("ORQELO_RETURN_URL_HOSTS", default=["localhost"])
PUBLISH_MAX_ATTEMPTS = env.int("PUBLISH_MAX_ATTEMPTS", default=5)
# Meta's limit on reels published through the API, per Page per 24 h.
FACEBOOK_REELS_PER_DAY = env.int("FACEBOOK_REELS_PER_DAY", default=30)
# AI captions (Anthropic Messages API). Set the model ID explicitly, e.g. the
# same small model Orqelo routes tenant traffic to.
# "anthropic" (direct), "openai" (OpenAI or any service with the same API) or
# "orqelo" (Orqelo's LLM layer); see apps/ai/llm.py
AI_PROVIDER = env("AI_PROVIDER", default="anthropic")
if AI_PROVIDER not in ("anthropic", "openai", "orqelo"):
    raise ImproperlyConfigured("AI_PROVIDER must be 'anthropic', 'openai' or 'orqelo'.")
OPENAI_API_KEY = env("OPENAI_API_KEY", default="")
OPENAI_BASE_URL = env("OPENAI_BASE_URL", default="https://api.openai.com/v1")
OPENAI_MAX_TOKENS_PARAM = env("OPENAI_MAX_TOKENS_PARAM", default="max_completion_tokens")
if OPENAI_MAX_TOKENS_PARAM not in ("max_completion_tokens", "max_tokens"):
    raise ImproperlyConfigured("OPENAI_MAX_TOKENS_PARAM must be 'max_completion_tokens' or 'max_tokens'.")
ORQELO_AI_URL = env("ORQELO_AI_URL", default="")
ORQELO_AI_KEY = env("ORQELO_AI_KEY", default="")
ANTHROPIC_API_KEY = env("ANTHROPIC_API_KEY", default="")
AI_CAPTIONS_MODEL = env("AI_CAPTIONS_MODEL", default="")

# Signed event webhooks to Orqelo (empty URL = off). See apps/events/webhooks.py.
ORQELO_WEBHOOK_URL = env("ORQELO_WEBHOOK_URL", default="")
ORQELO_WEBHOOK_SECRET = env("ORQELO_WEBHOOK_SECRET", default="")
# Orqelo backend -> this service, tenant-wide calls (suspend/resume/delete).
# Empty = those routes answer 503.
ORQELO_INTERNAL_KEY = env("ORQELO_INTERNAL_KEY", default="")
# Prometheus scrape token for GET /metrics. Empty = /metrics answers 404.
METRICS_TOKEN = env("METRICS_TOKEN", default="")
# Set only while rotating: deliveries are signed with both (X-Webhook-Signature-V2-Previous).
ORQELO_WEBHOOK_SECRET_PREVIOUS = env("ORQELO_WEBHOOK_SECRET_PREVIOUS", default="")
WEBHOOK_MAX_ATTEMPTS = env.int("WEBHOOK_MAX_ATTEMPTS", default=8)
# Analytics: 1-day and 7-day snapshots of published posts. YouTube works with
# the scopes we already request. Instagram/Facebook need extra Meta
# permissions (instagram_manage_insights) and App Review, so they're opt-in.
ANALYTICS_ENABLED = env.bool("ANALYTICS_ENABLED", default=True)
ANALYTICS_META = env.bool("ANALYTICS_META", default=False)
# Instagram "first comment" (e.g. hashtags under the post). Needs the
# instagram_manage_comments permission (App Review) and accounts reconnected
# after it's turned on; off until then.
INSTAGRAM_FIRST_COMMENT = env.bool("INSTAGRAM_FIRST_COMMENT", default=False)
# Comments inbox (Facebook, Instagram, YouTube): needs pages_manage_engagement,
# instagram_manage_comments and youtube.force-ssl, so App Review/verification
# and reconnecting accounts; off until then.
COMMENTS_INBOX = env.bool("COMMENTS_INBOX", default=False)
# Uploaded media not attached to any post is deleted after this many days.
MEDIA_ORPHAN_DAYS = env.int("MEDIA_ORPHAN_DAYS", default=7)

# --- Error tracking (optional) -------------------------------------------
SENTRY_DSN = env("SENTRY_DSN", default="")
if SENTRY_DSN:
    import sentry_sdk

    # Django and Celery integrations are enabled automatically when installed.
    sentry_sdk.init(
        dsn=SENTRY_DSN,
        environment=env("SENTRY_ENVIRONMENT", default="production"),
        traces_sample_rate=env.float("SENTRY_TRACES_SAMPLE_RATE", default=0.0),
        # Keep tokens and user data out of reports: no user info, no request
        # bodies, and no local variables (adapters hold access tokens in locals).
        data_collection={"user_info": False, "http_bodies": [], "stack_frame_variables": False},
    )

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "filters": {"request_id": {"()": "config.request_id.RequestIDFilter"}},
    "formatters": {
        "default": {"format": "%(asctime)s %(levelname)s %(name)s [rid=%(request_id)s] %(message)s"},
    },
    "handlers": {"console": {"class": "logging.StreamHandler", "filters": ["request_id"],
                             "formatter": "default"}},
    "root": {"handlers": ["console"], "level": env("LOG_LEVEL", default="INFO")},
}
