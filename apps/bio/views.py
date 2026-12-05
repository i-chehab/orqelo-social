"""Public page and click redirect. No login, no cookies, nothing about the
visitor is stored: only a per-link daily click count."""
from django.db.models import F
from django.http import Http404, HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.views.decorators.cache import cache_control
from django.views.decorators.http import require_GET

from apps.posts import utm
from apps.posts.models import PostTarget

from .models import BioClick, BioPage

RECENT = 6
LABELS = {
    "en": {"recent": "Latest posts"},
    "ar": {"recent": "آخر المنشورات"},
}


def _page(slug) -> BioPage:
    page = get_object_or_404(BioPage.objects.select_related("tenant"), slug=slug.lower())
    if not page.enabled or not page.tenant.is_active:
        raise Http404
    return page


def recent_posts(page: BioPage):
    if not page.show_recent_posts:
        return []
    targets = (PostTarget.objects.select_related("post", "account")
               .filter(post__tenant=page.tenant, status=PostTarget.Status.PUBLISHED)
               .exclude(external_url="").order_by("-published_at")[:RECENT * 3])
    seen, out = set(), []
    for t in targets:  # one entry per post, even if it went to several accounts
        if t.post_id in seen:
            continue
        seen.add(t.post_id)
        first = t.post.media.order_by("postmedia__position").first()
        out.append({"id": t.id, "go": f"post:{t.id}", "caption": (t.raw_caption or "")[:90], "platform": t.account.platform,
                    "image": (first.public_url if first.kind == "image" else first.thumbnail_url) if first else ""})
        if len(out) == RECENT:
            break
    return out


@require_GET
@cache_control(public=True, max_age=60)
def public_page(request, slug):
    page = _page(slug)
    lang = page.language if page.language in LABELS else "en"
    return render(request, "bio/page.html", {
        "page": page, "rtl": lang == "ar", "lang": lang, "t": LABELS[lang],
        "links": [link for link in page.links if link.get("url")], "posts": recent_posts(page),
    })


def _count(page, link_id):
    today = timezone.localdate()
    row, _ = BioClick.objects.get_or_create(page=page, link_id=link_id, day=today)
    BioClick.objects.filter(pk=row.pk).update(count=F("count") + 1)


@require_GET
def go(request, slug, link_id):
    """Count the click and redirect. Only to URLs saved on the page or posts
    published from here, so it can't be used as an open redirect."""
    page = _page(slug)
    if link_id.startswith("post:"):
        try:
            target = PostTarget.objects.get(id=int(link_id[5:]), post__tenant=page.tenant,
                                            status=PostTarget.Status.PUBLISHED)
        except (ValueError, PostTarget.DoesNotExist):
            raise Http404
        url = target.external_url
    else:
        link = next((x for x in page.links if x.get("id") == link_id), None)
        if not link:
            raise Http404
        url = utm.tag_url(link["url"], "linkinbio", page.tenant.utm_campaign or utm.DEFAULT_CAMPAIGN,
                          list(page.tenant.utm_domains or []))
    if not url.startswith(("https://", "http://")):
        raise Http404
    _count(page, link_id)
    resp = HttpResponseRedirect(url)
    resp["Cache-Control"] = "no-store"
    resp["Referrer-Policy"] = "no-referrer-when-downgrade"
    return resp
