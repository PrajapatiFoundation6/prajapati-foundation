import hmac
import logging
import threading
from datetime import timedelta

from django.conf import settings
from django.contrib import messages
from django.core.paginator import Paginator
from django.db import connections
from django.http import JsonResponse,HttpResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from .forms import ContactForm, DonationProofForm, StudentHelpForm, VolunteerForm
from .models import (
    DonationProof,
    FundReport,
    GalleryImage,
    GovScheme,
    News,
    SchemeUpdate,
    Volunteer,
)
from .news_sources import (
    CAT_KUMHAR,
    CAT_PRAJAPATI,
    CAT_RAEBARELI,
    CATEGORY_ORDER,
    RETENTION_DAYS,
)
from .ratelimit import ratelimit

logger = logging.getLogger(__name__)

# ── Page sizes / limits ────────────────────────────────────────────────────
HOME_CAROUSEL_LIMIT = 8
GALLERY_PAGE_SIZE = 24
VOLUNTEER_PAGE_SIZE = 20
ABOUT_VOLUNTEER_PREVIEW = 10
FUND_REPORT_PAGE_SIZE = 12
NEWS_LIST_LIMIT = 60

# News filter: URL me English slug (clean URL), DB me Hindi category naam
CATEGORY_SLUGS = {
    "raebareli": CAT_RAEBARELI,
    "prajapati": CAT_PRAJAPATI,
    "kumhar": CAT_KUMHAR,
}
SLUG_BY_CAT = {v: k for k, v in CATEGORY_SLUGS.items()}

_job_locks = {"news": threading.Lock(), "schemes": threading.Lock()}


# ─────────────────────────────────────────────────────────────────────────
# Small helpers
# ─────────────────────────────────────────────────────────────────────────

def _same(a, b) -> bool:
    """Constant-time compare. Bytes me encode karte hain taaki non-ASCII
    input pe TypeError (500) na aaye."""
    return hmac.compare_digest(
        str(a or "").encode("utf-8"),
        str(b or "").encode("utf-8"),
    )


# ─────────────────────────────────────────────────────────────────────────
# Public pages
# ─────────────────────────────────────────────────────────────────────────

def home(request):
    # Carousel ke liye sirf latest few photos, poori gallery load nahi hogi
    images = list(GalleryImage.objects.order_by("-uploaded_at")[:HOME_CAROUSEL_LIMIT])
    return render(request, "pages/index.html", {"images": images})


@ratelimit("join", limit=10, window=3600)
def join(request):
    if request.method == "POST":
        form = VolunteerForm(request.POST, request.FILES)
        if form.is_valid():
            form.save()
            messages.success(request, "Application submitted successfully!")
            return redirect("join")
        messages.error(request, "Kuch fields sahi se bharein aur dobara try karein.")
        return render(request, "pages/join.html", {"form": form})

    return render(request, "pages/join.html", {"form": VolunteerForm()})


def volunteers(request):
    qs = Volunteer.objects.filter(approved=True).order_by("-created")
    page_obj = Paginator(qs, VOLUNTEER_PAGE_SIZE).get_page(request.GET.get("page"))
    return render(request, "pages/volunteers.html", {
        "volunteers": page_obj,
        "page_obj": page_obj,
    })


def about(request):
    # About page pe sirf preview, poori list /volunteers/ pe hai
    approved = list(
        Volunteer.objects.filter(approved=True).order_by("-created")[:ABOUT_VOLUNTEER_PREVIEW]
    )
    return render(request, "pages/about.html", {"volunteers": approved})


def gallery(request):
    qs = GalleryImage.objects.order_by("-uploaded_at")
    page_obj = Paginator(qs, GALLERY_PAGE_SIZE).get_page(request.GET.get("page"))
    return render(request, "pages/gallery.html", {
        "images": page_obj,
        "page_obj": page_obj,
    })


@ratelimit("education", limit=10, window=3600)
def education(request):
    if request.method == "POST":
        form = StudentHelpForm(request.POST)
        if form.is_valid():
            form.save()
            messages.success(request, "Request submitted successfully")
            return redirect("education")
        messages.error(request, "Kuch fields sahi se bharein aur dobara try karein.")
        return render(request, "pages/education.html", {"form": form})

    return render(request, "pages/education.html", {"form": StudentHelpForm()})


@ratelimit("contact", limit=10, window=3600)
def contact(request):
    if request.method == "POST":
        form = ContactForm(request.POST)
        if form.is_valid():
            form.save()
            messages.success(request, "Message sent successfully")
            return redirect("contact")
        messages.error(request, "Kuch fields sahi se bharein aur dobara try karein.")
        return render(request, "pages/contact.html", {"form": form})

    return render(request, "pages/contact.html", {"form": ContactForm()})


# ─────────────────────────────────────────────────────────────────────────
# Donation (manual UPI QR + screenshot proof)
# Razorpay wala purana flow ab main/razorpay_views.py me hai (KYC ke baad
# wapas chalu karna ho to wahin se urls.py me jodna).
# ─────────────────────────────────────────────────────────────────────────

@ratelimit("donation_proof", limit=10, window=3600)
def donation(request):
    if request.method == "POST":
        form = DonationProofForm(request.POST, request.FILES)
        if form.is_valid():
            form.save()
            messages.success(request, "Donation details submit ho gayi")
            return redirect("donation")
        messages.error(request, "Kuch fields sahi se bharein aur dobara try karein.")
    else:
        form = DonationProofForm()

    donors = DonationProof.objects.filter(
        status="verified", show_public=True
    ).order_by("-created")[:12]

    return render(request, "pages/donation.html", {"form": form, "donors": donors})


