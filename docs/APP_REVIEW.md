# Platform review pack

What each platform needs before Social Studio can be used by tenants who are not
on the app's own team, what to submit, and what in this repo still has to change
first. Checked against each platform's developer docs in December 2026 (links at
the end of each section). Platforms change these rules; re-read the linked pages
before submitting.

Shared prerequisites, all owned by Orqelo (not by this repo):
- **A public homepage** that describes the product (not just a login page), on a
  domain you own, linking the **privacy policy** and terms.
- **Privacy policy** covering: what is read from each platform (profile/page
  names, IDs, post status, engagement counts), that tokens are encrypted at
  rest, how long data is kept, and how to delete it (disconnect, tenant deletion,
  Meta's data-deletion callback).
- **A test tenant** with a reviewer login, and test social accounts per platform.

| Platform | Works today without review | Needed for real customers |
|---|---|---|
| Meta (Facebook Pages, Instagram) | only people with a role on the Meta app | Business Verification + App Review for Advanced Access |
| TikTok | inbox drafts once `video.upload` is approved; direct post: 5 users/24 h, private only | `video.upload` approval; audit for direct post |
| YouTube | uploads land **private** | API compliance audit; OAuth sensitive-scope verification; quota extension |
| LinkedIn (members) | yes: Share on LinkedIn is self-serve | nothing more |
| LinkedIn (Company Pages) | no | Community Management API: Development, then Standard tier |

---

## Public pages the reviews ask for

The app now serves them itself: home page `<app>/`, privacy policy
`<app>/privacy`, terms `<app>/terms` (EN/AR, the company name, country and
contact come from `STUDIO_LEGAL_NAME`, `STUDIO_LEGAL_COUNTRY`,
`STUDIO_CONTACT_EMAIL`). The texts are a starting point written for what the
product does (including Google's Limited Use and YouTube terms wording):
have a lawyer review them before submitting. Meta's data deletion callback
stays at `<api>/oauth/meta/data-deletion`.

## Meta: Facebook Pages + Instagram

**Access model.** An app that serves multiple businesses through Facebook Login
needs Advanced Access, which requires App Review. Business Verification is
required for every app requesting Advanced Access. Advanced permissions also
bring a Data Protection Assessment after approval.

**Permissions to request** (this repo's defaults, `META_OAUTH_SCOPES`). Meta
names "unneeded permissions" as a common rejection reason, so the defaults were
cut to what publishing uses (Dec 2026: `pages_manage_engagement` removed;
`pages_read_user_engagement` moved behind `ANALYTICS_META`).

| Permission | Why we need it (say this in the submission) |
|---|---|
| `pages_show_list` | List the Pages the user manages so they pick which to connect. |
| `pages_read_engagement` | Required with `pages_manage_posts` to publish Page posts, videos, reels and stories, and by Instagram publishing through Facebook Login. |
| `pages_manage_posts` | Publish the posts, photos, videos, reels and stories the user scheduled, to their own Page. |
| `business_management` | Pages owned through a business portfolio; part of Meta's default set for Instagram content management. |
| `instagram_basic` | Read the linked Instagram professional account's ID and username to show which account receives posts. |
| `instagram_content_publish` | Publish the user's scheduled photos, carousels, reels and stories to their Instagram professional account. |
| `instagram_manage_insights` *(only with `ANALYTICS_META`)* | 1-day and 7-day reach/likes/comments/saves of posts published through the app, shown on the Analytics page. |
| `pages_read_user_engagement` *(only with `ANALYTICS_META`)* | Reaction/comment/share counts of Page posts published through the app. |
| `pages_manage_engagement` *(only with `COMMENTS_INBOX`)* | Reply, as the Page, to comments on posts the user published through the app, from the app's comments inbox. Comments are read only for those posts. |
| `instagram_manage_comments` *(with `INSTAGRAM_FIRST_COMMENT` or `COMMENTS_INBOX`)* | First comment: add the comment the user wrote in the composer (usually hashtags) right after the post is published. Comments inbox: read comments on posts published through the app and send the replies the user writes. Accounts connected before either is turned on must reconnect. |

Submit analytics permissions in a later round if you want the first review small.

**Screencast** (one per permission is allowed; one continuous recording covering
all is easier to review). English UI, captions on:
1. Log in to Orqelo → Social Studio → Accounts → Connect Meta.
2. Show the full Facebook Login dialog: pick the Page(s) and the Instagram
   account, grant each permission.
3. Back in Accounts: the Page and the Instagram account appear (`pages_show_list`, `instagram_basic`).
4. New post → pick both accounts → caption + image → Publish now → open the
   post drawer, status "Published", follow "View post" to Facebook and Instagram.
5. Repeat with a reel (video) and a story.
6. Disconnect the Page; show that it's gone.
7. With analytics: Analytics page showing the counts for those posts.

**App settings:** Data Deletion Request URL `https://studio.orqelo.com/oauth/meta/data-deletion`
(implemented), Privacy Policy URL, App icon, category, contact email.

**Know before you submit**
- Instagram Stories through the API are for **business** accounts only, not
  creator accounts (Meta's Instagram overview).
- If a Page is reached through a business portfolio role, Meta's Instagram
  publishing docs say `ads_management` and `ads_read` are also needed. Not
  requested by default; add via `META_OAUTH_SCOPES` only if testing hits it.
- Facebook Reels: 30 API-published reels per Page per 24 h (already enforced).

Sources: [Permissions reference](https://developers.facebook.com/docs/permissions) ·
[Instagram App Review](https://developers.facebook.com/documentation/instagram-platform/app-review) ·
[Instagram content publishing](https://developers.facebook.com/docs/instagram-platform/content-publishing/) ·
[Video API overview](https://developers.facebook.com/documentation/video-api/overview) ·
[Reels publishing](https://developers.facebook.com/docs/video-api/guides/reels-publishing) ·
[Page Stories](https://developers.facebook.com/documentation/video-api/page-stories-api) ·
[App Review tutorial](https://developers.facebook.com/documentation/resp-plat-initiatives/individual-processes/app-review/submission-guide) ·
[Data deletion callback](https://developers.facebook.com/docs/development/create-an-app/app-dashboard/data-deletion-callback)

---

## TikTok

**Scopes:** `user.info.basic`, `video.upload` (inbox drafts; the app must be
approved for it), and `video.publish` only when `TIKTOK_DIRECT_POST` is on.

**Unaudited direct posting** (from TikTok's sharing guidelines): at most 5 users
can post in 24 hours, their accounts must be private, and every post is
`SELF_ONLY`. An audit lifts this. All clients also have a daily cap per creator
(TikTok says typically about 15 posts).

**This repo today:** inbox mode by default (the creator finishes in the TikTok
app), which avoids the direct-post rules below. TikTok asks apps to tell users
to tap the inbox notification; the composer already says so.

**Direct-post UX (done, Dec 2026; active when `TIKTOK_DIRECT_POST` is on).**
The composer now follows TikTok's rules:

| Requirement (TikTok's guidelines) | How it's met |
|---|---|
| Show the creator's nickname from `creator_info` | "Posting to {nickname} @username" with avatar, per account |
| Stop when the creator can't post now | creator_info errors block the post in Checks; at publish time `spam_risk_too_many_posts` / `reached_active_user_cap` reschedule instead of failing |
| Video length vs `max_video_post_duration_sec` | checked in the composer and again at publish |
| Privacy from `privacy_level_options`, no default | dropdown starts at "Choose…"; only levels every chosen creator allows |
| Comment / Duet / Stitch off by default, greyed out if disabled by the creator; photos show only Comment | yes; the creator's settings also win at publish time |
| Commercial content disclosure with "Your brand" / "Branded content", labels, can't post until one is chosen, branded can't be private | yes ("Only me" is disabled while Branded content is on) |
| Consent line above the buttons | Music Usage Confirmation; adds the Branded Content Policy (linked) when branded |
| Preview; processing may take a few minutes | preview exists; a notice appears after posting |

Not linked: the Music Usage Confirmation (no official URL confirmed; plain text).
**Screencast for the audit:** connect TikTok → composer with a video → show each
item in the table above → post → status in the drawer → the post on TikTok.

Sources: [Content sharing guidelines](https://developers.tiktok.com/doc/content-sharing-guidelines) ·
[Upload content (inbox)](https://developers.tiktok.com/doc/content-posting-api-get-started-upload-content) ·
[Revoke access token](https://developers.tiktok.com/docs/en/oauth-revoke-a-user-access-token)

---

## YouTube (Google)

Three separate things:

1. **API compliance audit** (YouTube). Videos uploaded through `videos.insert`
   from unverified API projects created after 28 July 2020 are locked to
   private; each project must pass an audit to lift it. Apply with the
   *YouTube API Services – Audit and Quota Extension Form*. Do this before any
   customer uploads. Third-party write-ups (not Google's docs) report that these
   locks can't be appealed, so the fix would be re-uploading.
2. **Quota.** The default is 100 `videos.insert` calls per day **per project**,
   which here means across all tenants together. Request more in the same form,
   sized to expected uploads/day.
3. **OAuth verification** (Google Cloud). `youtube.upload` and
   `youtube.readonly` are sensitive scopes, so the consent screen must be
   verified before the public can grant them. Google states this typically
   takes 3-5 business days. Requirements: homepage on a verified domain you own
   describing the app; privacy policy on the same domain, linked from the
   homepage and from the consent screen (same URL); a justification per scope;
   a demo video showing the whole flow including the complete consent screen.

**Scopes and justification**
| Scope | Why |
|---|---|
| `youtube.upload` | Upload the videos the user scheduled to their own channel. |
| `youtube.readonly` | Read the connected channel's ID and name, and view counts of videos the app uploaded (Analytics page). |
| `youtube.force-ssl` *(only with `COMMENTS_INBOX`)* | List comment threads on videos the app uploaded (commentThreads.list) and post the replies the user writes (comments.insert). |

**Demo video:** Accounts → Connect YouTube → full Google consent screen →
channel appears → schedule a video → published → open it on YouTube → Analytics
shows its views → Disconnect.

Sources: [videos.insert](https://developers.google.com/youtube/v3/docs/videos/insert) ·
[Quota and compliance audits](https://developers.google.com/youtube/v3/guides/quota_and_compliance_audits) ·
[Sensitive scope verification](https://developers.google.com/identity/protocols/oauth2/production-readiness/sensitive-scope-verification) ·
[Verification requirements](https://support.google.com/cloud/answer/13464321)

---

## LinkedIn

**Members (personal profiles): ready.** "Share on LinkedIn" (`w_member_social`)
and "Sign In with LinkedIn using OpenID Connect" (`openid`, `profile`) are
self-serve products added in the Developer Portal. No review.

**Company Pages** (`LINKEDIN_ORGANIZATIONS`, off): need the Community
Management API, a vetted product with a Development tier (limited call volume,
expected to finish the integration within 12 months) and a Standard tier for
production. The Development request is checked for: an approved use case, a
verified business email, a verified organization, its website and domain, and
verification of the app by a super admin of the organization's LinkedIn Page.
The app name must not contain LinkedIn's or Microsoft's names or logos. A
rejected app can't re-apply: you create a new app. Standard tier asks for a
screen recording.

Sources: [Getting access](https://learn.microsoft.com/en-us/linkedin/shared/authentication/getting-access) ·
[Community Management app review](https://learn.microsoft.com/en-us/linkedin/marketing/community-management-app-review) ·
[Increasing access](https://learn.microsoft.com/en-us/linkedin/marketing/increasing-access)

---

## X (Twitter)

No app review: any developer account can post for users who connect.
What gates it is money: the X API is pay-per-use, billed to the app. Buy
credits and set a spending limit in the X Developer Console before inviting
customers, and decide whether link posts (much pricier) are allowed
(`X_ALLOW_LINKS`). Source: [X API pricing](https://docs.x.com/x-api/getting-started/pricing).

---

## Suggested order

1. Now: homepage + privacy policy + Business Verification (Meta) + Google domain
   verification. These gate everything else and take the longest.
2. YouTube audit + quota form (before any customer uploads).
3. Meta App Review with the six publishing permissions.
4. TikTok `video.upload` approval (inbox mode works after that).
5. Later: TikTok direct-post audit; LinkedIn
   Community Management; Meta analytics permissions.