# ─────────────────────────────────────────────────────────────────────────
# Fund usage
# ─────────────────────────────────────────────────────────────────────────

def fund_usage(request):
    kind = request.GET.get("type", "").strip()
    valid_types = {value for value, _ in FundReport.TYPE_CHOICES}

    qs = FundReport.objects.filter(is_published=True)
    if kind in valid_types:
        qs = qs.filter(report_type=kind)
    else:
        kind = ""

    page_obj = Paginator(qs, FUND_REPORT_PAGE_SIZE).get_page(request.GET.get("page"))
    return render(request, "pages/fund_usage.html", {
        "reports": page_obj,
        "page_obj": page_obj,
        "types": FundReport.TYPE_CHOICES,
        "active_type": kind,
        "extra_qs": f"&type={kind}" if kind else "",
    })


# ─────────────────────────────────────────────────────────────────────────
# News
#
# News sirf Prajapati samaj ki hai aur sirf pichle RETENTION_DAYS (15) din ki.
# Fetch + cleanup request ke andar nahi chalta: cron-job.org se
#   POST /cron/fetch-news/   (header: X-Cron-Key: <CRON_SECRET>)
# ya manually:  python manage.py fetch_news
# ─────────────────────────────────────────────────────────────────────────

def news(request):
    """URL: /news/?category=raebareli | prajapati | kumhar"""
    raw = request.GET.get("category", "").strip()
    category = CATEGORY_SLUGS.get(raw, raw)   # purane Hindi-naam wale links bhi chalte rahenge
    since = timezone.now() - timedelta(days=RETENTION_DAYS)

    base_qs = News.objects.filter(published_date__gte=since)

    qs = base_qs.order_by("-published_date")
    if category:
        qs = qs.filter(category=category)
    news_list = list(qs[:NEWS_LIST_LIMIT])

    existing = set(
        base_qs.exclude(category="").order_by().values_list("category", flat=True).distinct()
    )
    names = [c for c in CATEGORY_ORDER if c in existing]
    names += sorted(existing - set(CATEGORY_ORDER))
    categories = [(SLUG_BY_CAT.get(c, c), c) for c in names]   # (slug, Hindi naam)

    return render(request, "pages/news.html", {
        "news_list": news_list,
        "categories": categories,
        "active_category": category,
        "retention_days": RETENTION_DAYS,
    })


# ─────────────────────────────────────────────────────────────────────────
# Cron endpoints (cron-job.org)
# ─────────────────────────────────────────────────────────────────────────

def _cron_authorized(request) -> bool:
    secret = getattr(settings, "CRON_SECRET", "")
    key = request.headers.get("X-Cron-Key", "")
    # CRON_SECRET empty ho to endpoint band rahega
    return bool(secret) and _same(key, secret)


def _run_in_background(fn, label, lock) -> bool:
    """
    Kaam thread me chalao taaki cron ko turant response mile. Lock se ek hi
    type ke do job ek saath nahi chalte. Returns True agar job start hua.
    """
    if not lock.acquire(blocking=False):
        logger.warning("%s already running — skipped", label)
        return False

    def _run():
        try:
            logger.info("%s finished: %s", label, fn())
        except Exception:
            logger.exception("%s failed", label)
        finally:
            connections.close_all()   # thread ka DB connection band
            lock.release()

    try:
        threading.Thread(target=_run, daemon=True).start()
    except Exception:
        lock.release()
        raise
    return True


def _news_job():
    from . import news_fetcher      # import yahan: import error ho to bhi cron 500 na de
    return news_fetcher.run_news_job()


def _scheme_job():
    from . import scheme_fetcher
    return scheme_fetcher.fetch_scheme_updates()


@csrf_exempt
@require_POST
def cron_fetch_news(request):
    """curl -X POST -H "X-Cron-Key: <CRON_SECRET>" https://www.prajapatifoundation.in/cron/fetch-news/"""
    if not _cron_authorized(request):
        return JsonResponse({"ok": False, "error": "Unauthorized"}, status=403)

    started = _run_in_background(_news_job, "News job", _job_locks["news"])
    return JsonResponse({"ok": True, "started": started}, status=202 if started else 200)


@csrf_exempt
@require_POST
def cron_fetch_schemes(request):
    """curl -X POST -H "X-Cron-Key: <CRON_SECRET>" https://www.prajapatifoundation.in/cron/fetch-schemes/"""
    if not _cron_authorized(request):
        return JsonResponse({"ok": False, "error": "Unauthorized"}, status=403)

    started = _run_in_background(_scheme_job, "Scheme fetch", _job_locks["schemes"])
    return JsonResponse({"ok": True, "started": started}, status=202 if started else 200)


# ─────────────────────────────────────────────────────────────────────────
# Artisan Support
# ─────────────────────────────────────────────────────────────────────────

def artisan_support(request):
    """Curated schemes + PIB se auto-fetched announcements."""
    category = request.GET.get("category", "").strip()

    schemes_qs = GovScheme.objects.filter(is_active=True)
    updates_qs = SchemeUpdate.objects.all()
    if category:
        schemes_qs = schemes_qs.filter(category=category)
        updates_qs = updates_qs.filter(category=category)

    return render(request, "pages/artisan_support.html", {
        "schemes": schemes_qs,
        "updates": updates_qs[:15],
        "categories": GovScheme.CATEGORY_CHOICES,
        "active_category": category,
    })
def healthz(request):
    return HttpResponse("ok", content_type="text/plain")