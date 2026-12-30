"""
Views and JSON endpoints for Fix My City.
"""

from collections import defaultdict
from datetime import timedelta
import json
import re
from types import SimpleNamespace
import requests
from PIL import Image as PilImage, UnidentifiedImageError
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.db.models import Count, F, Q, Sum
from django.http import Http404, HttpResponse, HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext as _, gettext_lazy
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_POST
from .models import CustomUser, Department, Issue, IssueImage, IssueNotification, OTPRecord, StatusHistory, Upvote, Ward
from .forms import (
    IssueForm, MunicipalTriageForm, CitizenRegistrationForm,
    OfficialRegistrationForm, LoginForm, OTPVerifyForm, UserProfileUpdateForm
)
from .otp_service import (
    send_verification_otp,
    verify_otp_code,
    normalize_identifier,
    send_email_verification_link,
    verify_email_verification_token,
)
from .image_verifier import verify_civic_image
from .campaign_utils import generate_social_campaign_data
from .pdf_generator import generate_petition_pdf
from .notifications import notify_issue_resolved, send_council_threshold_email
from .context_processors import get_notification_recipient_filter



def _build_seven_day_promo_slides():
    """
    Builds the 7-Day Promotion & Civic Spotlight Banner Slideshow cards.
    1. Authority Member Promotion Cards: Officials who solved upvoted problems (featured for 7 days with Credit Score).
    2. General Citizen Promotion Cards: Citizens who reported problems & alerted authorities (featured for 7 days with Credit Score & Authority Prize).
    """
    now = timezone.now()
    seven_days_ago = now - timedelta(days=7)
    slides = []

    # 1. Authority Members who solved upvoted problems (7-day window first, fallback to recent resolved)
    resolved_qs = Issue.objects.select_related('ward', 'department', 'resolved_by').filter(
        status='Resolved'
    ).order_by('-resolved_at', '-upvotes_count')

    recent_resolved = list(resolved_qs.filter(resolved_at__gte=seven_days_ago)[:3])
    if not recent_resolved:
        recent_resolved = list(resolved_qs[:3])

    default_official = CustomUser.objects.filter(role='OFFICIAL').select_related('assigned_ward', 'assigned_department').first()

    for issue in recent_resolved[:3]:
        official = issue.resolved_by or default_official
        if official:
            official_name = official.get_full_name() or official.username
            designation = official.designation or "Municipal Executive Engineer"
            credit_score = max(official.credit_score, 450 + issue.upvotes_count * 12)
            avatar_url = official.avatar_url
        else:
            official_name = issue.ward.councillor_name if issue.ward else "Engr. Md. Mofizur Rahman"
            designation = "Ward Councillor & Engineering Lead"
            credit_score = 620 + issue.upvotes_count * 10
            avatar_url = "/static/img/avatar_official.svg"

        ref_time = issue.resolved_at or issue.updated_at or now
        elapsed_days = max(0, (now - ref_time).days)
        days_left = max(1, 7 - min(elapsed_days, 6))

        slides.append({
            'slide_type': 'authority',
            'badge_label': '🏛️ AUTHORITY PUBLIC SUPPORT SPOTLIGHT • 7-DAY FEATURE',
            'person_name': official_name,
            'person_role': designation,
            'ward_label': f"{issue.ward.ward_number} ({issue.ward.name})" if issue.ward else "Dhaka Municipal Jurisdiction",
            'credit_score': credit_score,
            'prize_or_pledge': "Public Support Verified • Rapid Action Award",
            'issue_id': issue.id,
            'issue_title': issue.title,
            'issue_category': issue.category,
            'upvotes': issue.upvotes_count,
            'photo_url': issue.resolution_proof_photo.url if issue.resolution_proof_photo else (issue.photo.url if issue.photo else None),
            'avatar_url': avatar_url,
            'days_left': days_left,
            'action_summary': issue.resolution_notes or "Dispatched emergency municipal work crew and resolved community-upvoted hazard.",
        })

    # 2. General Citizens who posted problems and called the authority (7-day window)
    escalated_qs = Issue.objects.select_related('ward', 'department', 'reporter').filter(
        upvotes_count__gte=10
    ).order_by('-upvotes_count', '-created_at')

    recent_citizen_issues = list(escalated_qs.filter(created_at__gte=seven_days_ago)[:3])
    if not recent_citizen_issues:
        recent_citizen_issues = list(escalated_qs[:3])

    for issue in recent_citizen_issues[:3]:
        reporter = issue.reporter
        citizen_name = issue.reporter_name or (reporter.get_full_name() if reporter else "Arif Ahmed")
        if reporter:
            credit_score = max(reporter.credit_score, 220 + issue.upvotes_count * 8)
            prize_title = reporter.authority_prize_title or f"Prized by {issue.ward.ward_number if issue.ward else 'Local'} Authority • Civic Hero Crest"
            avatar_url = reporter.avatar_url
        else:
            credit_score = 240 + issue.upvotes_count * 7
            prize_title = f"Prized by {issue.ward.ward_number if issue.ward else 'Local'} Councillor • Civic Vigilance Award"
            avatar_url = "/static/img/avatar_citizen.svg"

        elapsed_days = max(0, (now - issue.created_at).days)
        days_left = max(1, 7 - min(elapsed_days, 6))

        slides.append({
            'slide_type': 'citizen',
            'badge_label': '🌟 CITIZEN CIVIC CHAMPION • PRIZED BY LOCAL AUTHORITY',
            'person_name': citizen_name,
            'person_role': 'Verified Community Reporter & Authority Caller',
            'ward_label': f"{issue.ward.ward_number} ({issue.ward.name})" if issue.ward else "Dhaka Municipal Ward",
            'credit_score': credit_score,
            'prize_or_pledge': prize_title,
            'issue_id': issue.id,
            'issue_title': issue.title,
            'issue_category': issue.category,
            'upvotes': issue.upvotes_count,
            'photo_url': issue.photo.url if issue.photo else None,
            'avatar_url': avatar_url,
            'days_left': days_left,
            'action_summary': f"Reported critical {issue.category.lower()} hazard and mobilized {issue.upvotes_count} citizen upvotes to alert {issue.ward.councillor_name if issue.ward else 'Municipal Authority'}.",
        })

    # Interleave authority and citizen slides so the auto-slideshow alternates smoothly
    auth_slides = [s for s in slides if s['slide_type'] == 'authority']
    cit_slides = [s for s in slides if s['slide_type'] == 'citizen']

    if not auth_slides:
        official_name = (default_official.get_full_name() or default_official.username) if default_official else "Engr. Md. Mofizur Rahman"
        auth_slides.append({
            'slide_type': 'authority',
            'badge_label': '🏛️ AUTHORITY PUBLIC SUPPORT SPOTLIGHT • 7-DAY FEATURE',
            'person_name': official_name,
            'person_role': default_official.designation if (default_official and default_official.designation) else "Ward Councillor & Engineering Lead",
            'ward_label': f"{default_official.assigned_ward.ward_number} ({default_official.assigned_ward.name})" if (default_official and default_official.assigned_ward) else "Ward 19 (Banani & Gulshan)",
            'credit_score': default_official.credit_score if default_official else 860,
            'prize_or_pledge': "Public Support Verified • Rapid Action Award",
            'issue_id': 1,
            'issue_title': "24/7 Emergency Municipal Road & Drainage Response Unit",
            'issue_category': "Infrastructure",
            'upvotes': 42,
            'photo_url': None,
            'avatar_url': default_official.avatar_url if default_official else "/static/img/avatar_official.svg",
            'days_left': 7,
            'action_summary': "Mobilizing rapid engineering repair teams to resolve community-upvoted civic defects within 48 hours.",
        })

    if not cit_slides:
        cit_slides.append({
            'slide_type': 'citizen',
            'badge_label': '🌟 CITIZEN CIVIC CHAMPION • PRIZED BY LOCAL AUTHORITY',
            'person_name': "Arif Ahmed",
            'person_role': "Verified Community Reporter & Authority Caller",
            'ward_label': "Ward 19 (Banani & Gulshan)",
            'credit_score': 640,
            'prize_or_pledge': "Prized by Ward 19 Authority • Gold Civic Vigilance Crest",
            'issue_id': 1,
            'issue_title': "Verified On-Site Hazard Reporting & Councillor Escalation",
            'issue_category': "Pothole",
            'upvotes': 46,
            'photo_url': None,
            'avatar_url': "/static/img/avatar_citizen.svg",
            'days_left': 7,
            'action_summary': "Reported critical road crater with camera EXIF proof and called the Ward Councillor to initiate repairs.",
        })

    interleaved = []
    max_len = max(len(auth_slides), len(cit_slides))
    for idx in range(max_len):
        if idx < len(auth_slides):
            interleaved.append(auth_slides[idx])
        if idx < len(cit_slides):
            interleaved.append(cit_slides[idx])

    return interleaved


CATEGORY_CARDS = [
    ('Pothole', gettext_lazy('Road'), gettext_lazy('Potholes & broken roads'), 'road.jpg'),
    ('Bridge', gettext_lazy('Bridge'), gettext_lazy('Bridges & culverts'), 'bridge.jpg'),
    ('Streetlight', gettext_lazy('Streetlight'), gettext_lazy('Lights & electrical'), 'streetlight.jpg'),
    ('Water Leak', gettext_lazy('Water Supply'), gettext_lazy('Pipe leaks & supply'), 'water.jpg'),
    ('Sanitation', gettext_lazy('Waste'), gettext_lazy('Garbage & sanitation'), 'waste.jpg'),
    ('Waterlogging', gettext_lazy('Drainage'), gettext_lazy('Waterlogging & drains'), 'drainage.jpg'),
    ('Footpath', gettext_lazy('Footpath'), gettext_lazy('Sidewalks & manholes'), 'footpath.jpg'),
    ('Other', gettext_lazy('Other'), gettext_lazy('Other civic issues'), 'other.jpg'),
]


def _build_category_cards():
    stats_by_cat = {
        row['category']: (row['total'], row['open_count'])
        for row in Issue.objects.values('category').annotate(
            total=Count('id'),
            open_count=Count('id', filter=~Q(status__in=['Resolved', 'Rejected'])),
        )
    }
    return [{
        'key': key, 'title': title, 'subtitle': sub,
        'image': f'img/categories/{img}',
        'total': stats_by_cat.get(key, (0, 0))[0],
        'open': stats_by_cat.get(key, (0, 0))[1],
    } for key, title, sub, img in CATEGORY_CARDS]


def _build_top_contributors(limit=6):
    """Most-contributing people (citizens + officials) for the hero carousel."""
    users = list(
        CustomUser.objects.filter(role__in=['CITIZEN', 'OFFICIAL'])
        .select_related('assigned_ward')
        .order_by('-credit_score')[:limit]
    )
    if not users:
        return []

    user_ids = [u.id for u in users]
    resolved_counts = dict(
        Issue.objects.filter(resolved_by_id__in=user_ids)
        .values_list('resolved_by_id')
        .annotate(c=Count('id'))
    )
    reported_stats = {
        row['reporter_id']: (row['c'], row['upv'] or 0)
        for row in Issue.objects.filter(reporter_id__in=user_ids)
        .values('reporter_id')
        .annotate(c=Count('id'), upv=Sum('upvotes_count'))
    }

    result = []
    for u in users:
        rep_count, upvotes = reported_stats.get(u.id, (0, 0))
        if u.role == 'OFFICIAL':
            count = resolved_counts.get(u.id, 0)
            stat_label = _('Issues Resolved')
        else:
            count = rep_count
            stat_label = _('Issues Reported')
        result.append({
            'name': u.get_full_name() or u.username,
            'username': u.username,
            'role': u.role,
            'designation': u.designation or (_('Municipal Official') if u.role == 'OFFICIAL' else _('Community Reporter')),
            'ward': u.assigned_ward.ward_number if u.assigned_ward else 'Faridpur Zilla',
            'avatar_url': u.avatar_url,
            'credit_score': u.credit_score,
            'count': count,
            'stat_label': stat_label,
            'upvotes': upvotes,
            'prize': u.authority_prize_title,
        })
    return result


def _get_user_votes_map(request, issue_ids):
    """
    Returns {issue_id: 'up' | 'down'} for the current authenticated user or session.
    Ensures report cards, detail pages, and map modals render consistent active vote states.
    """
    ids = [int(i) for i in issue_ids if i is not None]
    if not ids:
        return {}

    user = request.user if request.user.is_authenticated else None
    session_key = request.session.session_key

    if user and session_key:
        rows = Upvote.objects.filter(
            Q(issue_id__in=ids) & (Q(user=user) | Q(session_key=session_key))
        ).values('issue_id', 'user_id', 'vote_type')
    elif user:
        rows = Upvote.objects.filter(issue_id__in=ids, user=user).values('issue_id', 'user_id', 'vote_type')
    elif session_key:
        rows = Upvote.objects.filter(issue_id__in=ids, session_key=session_key).values('issue_id', 'user_id', 'vote_type')
    else:
        return {}

    votes_map = {}
    for row in rows:
        iid = row['issue_id']
        # Prefer explicit user-bound vote row over session fallback
        if iid not in votes_map or (user and row['user_id'] == user.id):
            votes_map[iid] = row['vote_type'] or 'up'
    return votes_map


def _can_user_edit_issue(request, issue):
    """Checks whether the current user or OTP-verified guest reporter owns this report."""
    if request.user.is_authenticated:
        return bool(request.user.is_superuser or (issue.reporter_id and issue.reporter_id == request.user.id))
    verified_phone = request.session.get('verified_reporter_phone', '')
    if verified_phone and issue.reporter_id is None and issue.reporter_phone and issue.reporter_phone == verified_phone:
        return True
    return False


def _attach_card_presentation_data(request, issues_iterable):
    """Attaches gallery_list, gallery_urls_json, and user_vote to an iterable of Issue instances."""
    issues_list = list(issues_iterable)
    votes_map = _get_user_votes_map(request, [iss.id for iss in issues_list])
    for iss in issues_list:
        gallery = iss.gallery_images
        iss.gallery_list = gallery
        iss.gallery_urls_json = json.dumps([g['url'] for g in gallery])
        iss.user_vote = votes_map.get(iss.id, '')
    return issues_list


def category_issues_view(request, category_key):
    """
    Dedicated page for a specific problem category (e.g., Road, Bridge, Streetlight).
    Displays all reported posts in that category as responsive, structured report cards.
    """
    cat_meta = next(
        ({'key': k, 'title': t, 'subtitle': s, 'image': f'img/categories/{img}'}
         for k, t, s, img in CATEGORY_CARDS if k == category_key),
        {'key': category_key, 'title': category_key, 'subtitle': 'Civic infrastructure reports', 'image': 'img/categories/other.jpg'}
    )
    qs = Issue.objects.select_related('ward', 'department', 'reporter').prefetch_related('images').filter(
        category=category_key
    ).order_by('-upvotes_count', '-created_at')
    issues_list = _attach_card_presentation_data(request, qs)
    open_count = sum(1 for iss in issues_list if iss.status not in ('Resolved', 'Rejected'))

    return render(request, 'issues/category_issues.html', {
        'category': cat_meta,
        'issues': issues_list,
        'total_count': len(issues_list),
        'open_count': open_count,
    })


def index_view(request):
    """
    Main Civic Infrastructure Dashboard (Map + Feed + Filters + Modal)
    """
    ward_filter = request.GET.get('ward', 'all')
    category_filter = request.GET.get('category', 'all')
    status_filter = request.GET.get('status', 'all')
    search_query = request.GET.get('search', '').strip()
    sort_by = request.GET.get('sort', 'upvotes')

    issues = Issue.objects.select_related('ward', 'department').prefetch_related('images').all()

    if ward_filter and ward_filter != 'all':
        issues = issues.filter(ward__id=ward_filter)

    if category_filter and category_filter != 'all':
        issues = issues.filter(category=category_filter)

    if status_filter and status_filter != 'all':
        issues = issues.filter(status=status_filter)

    if search_query:
        issues = issues.filter(
            Q(title__icontains=search_query) |
            Q(description__icontains=search_query) |
            Q(address__icontains=search_query) |
            Q(ward__name__icontains=search_query) |
            Q(ward__ward_number__icontains=search_query)
        )

    if sort_by == 'upvotes':
        issues = issues.order_by('-upvotes_count', '-created_at')
    elif sort_by == 'newest':
        issues = issues.order_by('-created_at')
    elif sort_by == 'oldest':
        issues = issues.order_by('created_at')

    # Aggregated civic statistics (single query)
    agg = Issue.objects.aggregate(
        total=Count('id'),
        in_progress=Count('id', filter=Q(status='In Progress')),
        resolved=Count('id', filter=Q(status='Resolved')),
    )
    total_count = agg['total'] or 0
    in_progress_count = agg['in_progress'] or 0
    resolved_count = agg['resolved'] or 0
    pending_count = max(0, total_count - in_progress_count - resolved_count)
    resolution_rate = round((resolved_count / total_count * 100), 1) if total_count > 0 else 0.0
    in_progress_pct = round((in_progress_count / total_count * 100), 1) if total_count > 0 else 0.0

    stats = {
        'total': total_count,
        'in_progress': in_progress_count,
        'resolved': resolved_count,
        'pending': pending_count,
        'rate': resolution_rate,
        'in_progress_pct': in_progress_pct,
        'resolved_plus_progress_pct': round(resolution_rate + in_progress_pct, 1),
    }

    wards = Ward.objects.all().order_by('ward_number')
    form = IssueForm()
    promo_slides = _build_seven_day_promo_slides()
    top_contributors = _build_top_contributors()
    category_cards = _build_category_cards()

    context = {
        'issues': issues,
        'stats': stats,
        'wards': wards,
        'promo_slides': promo_slides,
        'top_contributors': top_contributors,
        'category_cards': category_cards,
        'selected_ward': ward_filter,
        'selected_category': category_filter,
        'selected_status': status_filter,
        'search_query': search_query,
        'sort_by': sort_by,
        'form': form,
        'max_images': Issue.MAX_IMAGES,
        'verified_reporter_phone': request.session.get('verified_reporter_phone', ''),
    }
    return render(request, 'issues/index.html', context)


def issue_detail_view(request, issue_id):
    """
    Dedicated SEO-Indexable public page for an individual civic issue.
    Shows timeline, evidence slideshow, verification badge, and citizen action buttons.
    """
    issue = get_object_or_404(
        Issue.objects.select_related('ward', 'department', 'reporter').prefetch_related('images'),
        id=issue_id,
    )
    history = issue.status_logs.select_related('changed_by').all().order_by('timestamp')
    campaign = generate_social_campaign_data(issue, request)
    triage_form = MunicipalTriageForm(initial={
        'status': issue.status,
        'department': issue.department,
        'resolution_notes': issue.resolution_notes
    })
    gallery = issue.gallery_images
    issue.gallery_list = gallery
    issue.gallery_urls_json = json.dumps([g['url'] for g in gallery])
    user_vote = _get_user_votes_map(request, [issue.id]).get(issue.id, '')
    issue.user_vote = user_vote
    can_edit_issue = _can_user_edit_issue(request, issue)

    can_triage_issue = False
    if request.user.is_authenticated:
        u = request.user
        in_ward = bool(u.assigned_ward_id and issue.ward_id == u.assigned_ward_id)
        in_dept = bool(u.assigned_department_id and issue.department_id == u.assigned_department_id)
        can_triage_issue = bool(
            u.is_superuser or (u.role == 'OFFICIAL' and u.is_official_approved and (in_ward or in_dept))
        )

    context = {
        'issue': issue,
        'gallery_images': gallery,
        'gallery_images_json': json.dumps(gallery),
        'gallery_urls_json': issue.gallery_urls_json,
        'user_vote': user_vote,
        'can_edit_issue': can_edit_issue,
        'can_triage_issue': can_triage_issue,
        'edit_form': IssueForm(instance=issue) if can_edit_issue else None,
        'max_images': Issue.MAX_IMAGES,
        'history': history,
        'campaign': campaign,
        'triage_form': triage_form,
    }
    return render(request, 'issues/issue_detail.html', context)


def _get_client_ip(request):
    xff = request.META.get('HTTP_X_FORWARDED_FOR')
    if xff:
        return xff.split(',')[0].strip()
    return request.META.get('REMOTE_ADDR') or '127.0.0.1'


def _find_nearest_ward(lat, lng):
    best_ward = None
    best_dist = None
    for w in Ward.objects.all():
        d = (w.center_latitude - lat) ** 2 + (w.center_longitude - lng) ** 2
        if best_dist is None or d < best_dist:
            best_dist = d
            best_ward = w
    return best_ward


def service_worker_view(request):
    """Serves the PWA Service Worker at root scope (/sw.js) for offline reporting & sync."""
    sw_path = settings.BASE_DIR / 'static' / 'js' / 'sw.js'
    content = sw_path.read_text(encoding='utf-8') if sw_path.exists() else ''
    response = HttpResponse(content, content_type='application/javascript; charset=utf-8')
    response['Service-Worker-Allowed'] = '/'
    response['Cache-Control'] = 'no-cache'
    return response


@require_POST
@csrf_protect
def send_report_otp_api(request):
    """Dispatches a 6-digit phone OTP so citizens can report issues without creating a full account."""
    raw_phone = (request.POST.get('phone_number') or '').strip()
    norm_phone = normalize_identifier(raw_phone)
    if not norm_phone or '@' in norm_phone or len(norm_phone) < 10:
        return JsonResponse({
            'status': 'error',
            'message': _('Please enter a valid 11-digit Bangladeshi mobile number (e.g., 017XXXXXXXX).'),
        }, status=400)

    res = send_verification_otp(norm_phone, purpose='quick_report', full_name=_('Citizen Reporter'))
    if res['success']:
        payload = {'status': 'success', 'phone': norm_phone, 'message': res['message']}
        if settings.DEBUG:
            payload['dev_code'] = res.get('dev_code')
        return JsonResponse(payload)
    return JsonResponse({'status': 'error', 'message': res['message']}, status=429 if res.get('cooldown') else 400)


@require_POST
@csrf_protect
def verify_report_otp_api(request):
    """Verifies phone OTP for account-less reporting and stores verified phone in session."""
    raw_phone = (request.POST.get('phone_number') or '').strip()
    otp_code = (request.POST.get('otp_code') or '').strip()
    norm_phone = normalize_identifier(raw_phone)
    if not norm_phone or not otp_code:
        return JsonResponse({
            'status': 'error',
            'message': _('Mobile number and 6-digit OTP code are required.'),
        }, status=400)

    res = verify_otp_code(norm_phone, otp_code, purpose='quick_report')
    if res['success']:
        request.session['verified_reporter_phone'] = norm_phone
        return JsonResponse({'status': 'success', 'phone': norm_phone, 'message': res['message']})
    return JsonResponse({'status': 'error', 'message': res['message']}, status=400)


def _collect_uploaded_images(request):
    """
    Collects uploaded image files from both `photos` (multi-file input) and `photo` (legacy single-file input),
    preserving upload order without duplicates.
    """
    collected = []
    seen_ids = set()
    for field_name in ('photos', 'photo'):
        for f in request.FILES.getlist(field_name):
            if f and getattr(f, 'size', 0) > 0 and id(f) not in seen_ids:
                seen_ids.add(id(f))
                collected.append(f)
    return collected


def _validate_uploaded_images(files):
    """
    Verifies every uploaded file is a valid image and passes the civic AI/EXIF verification pipeline.
    Returns (verifications_list, error_dict_or_None).
    """
    verifications = []
    for f in files:
        try:
            if hasattr(f, 'seek'):
                f.seek(0)
            img = PilImage.open(f)
            img.verify()
            if hasattr(f, 'seek'):
                f.seek(0)
        except (UnidentifiedImageError, OSError, ValueError):
            return None, {
                'ai_flagged': False,
                'message': _('Invalid image file uploaded. Please select valid JPG, PNG, or WebP images.'),
            }

        verification = verify_civic_image(f)
        if hasattr(f, 'seek'):
            f.seek(0)

        if not verification['is_genuine']:
            error_msg = verification.get(
                'alert_message',
                _("⚠️ Image detected as AI-generated or digital art. Please upload a genuine on-site photograph.")
            )
            return None, {'ai_flagged': True, 'message': error_msg}
        verifications.append(verification)

    return verifications, None


@require_POST
@csrf_protect
def create_issue_view(request):
    """
    Processes 3-Step Mobile Issue Submission (up to 5 images per report):
    Allows either an authenticated user OR phone-number OTP verification (no full account needed).
    """
    verified_phone = request.session.get('verified_reporter_phone', '')
    if not request.user.is_authenticated and not verified_phone:
        posted_phone = normalize_identifier(request.POST.get('reporter_phone', ''))
        posted_otp = (request.POST.get('report_otp_code') or '').strip()
        if posted_phone and posted_otp:
            otp_res = verify_otp_code(posted_phone, posted_otp, purpose='quick_report')
            if otp_res['success']:
                verified_phone = posted_phone
                request.session['verified_reporter_phone'] = verified_phone
            else:
                if request.headers.get('x-requested-with') == 'XMLHttpRequest':
                    return JsonResponse({'status': 'error', 'otp_required': True, 'message': otp_res['message']}, status=400)
                messages.error(request, otp_res['message'])
                return redirect('index')
        else:
            msg = _('Please verify your mobile number with a 6-digit OTP (or sign in) to submit a report.')
            if request.headers.get('x-requested-with') == 'XMLHttpRequest':
                return JsonResponse({'status': 'error', 'otp_required': True, 'message': msg}, status=403)
            messages.error(request, msg)
            return redirect('index')

    uploaded_files = _collect_uploaded_images(request)
    if len(uploaded_files) > Issue.MAX_IMAGES:
        msg = _('You can upload a maximum of %(max)s images per report.') % {'max': Issue.MAX_IMAGES}
        if request.headers.get('x-requested-with') == 'XMLHttpRequest':
            return JsonResponse({
                'status': 'error',
                'max_images_exceeded': True,
                'max_images': Issue.MAX_IMAGES,
                'message': msg,
            }, status=400)
        messages.error(request, msg)
        return redirect('index')

    form = IssueForm(request.POST)

    if form.is_valid():
        verifications, err = _validate_uploaded_images(uploaded_files)
        if err:
            if request.headers.get('x-requested-with') == 'XMLHttpRequest':
                return JsonResponse({
                    'status': 'error',
                    'ai_flagged': err.get('ai_flagged', False),
                    'message': err['message'],
                }, status=400)
            messages.error(request, err['message'])
            return redirect('index')

        with transaction.atomic():
            issue = form.save(commit=False)

            # Link logged-in reporter or phone-OTP verified reporter
            if request.user.is_authenticated:
                issue.reporter = request.user
                if not issue.reporter_name or issue.reporter_name == 'Anonymous Citizen':
                    issue.reporter_name = request.user.get_full_name() or request.user.username
                if not issue.reporter_phone and request.user.phone_number:
                    issue.reporter_phone = request.user.phone_number
            elif verified_phone:
                issue.reporter_phone = verified_phone

            # Apply AI Verification & Hardware EXIF metadata from primary photo
            if verifications:
                primary_ver = verifications[0]
                issue.verification_status = primary_ver['verification_status']
                issue.ai_confidence_score = primary_ver['confidence_score']
                issue.camera_make = primary_ver['camera_make']
                issue.camera_model = primary_ver['camera_model']
                issue.exif_timestamp = primary_ver['exif_timestamp']

                gps_ver = next((v for v in verifications if v.get('lat') and v.get('lng')), None)
                if gps_ver and (not issue.latitude or issue.latitude in (23.8103, 23.6070)):
                    issue.latitude = gps_ver['lat']
                    issue.longitude = gps_ver['lng']

            # Faridpur Sadar center default fallback
            if not issue.latitude or not issue.longitude:
                issue.latitude = 23.6070
                issue.longitude = 89.8429

            # Auto-assign nearest ward if omitted in quick 3-step flow
            if not issue.ward_id:
                issue.ward = _find_nearest_ward(issue.latitude, issue.longitude)

            issue.save()

            created_images = []
            for idx, img_file in enumerate(uploaded_files):
                if hasattr(img_file, 'seek'):
                    img_file.seek(0)
                created_images.append(
                    IssueImage.objects.create(issue=issue, image=img_file, order=idx)
                )

            if created_images:
                issue.photo.name = created_images[0].image.name
                issue.save(update_fields=['photo'])

            if request.user.is_authenticated:
                request.user.credit_score = (request.user.credit_score or 100) + 35
                if not request.user.authority_prize_title:
                    ward_tag = issue.ward.ward_number if issue.ward else "Municipal"
                    request.user.authority_prize_title = f"Prized by {ward_tag} Authority • Active Civic Reporter"
                request.user.save(update_fields=['credit_score', 'authority_prize_title'])

            StatusHistory.objects.create(
                issue=issue,
                changed_by=request.user if request.user.is_authenticated else None,
                old_status='Created',
                new_status=issue.status,
                comment=f"Report logged by {issue.reporter_name} ({len(created_images)}/{Issue.MAX_IMAGES} photo(s)). Verification: {issue.verification_status}."
            )

        if request.headers.get('x-requested-with') == 'XMLHttpRequest':
            return JsonResponse({
                'status': 'success',
                'issue_id': issue.id,
                'image_count': len(uploaded_files),
                'redirect_url': f'/issues/{issue.id}/',
            })

        messages.success(request, _("Issue #%(id)s registered successfully!") % {'id': issue.id})
        return redirect('issue_detail', issue_id=issue.id)

    if request.headers.get('x-requested-with') == 'XMLHttpRequest':
        errors = form.errors.as_json()
        return JsonResponse({'status': 'error', 'errors': errors, 'message': _('Please enter a category and short note.')}, status=400)
    messages.error(request, _("Please check the form inputs."))
    return redirect('index')


@require_POST
@csrf_protect
def edit_issue_view(request, issue_id):
    """
    Allows the report owner (or administrator) to update report details and manage photos,
    strictly enforcing the maximum of 5 images per report (including existing kept images).
    """
    issue = get_object_or_404(Issue.objects.prefetch_related('images'), id=issue_id)
    is_ajax = request.headers.get('x-requested-with') == 'XMLHttpRequest'

    if not _can_user_edit_issue(request, issue):
        msg = _('You do not have permission to edit this report.')
        if is_ajax:
            return JsonResponse({'status': 'error', 'message': msg}, status=403)
        return HttpResponseForbidden(msg)

    raw_remove = request.POST.getlist('remove_image_ids')
    remove_ids = set()
    for val in raw_remove:
        for token in str(val or '').split(','):
            cleaned = token.strip()
            if cleaned:
                remove_ids.add(cleaned)

    existing_gallery = issue.gallery_images
    kept_existing = [item for item in existing_gallery if str(item['id']) not in remove_ids]
    new_files = _collect_uploaded_images(request)

    if len(kept_existing) + len(new_files) > Issue.MAX_IMAGES:
        msg = _('You can upload a maximum of %(max)s images per report (%(kept)s existing + %(new)s new selected).') % {
            'max': Issue.MAX_IMAGES,
            'kept': len(kept_existing),
            'new': len(new_files),
        }
        if is_ajax:
            return JsonResponse({
                'status': 'error',
                'max_images_exceeded': True,
                'max_images': Issue.MAX_IMAGES,
                'message': msg,
            }, status=400)
        messages.error(request, msg)
        return redirect('issue_detail', issue_id=issue.id)

    verifications, err = _validate_uploaded_images(new_files)
    if err:
        if is_ajax:
            return JsonResponse({
                'status': 'error',
                'ai_flagged': err.get('ai_flagged', False),
                'message': err['message'],
            }, status=400)
        messages.error(request, err['message'])
        return redirect('issue_detail', issue_id=issue.id)

    if 'description' in request.POST:
        new_desc = (request.POST.get('description') or '').strip()
        if not new_desc:
            msg = _('Description cannot be empty.')
            if is_ajax:
                return JsonResponse({'status': 'error', 'message': msg}, status=400)
            messages.error(request, msg)
            return redirect('issue_detail', issue_id=issue.id)
    else:
        new_desc = None

    with transaction.atomic():
        if new_desc is not None:
            issue.description = new_desc

        if 'title' in request.POST:
            new_title = (request.POST.get('title') or '').strip()
            if new_title:
                issue.title = new_title

        valid_categories = {c[0] for c in Issue.CATEGORY_CHOICES}
        if request.POST.get('category') in valid_categories:
            issue.category = request.POST['category']

        valid_severities = {s[0] for s in Issue.SEVERITY_CHOICES}
        if request.POST.get('severity') in valid_severities:
            issue.severity = request.POST['severity']

        if 'address' in request.POST:
            issue.address = (request.POST.get('address') or '').strip()

        raw_ward = (request.POST.get('ward') or '').strip()
        if raw_ward.isdigit():
            ward_obj = Ward.objects.filter(id=int(raw_ward)).first()
            if ward_obj:
                issue.ward = ward_obj

        has_db_images = issue.images.exists()
        if not has_db_images and issue.photo:
            if 'legacy-primary' in remove_ids:
                issue.photo = None
            elif new_files:
                migrated = IssueImage(issue=issue, order=0)
                migrated.image.name = issue.photo.name
                migrated.save()
                has_db_images = True

        numeric_remove_ids = [int(rid) for rid in remove_ids if rid.isdigit()]
        if numeric_remove_ids:
            IssueImage.objects.filter(issue=issue, id__in=numeric_remove_ids).delete()

        current_count = issue.images.count()
        for offset, img_file in enumerate(new_files):
            if hasattr(img_file, 'seek'):
                img_file.seek(0)
            IssueImage.objects.create(issue=issue, image=img_file, order=current_count + offset)

        if has_db_images or new_files or numeric_remove_ids:
            remaining = list(IssueImage.objects.filter(issue=issue).order_by('order', 'id'))
            for idx, img_obj in enumerate(remaining):
                if img_obj.order != idx:
                    img_obj.order = idx
                    img_obj.save(update_fields=['order'])
            if remaining:
                issue.photo.name = remaining[0].image.name
            else:
                issue.photo = None

        if verifications and not issue.camera_make:
            primary_ver = verifications[0]
            issue.verification_status = primary_ver['verification_status']
            issue.ai_confidence_score = primary_ver['confidence_score']
            issue.camera_make = primary_ver['camera_make']
            issue.camera_model = primary_ver['camera_model']
            issue.exif_timestamp = primary_ver['exif_timestamp']

        issue.save()

        # Clear prefetch cache so gallery_images reflects updated rows
        if hasattr(issue, '_prefetched_objects_cache'):
            issue._prefetched_objects_cache.pop('images', None)
        final_gallery = issue.gallery_images

        StatusHistory.objects.create(
            issue=issue,
            changed_by=request.user if request.user.is_authenticated else None,
            old_status=issue.status,
            new_status=issue.status,
            comment=f"Report details/images updated ({len(final_gallery)}/{Issue.MAX_IMAGES} photo(s)).",
        )

    if is_ajax:
        return JsonResponse({
            'status': 'success',
            'issue_id': issue.id,
            'image_count': len(final_gallery),
            'images': final_gallery,
            'redirect_url': reverse('issue_detail', args=[issue.id]),
            'message': _('Report updated successfully.'),
        })

    messages.success(request, _('Issue #%(id)s updated successfully.') % {'id': issue.id})
    return redirect('issue_detail', issue_id=issue.id)


def verify_image_api(request):
    """
    Live AJAX pre-flight check when citizen selects a photo in the report modal.
    Returns EXIF camera details, GPS coordinates, or AI digital art warning.
    """
    if request.method == 'POST' and request.FILES.get('photo'):
        photo = request.FILES['photo']
        res = verify_civic_image(photo)
        return JsonResponse({
            'success': res['is_genuine'],
            'verification_status': res['verification_status'],
            'confidence_score': res['confidence_score'],
            'camera_make': res['camera_make'],
            'camera_model': res['camera_model'],
            'lat': res['lat'],
            'lng': res['lng'],
            'alert_message': res.get('alert_message')
        })
    return JsonResponse({'success': False, 'message': 'No image received.'}, status=400)


def api_issues_json(request):
    """
    JSON API endpoint for Leaflet.js map markers with ward and category filters.
    """
    ward_id = request.GET.get('ward')
    category = request.GET.get('category')

    qs = Issue.objects.select_related('ward').prefetch_related('images').all()

    if ward_id and ward_id != 'all':
        qs = qs.filter(ward_id=ward_id)
    if category and category != 'all':
        qs = qs.filter(category=category)

    issues_list = list(qs)
    votes_map = _get_user_votes_map(request, [iss.id for iss in issues_list])

    data = []
    for issue in issues_list:
        gallery = issue.gallery_images
        data.append({
            'id': issue.id,
            'title': issue.title,
            'description': issue.description[:120],
            'category': issue.category,
            'severity': issue.severity,
            'lat': issue.latitude,
            'lng': issue.longitude,
            'address': issue.address,
            'ward': issue.ward.ward_number if issue.ward else "Ward Unassigned",
            'ward_name': issue.ward.name if issue.ward else "",
            'upvotes': issue.upvotes_count,
            'downvotes': issue.downvotes_count,
            'user_vote': votes_map.get(issue.id, ''),
            'status': issue.status,
            'verification_status': issue.verification_status,
            'photo_url': gallery[0]['url'] if gallery else (issue.photo.url if issue.photo else None),
            'images': [g['url'] for g in gallery],
            'created_at': issue.created_at.strftime('%Y-%m-%d %H:%M')
        })
    return JsonResponse({'issues': data})


def _award_upvote_credit_and_check_threshold(issue, voter_user):
    """
    Rewards reporter credit (capped per issue so repeat toggles never farm points)
    and triggers the 10+ upvote municipal escalation threshold once per issue.
    """
    if issue.reporter and (not voter_user or voter_user.id != issue.reporter_id):
        max_credit = getattr(settings, 'MAX_UPVOTE_CREDIT_PER_ISSUE', 50)
        already_awarded = issue.reporter_credit_awarded or 0
        credit_delta = min(5, max(0, max_credit - already_awarded))
        fields_to_update = []
        if credit_delta > 0:
            issue.reporter.credit_score = (issue.reporter.credit_score or 100) + credit_delta
            fields_to_update.append('credit_score')
            issue.reporter_credit_awarded = already_awarded + credit_delta
            issue.save(update_fields=['reporter_credit_awarded'])
        if issue.upvotes_count >= 10 and not issue.reporter.authority_prize_title:
            ward_tag = issue.ward.ward_number if issue.ward else "Municipal"
            issue.reporter.authority_prize_title = f"Prized by {ward_tag} Authority • Civic Hero Award"
            fields_to_update.append('authority_prize_title')
        if fields_to_update:
            issue.reporter.save(update_fields=fields_to_update)

    notified = False
    if issue.upvotes_count >= 10 and not issue.threshold_notified:
        issue.threshold_notified = True
        if issue.status == 'Pending Verification':
            issue.status = 'Under Review'
        issue.save(update_fields=['threshold_notified', 'status'])
        send_council_threshold_email(issue)
        notified = True
    return notified


@require_POST
@csrf_protect
def vote_issue_api(request, issue_id):
    """
    Unified Upvote / Downvote AJAX endpoint:
    - Allows each user/session at most one active vote per report.
    - Clicking the opposite vote removes the previous vote and applies the new vote.
    - Clicking the same active vote again undoes (removes) it.
    - Saves votes atomically in the database and prevents duplicate voting.
    """
    vote_type = (request.POST.get('vote_type') or '').strip().lower()
    if not vote_type and request.body:
        try:
            payload = json.loads(request.body.decode('utf-8'))
            if isinstance(payload, dict):
                vote_type = str(payload.get('vote_type') or '').strip().lower()
        except (ValueError, UnicodeDecodeError):
            vote_type = ''

    if vote_type not in ('up', 'down'):
        return JsonResponse({
            'status': 'error',
            'message': _('Invalid vote type. Expected "up" or "down".'),
        }, status=400)

    if not request.session.session_key:
        request.session.create()
    request.session.modified = True
    session_key = request.session.session_key
    user = request.user if request.user.is_authenticated else None
    client_ip = _get_client_ip(request)

    notified = False
    with transaction.atomic():
        issue = get_object_or_404(Issue.objects.select_for_update(), id=issue_id)

        if user:
            existing_rows = list(
                Upvote.objects.select_for_update()
                .filter(Q(issue=issue, user=user) | Q(issue=issue, session_key=session_key))
                .order_by('id')
            )
        else:
            existing_rows = list(
                Upvote.objects.select_for_update()
                .filter(issue=issue, session_key=session_key)
                .order_by('id')
            )

        # Deduplicate if an anonymous session vote + logged-in user vote both matched
        if len(existing_rows) > 1:
            primary = next((r for r in existing_rows if user and r.user_id == user.id), existing_rows[0])
            for extra in existing_rows:
                if extra.id == primary.id:
                    continue
                if extra.vote_type == 'down':
                    issue.downvotes_count = max(0, issue.downvotes_count - 1)
                else:
                    issue.upvotes_count = max(0, issue.upvotes_count - 1)
                extra.delete()
            existing = primary
        else:
            existing = existing_rows[0] if existing_rows else None

        if existing is None:
            # Per-IP sliding-window rate limit for brand-new votes
            rate_limit = getattr(settings, 'UPVOTE_IP_RATE_LIMIT', 10)
            window_secs = getattr(settings, 'UPVOTE_IP_RATE_WINDOW_SECONDS', 60)
            cutoff = timezone.now() - timedelta(seconds=window_secs)
            if Upvote.objects.filter(ip_address=client_ip, created_at__gte=cutoff).count() >= rate_limit:
                return JsonResponse({
                    'status': 'rate_limited',
                    'message': _('Too many votes from this IP address. Please wait before voting again.'),
                    'upvotes': issue.upvotes_count,
                    'downvotes': issue.downvotes_count,
                    'user_vote': None,
                }, status=429)

            Upvote.objects.create(
                issue=issue,
                user=user,
                vote_type=vote_type,
                session_key=session_key,
                ip_address=client_ip,
            )
            if vote_type == 'up':
                issue.upvotes_count = issue.upvotes_count + 1
            else:
                issue.downvotes_count = issue.downvotes_count + 1
            action = 'added'
            active_vote = vote_type

        elif (existing.vote_type or 'up') == vote_type:
            # Clicking the same vote again undoes it
            if vote_type == 'up':
                issue.upvotes_count = max(0, issue.upvotes_count - 1)
            else:
                issue.downvotes_count = max(0, issue.downvotes_count - 1)
            existing.delete()
            action = 'removed'
            active_vote = None

        else:
            # Switching votes removes the previous vote and records the new vote
            if existing.vote_type == 'down' and vote_type == 'up':
                issue.downvotes_count = max(0, issue.downvotes_count - 1)
                issue.upvotes_count = issue.upvotes_count + 1
            else:
                issue.upvotes_count = max(0, issue.upvotes_count - 1)
                issue.downvotes_count = issue.downvotes_count + 1

            existing.vote_type = vote_type
            if user and existing.user_id is None:
                existing.user = user
            existing.ip_address = client_ip
            existing.save(update_fields=['vote_type', 'user', 'ip_address'])
            action = 'switched'
            active_vote = vote_type

        issue.save(update_fields=['upvotes_count', 'downvotes_count'])

        if active_vote == 'up' and action in ('added', 'switched'):
            notified = _award_upvote_credit_and_check_threshold(issue, user)

    return JsonResponse({
        'status': 'success',
        'action': action,
        'user_vote': active_vote,
        'upvotes': issue.upvotes_count,
        'downvotes': issue.downvotes_count,
        'is_escalated': issue.is_escalated,
        'threshold_notified': notified,
    })


@require_POST
@csrf_protect
def upvote_issue_api(request, issue_id):
    """
    AJAX Upvote endpoint with user/session de-duplication, IP rate-limiting,
    per-issue reporter credit cap, and Priority Threshold alert.
    """
    issue = get_object_or_404(Issue.objects.select_related('reporter', 'ward'), id=issue_id)

    # Ensure session exists
    if not request.session.session_key:
        request.session.create()
    request.session.modified = True
    session_key = request.session.session_key

    user = request.user if request.user.is_authenticated else None

    # Check existing upvote by user (logged-in) or session key
    if user:
        already_voted = Upvote.objects.filter(
            Q(issue=issue, user=user) | Q(issue=issue, session_key=session_key)
        ).exists()
    else:
        already_voted = Upvote.objects.filter(issue=issue, session_key=session_key).exists()

    if already_voted:
        return JsonResponse({
            'status': 'already_voted',
            'message': _('You have already upvoted this civic issue.'),
            'upvotes': issue.upvotes_count
        })

    # Per-IP sliding-window rate limit
    client_ip = _get_client_ip(request)
    rate_limit = getattr(settings, 'UPVOTE_IP_RATE_LIMIT', 10)
    window_secs = getattr(settings, 'UPVOTE_IP_RATE_WINDOW_SECONDS', 60)
    cutoff = timezone.now() - timedelta(seconds=window_secs)
    if Upvote.objects.filter(ip_address=client_ip, created_at__gte=cutoff).count() >= rate_limit:
        return JsonResponse({
            'status': 'rate_limited',
            'message': _('Too many upvotes from this IP address. Please wait before voting again.'),
            'upvotes': issue.upvotes_count,
        }, status=429)

    try:
        with transaction.atomic():
            Upvote.objects.create(
                issue=issue,
                user=user,
                session_key=session_key,
                ip_address=client_ip,
            )
    except IntegrityError:
        return JsonResponse({
            'status': 'already_voted',
            'message': _('You have already upvoted this civic issue.'),
            'upvotes': issue.upvotes_count
        })

    issue.upvotes_count = F('upvotes_count') + 1
    issue.save(update_fields=['upvotes_count'])
    issue.refresh_from_db(fields=['upvotes_count', 'reporter_credit_awarded', 'threshold_notified', 'status'])

    notified = _award_upvote_credit_and_check_threshold(issue, user)

    return JsonResponse({
        'status': 'success',
        'upvotes': issue.upvotes_count,
        'is_escalated': issue.is_escalated,
        'threshold_notified': notified,
        'message': 'Upvote recorded!'
    })


def download_petition_pdf_view(request, issue_id):
    """
    Generates and downloads the formal municipal complaint letter / memorandum in PDF format.
    """
    issue = get_object_or_404(Issue.objects.select_related('ward', 'department'), id=issue_id)
    pdf_content = generate_petition_pdf(issue)
    
    filename = f"FixMyCity_Petition_Ward_{issue.ward.ward_number if issue.ward else 'General'}_Issue_{issue.id}.pdf"
    response = HttpResponse(pdf_content, content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    return response


def social_campaign_api(request, issue_id):
    """
    Returns 1-click social campaign text and links for Facebook & WhatsApp sharing.
    """
    issue = get_object_or_404(Issue.objects.select_related('ward'), id=issue_id)
    data = generate_social_campaign_data(issue, request)
    return JsonResponse({'status': 'success', 'campaign': data})


def accountability_board_view(request):
    """
    Public Ward Accountability Board
    Displays resolution rates, average turnaround days, and performance metrics per ward.
    """
    wards = list(
        Ward.objects.annotate(
            issues_total=Count('issues'),
            issues_resolved=Count('issues', filter=Q(issues__status='Resolved')),
            issues_in_progress=Count('issues', filter=Q(issues__status='In Progress')),
            issues_pending=Count('issues', filter=Q(issues__status__in=['Pending Verification', 'Under Review'])),
        )
    )

    durations_by_ward = defaultdict(list)
    for ward_id, created_at, resolved_at in Issue.objects.filter(
        status='Resolved', resolved_at__isnull=False, ward_id__isnull=False
    ).values_list('ward_id', 'created_at', 'resolved_at'):
        durations_by_ward[ward_id].append((resolved_at - created_at).total_seconds() / 86400)

    ward_metrics = []
    total_city_issues = 0
    total_city_resolved = 0

    for w in wards:
        total = w.issues_total
        resolved = w.issues_resolved
        total_city_issues += total
        total_city_resolved += resolved

        rate = round((resolved / total * 100), 1) if total > 0 else 0.0
        durs = durations_by_ward.get(w.id)
        avg_days = round(sum(durs) / len(durs), 1) if durs else 0.0
        w._avg_resolution_days = avg_days

        ward_metrics.append({
            'ward': w,
            'total': total,
            'resolved': resolved,
            'in_progress': w.issues_in_progress,
            'pending': w.issues_pending,
            'rate': rate,
            'avg_days': avg_days,
        })

    ward_metrics.sort(key=lambda x: x['rate'], reverse=True)
    citywide_rate = round((total_city_resolved / total_city_issues * 100), 1) if total_city_issues > 0 else 0.0

    context = {
        'ward_metrics': ward_metrics,
        'citywide_total': total_city_issues,
        'citywide_resolved': total_city_resolved,
        'citywide_rate': citywide_rate,
    }
    return render(request, 'issues/accountability_board.html', context)


_HONORIFIC_PREFIXES = {
    'md', 'md.', 'mst', 'mst.', 'mohammad', 'muhammad',
    'engr', 'engr.', 'dr', 'dr.', 'alhaj', 'haji', 'honorable',
}


def _compute_initials(full_name: str) -> str:
    """Builds a clean 2-letter monogram (e.g. 'Md. Nurul Islam' -> 'NI', 'Md. Selimuzzaman' -> 'MS')."""
    raw_tokens = [t for t in re.split(r'[\s_]+', (full_name or '').strip()) if t]
    if not raw_tokens:
        return 'FC'
    filtered = [t for t in raw_tokens if t.lower().rstrip('.') not in _HONORIFIC_PREFIXES and t.lower() not in _HONORIFIC_PREFIXES]
    tokens = filtered if len(filtered) >= 2 else raw_tokens
    if len(tokens) >= 2:
        first_ch = next((c for c in tokens[0] if c.isalnum()), tokens[0][0])
        last_ch = next((c for c in tokens[-1] if c.isalnum()), tokens[-1][0])
        return f"{first_ch}{last_ch}".upper()
    alnum = ''.join(c for c in tokens[0] if c.isalnum())
    return (alnum[:2] or tokens[0][:2]).upper()


def _clean_role_title(designation: str, fallback: str) -> str:
    """Strips redundant trailing ward parentheses like 'Municipal Engineer (Ward 03)' -> 'Municipal Engineer'."""
    cleaned = re.sub(r'\s*\([^)]*\)\s*$', '', (designation or '').strip()).strip()
    return _(cleaned) if cleaned else fallback


def _format_ward_jurisdiction(ward, fallback: str) -> str:
    """Formats ward jurisdiction cleanly with a middle dot, e.g. 'Ward 03 · Tepakhola & Station Road'."""
    if not ward:
        return fallback
    area = (ward.name or '').strip()
    area = re.sub(r',\s*Faridpur(\s+Sadar)?\s*$', '', area, flags=re.IGNORECASE).strip()
    wn = (ward.ward_number or '').strip()
    for prefix in (f"{wn} Pourashava & ", f"{wn} Sadar & ", f"{wn} & "):
        if area.lower().startswith(prefix.lower()):
            area = area[len(prefix):].strip()
            break
    if area and area.lower() != wn.lower():
        return f"{wn} · {area}"
    return wn or fallback


def _mask_email(email_str: str) -> str:
    """Masks an email address for public read-only profiles (e.g. 'citizen1@faridpur.bd' -> 'ci***1@faridpur.bd')."""
    raw = (email_str or '').strip()
    if not raw or '@' not in raw:
        return '—'
    local, domain = raw.split('@', 1)
    if len(local) <= 2:
        masked_local = f"{local[0]}***" if local else "***"
    elif len(local) <= 4:
        masked_local = f"{local[0]}***{local[-1]}"
    else:
        masked_local = f"{local[:2]}***{local[-1]}"
    return f"{masked_local}@{domain}"


def _mask_phone_str(phone_str: str) -> str:
    raw = (phone_str or '').strip()
    if len(raw) >= 7:
        return f"{raw[:4]}****{raw[-3:]}"
    return raw or str(_("Not Provided"))


def _build_authority_leaders():
    """
    Single source of truth for Municipal Authority Leaderboard standings.
    Assigns deterministic unique `member_id`, rank, solved cases, upvotes honored,
    credit score, awards/recognition, and profile URL for every authority member.
    """
    officials = list(
        CustomUser.objects.filter(role='OFFICIAL')
        .select_related('assigned_ward', 'assigned_department')
        .order_by('-credit_score', 'id')
    )
    by_resolver = defaultdict(dict)
    resolved_by_ward = defaultdict(dict)
    for iid, ward_id, resolver_id, st, upv in Issue.objects.filter(
        Q(status='Resolved') | Q(resolved_by__isnull=False)
    ).values_list('id', 'ward_id', 'resolved_by_id', 'status', 'upvotes_count'):
        if resolver_id:
            by_resolver[resolver_id][iid] = upv
        if st == 'Resolved' and ward_id:
            resolved_by_ward[ward_id][iid] = upv

    authority_leaders = []

    for off in officials:
        matched = dict(by_resolver.get(off.id, {}))
        if off.assigned_ward_id:
            matched.update(resolved_by_ward.get(off.assigned_ward_id, {}))
        solved_count = len(matched)
        upvotes_honored = sum(matched.values())
        computed_credit = max(off.credit_score, 400 + solved_count * 65 + upvotes_honored * 5)
        display_name = off.get_full_name() or off.username
        raw_prize = (off.authority_prize_title or '').strip()

        if raw_prize or solved_count >= 8:
            rec_tier = 'gold'
            if raw_prize and len(raw_prize) <= 22 and 'Rapid Response' not in raw_prize and '•' not in raw_prize:
                rec_label = raw_prize
            else:
                rec_label = _('Response award')
        elif solved_count > 0 or off.is_official_approved:
            rec_tier = 'verified'
            rec_label = _('Verified')
        else:
            rec_tier = 'neutral'
            rec_label = _('Active ward')

        member_id = str(off.id)
        authority_leaders.append({
            'member_id': member_id,
            'user_id': off.id,
            'ward_id': off.assigned_ward_id,
            'name': display_name,
            'username': off.username,
            'initials': _compute_initials(display_name),
            'has_custom_avatar': bool(off.profile_picture),
            'designation': _clean_role_title(off.designation, _('Municipal Engineer')),
            'ward_label': _format_ward_jurisdiction(off.assigned_ward, _('Faridpur Pourashava')),
            'city_corp': off.assigned_ward.city_corporation if off.assigned_ward else 'Faridpur Pourashava',
            'department': _(off.assigned_department.name) if off.assigned_department else _('Civil Infrastructure & Road Engineering'),
            'solved_count': solved_count,
            'upvotes_honored': upvotes_honored,
            'credit_score': computed_credit,
            'credit_score_display': f"{computed_credit:,}",
            'badge': raw_prize or _('Public Support Star • Active Authority'),
            'recognition_tier': rec_tier,
            'recognition_label': rec_label,
            'avatar_url': off.avatar_url,
            'is_promo_featured': True,
            'profile_url': f"{reverse('member_profile', args=[member_id])}?from=authority",
        })

    # Also include Ward Councillors from Wards not yet represented by an official user account
    existing_wards = {off.assigned_ward_id for off in officials if off.assigned_ward_id}
    for w in Ward.objects.exclude(id__in=existing_wards).order_by('ward_number', 'id'):
        ward_matched = resolved_by_ward.get(w.id, {})
        solved_count = len(ward_matched)
        upvotes_honored = sum(ward_matched.values())
        computed_credit = 380 + solved_count * 60 + upvotes_honored * 5

        if solved_count >= 8:
            rec_tier = 'gold'
            rec_label = _('Response award')
        elif solved_count > 0:
            rec_tier = 'verified'
            rec_label = _('Verified')
        else:
            rec_tier = 'neutral'
            rec_label = _('Active ward')

        member_id = f"ward-{w.id}"
        authority_leaders.append({
            'member_id': member_id,
            'user_id': None,
            'ward_id': w.id,
            'name': w.councillor_name,
            'username': None,
            'initials': _compute_initials(w.councillor_name),
            'has_custom_avatar': False,
            'designation': _('Ward Councillor'),
            'ward_label': _format_ward_jurisdiction(w, _('Faridpur Pourashava')),
            'city_corp': w.city_corporation,
            'department': _('Municipal Ward Council Office'),
            'solved_count': solved_count,
            'upvotes_honored': upvotes_honored,
            'credit_score': computed_credit,
            'credit_score_display': f"{computed_credit:,}",
            'badge': _('Public Support Verified • Ward Authority') if solved_count > 0 else _('Active Ward Jurisdiction'),
            'recognition_tier': rec_tier,
            'recognition_label': rec_label,
            'avatar_url': "/static/img/avatar_official.svg",
            'is_promo_featured': solved_count > 0,
            'profile_url': f"{reverse('member_profile', args=[member_id])}?from=authority",
        })

    authority_leaders.sort(key=lambda x: x['credit_score'], reverse=True)
    total = len(authority_leaders)
    for idx, entry in enumerate(authority_leaders, start=1):
        entry['rank'] = idx
        entry['rank_display'] = f"{idx:02d}"
        entry['total_members'] = total

    return authority_leaders


def _build_citizen_leaders():
    """
    Single source of truth for Local Citizen Leaderboard standings.
    Assigns deterministic unique `member_id`, rank, reports, solved reports, upvotes mobilized,
    credit score, awards/recognition, and profile URL for every citizen member.
    """
    citizen_users = (
        CustomUser.objects.filter(role='CITIZEN')
        .select_related('assigned_ward')
        .prefetch_related('reported_issues__ward')
        .order_by('-credit_score', 'id')
    )
    citizen_leaders = []
    seen_names = set()

    for cit in citizen_users:
        full_name = cit.get_full_name() or cit.username
        seen_names.add(full_name.lower())
        user_reports = list(cit.reported_issues.all())
        reports_count = len(user_reports)
        upvotes_mobilized = sum(i.upvotes_count for i in user_reports)
        resolved_reports = sum(1 for i in user_reports if i.status == 'Resolved')
        first_ward = user_reports[0].ward if user_reports else cit.assigned_ward
        computed_credit = max(cit.credit_score, 150 + reports_count * 40 + upvotes_mobilized * 6)

        raw_prize = (cit.authority_prize_title or '').strip()
        if not raw_prize:
            ward_num = first_ward.ward_number if first_ward else "Ward 01"
            prize = f"Prized by {ward_num} Authority • Civic Hero Medallion" if upvotes_mobilized >= 10 else f"{ward_num} Civic Watch Recognition"
        else:
            prize = raw_prize

        if upvotes_mobilized >= 25 or 'Hero' in raw_prize:
            rec_tier = 'gold'
            rec_label = _('Civic hero')
        elif raw_prize or upvotes_mobilized >= 12:
            rec_tier = 'gold'
            rec_label = _('Vigilance award')
        elif cit.is_verified or reports_count > 0:
            rec_tier = 'verified'
            rec_label = _('Verified reporter')
        else:
            rec_tier = 'neutral'
            rec_label = _('Community member')

        if resolved_reports > 0:
            community_sub = _('%(count)s resolved by ward authority') % {'count': resolved_reports}
        elif reports_count > 0:
            community_sub = _('Active ward contributor')
        else:
            community_sub = _('Registered civic member')

        member_id = str(cit.id)
        citizen_leaders.append({
            'member_id': member_id,
            'user_id': cit.id,
            'name': full_name,
            'username': cit.username,
            'initials': _compute_initials(full_name),
            'has_custom_avatar': bool(cit.profile_picture),
            'role_label': _('Verified Community Reporter') if (cit.is_verified or reports_count > 0) else _('Community Citizen'),
            'ward_label': _format_ward_jurisdiction(first_ward, _('Faridpur Pourashava')),
            'ward_obj': first_ward,
            'community_sub': community_sub,
            'reports_count': reports_count,
            'upvotes_mobilized': upvotes_mobilized,
            'resolved_reports': resolved_reports,
            'credit_score': computed_credit,
            'credit_score_display': f"{computed_credit:,}",
            'prize_badge': prize,
            'recognition_tier': rec_tier,
            'recognition_label': rec_label,
            'avatar_url': cit.avatar_url,
            'is_promo_featured': upvotes_mobilized >= 10,
            'profile_url': f"{reverse('member_profile', args=[member_id])}?from=citizens",
        })

    # Include guest citizen reporters from Issue records without a linked account
    guest_issues = Issue.objects.filter(reporter__isnull=True).select_related('ward').order_by('id')
    guest_buckets = {}
    for issue in guest_issues:
        r_name = (issue.reporter_name or '').strip()
        if not r_name or r_name.lower() in seen_names or r_name == 'Anonymous Citizen':
            continue
        key = r_name.lower()
        bucket = guest_buckets.setdefault(key, {
            'anchor_issue_id': issue.id,
            'name': r_name,
            'ward': issue.ward,
            'phone': issue.reporter_phone,
            'first_created_at': issue.created_at,
            'count': 0,
            'upvotes': 0,
            'resolved': 0,
        })
        bucket['count'] += 1
        bucket['upvotes'] += issue.upvotes_count
        if issue.status == 'Resolved':
            bucket['resolved'] += 1
        if issue.ward:
            bucket['ward'] = issue.ward
        if not bucket['phone'] and issue.reporter_phone:
            bucket['phone'] = issue.reporter_phone

    for bucket in guest_buckets.values():
        r_name = bucket['name']
        seen_names.add(r_name.lower())
        r_count = bucket['count']
        r_upvotes = bucket['upvotes']
        r_resolved = bucket['resolved']
        ward_obj = bucket['ward']
        computed_credit = 140 + r_count * 40 + r_upvotes * 6
        ward_num = ward_obj.ward_number if ward_obj else "Local Ward"
        prize = f"Prized by {ward_num} Authority • Civic Sentinel Prize" if r_upvotes >= 15 else f"{ward_num} Authority Commendation"

        if r_upvotes >= 15:
            rec_tier = 'gold'
            rec_label = _('Vigilance award')
        else:
            rec_tier = 'verified'
            rec_label = _('Verified reporter')

        member_id = f"guest-{bucket['anchor_issue_id']}"
        citizen_leaders.append({
            'member_id': member_id,
            'user_id': None,
            'anchor_issue_id': bucket['anchor_issue_id'],
            'name': r_name,
            'username': None,
            'initials': _compute_initials(r_name),
            'has_custom_avatar': False,
            'role_label': _('Phone-Verified Reporter'),
            'ward_label': _format_ward_jurisdiction(ward_obj, _('Faridpur Pourashava')),
            'ward_obj': ward_obj,
            'community_sub': _('%(count)s resolved by ward authority') % {'count': r_resolved} if r_resolved > 0 else _('Active ward contributor'),
            'reports_count': r_count,
            'upvotes_mobilized': r_upvotes,
            'resolved_reports': r_resolved,
            'credit_score': computed_credit,
            'credit_score_display': f"{computed_credit:,}",
            'prize_badge': prize,
            'recognition_tier': rec_tier,
            'recognition_label': rec_label,
            'avatar_url': "/static/img/avatar_citizen.svg",
            'is_promo_featured': r_upvotes >= 10,
            'profile_url': f"{reverse('member_profile', args=[member_id])}?from=citizens",
        })

    citizen_leaders.sort(key=lambda x: x['credit_score'], reverse=True)
    total = len(citizen_leaders)
    for idx, entry in enumerate(citizen_leaders, start=1):
        entry['rank'] = idx
        entry['rank_display'] = f"{idx:02d}"
        entry['total_members'] = total

    return citizen_leaders


def authority_leaderboard_view(request):
    """
    Dedicated Leaderboard for Municipal Authority Members.
    Ranks authority officials and ward councillors by Credit Score, upvoted issues solved,
    and public support so officials are motivated to resolve citizen problems quickly.
    """
    authority_leaders = _build_authority_leaders()
    return render(request, 'issues/leaderboard_authority.html', {
        'authority_leaders': authority_leaders,
        'total_officials': len(authority_leaders),
    })


def citizen_leaderboard_view(request):
    """
    Dedicated Leaderboard for Local Citizens.
    Ranks general citizens by Credit Score, verified problems posted, community upvotes mobilized,
    and Prizes awarded by the Local Authority.
    """
    citizen_leaders = _build_citizen_leaders()
    return render(request, 'issues/leaderboard_citizens.html', {
        'citizen_leaders': citizen_leaders,
        'total_citizens': len(citizen_leaders),
    })


def authority_dashboard_view(request):
    """
    Municipal Authority & Ward Official Dashboard
    Allows officials to triage issues, update lifecycle statuses, and upload resolution proof photos.
    """
    if not request.user.is_authenticated:
        messages.warning(request, "Please sign in with your Municipal Official credentials to access the Official Console.")
        return redirect('/login/?role=official')

    if not request.user.is_official():
        messages.warning(request, "Access restricted. You are logged in as a Citizen. Please sign in as a Municipal Authority.")
        return redirect('index')

    off = request.user
    raw_ward = request.GET.get('ward')
    status_filter = request.GET.get('status', 'all')

    if raw_ward is None:
        selected_ward_id = str(off.assigned_ward_id) if off.assigned_ward_id else 'all'
    else:
        selected_ward_id = raw_ward

    ward_scoped_qs = Issue.objects.select_related('ward', 'department').all()
    active_ward = None
    if selected_ward_id != 'all' and str(selected_ward_id).isdigit():
        active_ward = Ward.objects.filter(id=int(selected_ward_id)).first()
        if active_ward:
            ward_scoped_qs = ward_scoped_qs.filter(ward=active_ward)
        else:
            selected_ward_id = 'all'
    else:
        selected_ward_id = 'all'

    # Ward-scoped operational summary metrics (stable across status tabs)
    scoped_issues = list(ward_scoped_qs)
    total_scoped = len(scoped_issues)
    pending_count = sum(1 for i in scoped_issues if i.status == 'Pending Verification')
    under_review_count = sum(1 for i in scoped_issues if i.status == 'Under Review')
    in_progress_count = sum(1 for i in scoped_issues if i.status == 'In Progress')
    resolved_count = sum(1 for i in scoped_issues if i.status == 'Resolved')
    escalated_count = sum(
        1 for i in scoped_issues
        if i.status not in ('Resolved', 'Rejected') and (i.upvotes_count >= 10 or i.severity == 'Critical')
    )
    resolution_rate = round((resolved_count / total_scoped) * 100) if total_scoped > 0 else 0

    queue_stats = {
        'total_count': total_scoped,
        'pending_count': pending_count,
        'under_review_count': under_review_count,
        'open_count': pending_count + under_review_count,
        'in_progress_count': in_progress_count,
        'resolved_count': resolved_count,
        'escalated_count': escalated_count,
        'resolution_rate': resolution_rate,
    }

    # Logged-in official card (aligned with Authority Leaderboard card anatomy)
    display_name = off.get_full_name() or off.username
    if off.assigned_ward_id:
        solved_qs = Issue.objects.filter(
            Q(resolved_by=off) | Q(ward_id=off.assigned_ward_id, status='Resolved')
        ).distinct()
    else:
        solved_qs = Issue.objects.filter(resolved_by=off).distinct()
    solved_count = solved_qs.count()
    upvotes_honored = sum(i.upvotes_count for i in solved_qs)
    computed_credit = max(off.credit_score or 100, 400 + solved_count * 65 + upvotes_honored * 5)
    fallback_role = _('City Administrator') if (off.is_superuser or off.role == 'ADMIN') else _('Municipal Engineer')

    official_card = {
        'name': display_name,
        'initials': _compute_initials(display_name),
        'has_custom_avatar': bool(off.profile_picture),
        'avatar_url': off.avatar_url,
        'designation': _clean_role_title(off.designation, fallback_role),
        'ward_label': _format_ward_jurisdiction(off.assigned_ward, _('Faridpur Pourashava · Citywide Jurisdiction')),
        'department': _(off.assigned_department.name) if off.assigned_department else _('Civil Infrastructure & Road Engineering'),
        'solved_count': solved_count,
        'upvotes_honored': upvotes_honored,
        'credit_score_display': f"{computed_credit:,}",
    }

    active_scope_label = (
        _format_ward_jurisdiction(active_ward, _('Faridpur Pourashava'))
        if active_ward else _('All Faridpur Pourashava Wards')
    )

    issues = ward_scoped_qs
    if status_filter != 'all':
        issues = issues.filter(status=status_filter)

    issue_rows = []
    for issue in issues:
        in_ward = bool(off.assigned_ward_id and issue.ward_id == off.assigned_ward_id)
        in_dept = bool(off.assigned_department_id and issue.department_id == off.assigned_department_id)
        can_triage = bool(
            off.is_superuser or (off.role == 'OFFICIAL' and off.is_official_approved and (in_ward or in_dept))
        )
        ver_str = issue.verification_status or ''
        if 'Auto-Verified' in ver_str:
            ver_tier = 'verified'
        elif 'AI-Verified' in ver_str:
            ver_tier = 'info'
        elif 'Flagged' in ver_str:
            ver_tier = 'danger'
        else:
            ver_tier = 'gold'

        if issue.status == 'Resolved':
            st_tier = 'verified'
        elif issue.status == 'In Progress':
            st_tier = 'gold'
        elif issue.status == 'Under Review':
            st_tier = 'info'
        elif issue.status == 'Rejected':
            st_tier = 'danger'
        else:
            st_tier = 'neutral'

        issue_rows.append({
            'id': issue.id,
            'id_display': f"{issue.id:02d}",
            'title': issue.title,
            'subtitle': issue.address or issue.description,
            'ward_number': issue.ward.ward_number if issue.ward else _('Unassigned'),
            'ward_label': _format_ward_jurisdiction(issue.ward, _('Unassigned ward')),
            'department_label': _(issue.department.name) if issue.department else _('Municipal Triage Desk'),
            'department_id': issue.department_id or '',
            'category_label': _(issue.category),
            'severity_key': (issue.severity or 'medium').lower(),
            'severity_label': _(issue.severity),
            'verification_status': ver_str,
            'verification_tier': ver_tier,
            'upvotes_count': issue.upvotes_count,
            'status': issue.status,
            'status_label': _(issue.status),
            'status_tier': st_tier,
            'can_triage': can_triage,
            'has_proof': bool(issue.resolution_proof_photo),
        })

    wards = Ward.objects.all().order_by('ward_number')
    departments = Department.objects.all()

    context = {
        'issues': issues,
        'issue_rows': issue_rows,
        'total_filtered_issues': len(issue_rows),
        'official_card': official_card,
        'queue_stats': queue_stats,
        'active_scope_label': active_scope_label,
        'wards': wards,
        'departments': departments,
        'selected_ward': selected_ward_id,
        'selected_status': status_filter,
    }
    return render(request, 'issues/authority_dashboard.html', context)



@require_POST
@csrf_protect
def update_issue_status_view(request, issue_id):
    """
    Processes official triage actions: changing status, resolution proof photo, remarks.
    Requires an authenticated, approved official assigned to the issue's ward or department.
    """
    user = request.user
    if not user.is_authenticated:
        return HttpResponseForbidden("Authentication required.")

    if not user.is_superuser:
        if not (user.role == 'OFFICIAL' and user.is_official_approved):
            return HttpResponseForbidden("Approved municipal official credentials required.")

    issue = get_object_or_404(Issue.objects.select_related('reporter', 'ward'), id=issue_id)

    if not user.is_superuser:
        in_ward = bool(user.assigned_ward_id and issue.ward_id == user.assigned_ward_id)
        in_dept = bool(user.assigned_department_id and issue.department_id == user.assigned_department_id)
        if not (in_ward or in_dept):
            return HttpResponseForbidden("You do not have jurisdiction over this issue's ward or department.")

    next_url = request.POST.get('next') or request.META.get('HTTP_REFERER')
    safe_next_url = (
        next_url
        if next_url and url_has_allowed_host_and_scheme(
            url=next_url,
            allowed_hosts={request.get_host()},
            require_https=request.is_secure(),
        )
        else None
    )

    form = MunicipalTriageForm(
        request.POST,
        request.FILES,
        has_existing_proof=bool(issue.resolution_proof_photo),
    )
    if form.is_valid():
        old_status = issue.status
        new_status = form.cleaned_data['status']
        department = form.cleaned_data.get('department')
        notes = form.cleaned_data.get('resolution_notes')
        proof_photo = form.cleaned_data.get('resolution_proof_photo')

        issue.status = new_status
        if department:
            issue.department = department
        if notes:
            issue.resolution_notes = notes
        if proof_photo:
            issue.resolution_proof_photo = proof_photo

        if new_status == 'Resolved' and not issue.resolved_at:
            issue.resolved_at = timezone.now()
        if new_status == 'Resolved':
            issue.resolved_by = user
            bonus_points = 60 + (issue.upvotes_count * 4)
            user.credit_score = (user.credit_score or 100) + bonus_points
            if not user.authority_prize_title:
                user.authority_prize_title = "Public Support Star • Rapid Problem Solver"
            user.save(update_fields=['credit_score', 'authority_prize_title'])

        issue.save()

        # Record audit history
        StatusHistory.objects.create(
            issue=issue,
            changed_by=user,
            old_status=old_status,
            new_status=new_status,
            comment=notes or f"Status updated to {new_status} by municipal official.",
            proof_photo=proof_photo
        )

        notified_count = 0
        if new_status == 'Resolved' and old_status != 'Resolved':
            notified_count = notify_issue_resolved(
                issue,
                resolved_by=user,
                old_status=old_status,
                request=request,
            )

        if new_status == 'Resolved' and notified_count > 0:
            messages.success(
                request,
                _("Issue #%(id)s marked as Resolved with proof! Alert notification sent to %(count)s connected person(s).")
                % {'id': issue.id, 'count': notified_count},
            )
        else:
            messages.success(
                request,
                _("Issue #%(id)s updated to '%(status)s' successfully.") % {'id': issue.id, 'status': new_status},
            )

        if safe_next_url:
            return redirect(safe_next_url)
        return redirect('issue_detail', issue_id=issue.id)

    for field_errors in form.errors.values():
        for err in field_errors:
            messages.error(request, err)
    if safe_next_url:
        return redirect(safe_next_url)
    return redirect('issue_detail', issue_id=issue.id)


def quick_demo_role_switch(request, role):
    """
    Convenience view for local academic demo & grading.
    Active ONLY when both settings.DEBUG and settings.ENABLE_DEMO_LOGIN are True.
    """
    if not (settings.DEBUG and getattr(settings, 'ENABLE_DEMO_LOGIN', False)):
        raise Http404("Page not found.")

    if role == 'official':
        official_user = CustomUser.objects.filter(role='OFFICIAL', is_official_approved=True).first()
        if not official_user:
            ward = Ward.objects.first()
            dept = Department.objects.first()
            official_user = CustomUser(
                username='ward19_official',
                email='official19@dncc.gov.bd',
                role='OFFICIAL',
                assigned_ward=ward,
                assigned_department=dept,
                designation='Assistant Executive Engineer',
                is_official_approved=True,
            )
            official_user.set_unusable_password()
            official_user.save()
        login(request, official_user)
        messages.info(request, f"Logged in as Municipal Authority: {official_user.username}")
        return redirect('authority_dashboard')
    elif role == 'citizen':
        citizen_user = CustomUser.objects.filter(role='CITIZEN').first()
        if not citizen_user:
            citizen_user = CustomUser(
                username='citizen_arif',
                email='arif@gmail.com',
                role='CITIZEN',
            )
            citizen_user.set_unusable_password()
            citizen_user.save()
        login(request, citizen_user)
        messages.info(request, f"Logged in as Citizen: {citizen_user.username}")
        return redirect('index')
    else:
        logout(request)
        messages.info(request, "Logged out to Anonymous Citizen mode.")
        return redirect('index')


def _find_user_by_identifier(raw_identifier: str):
    """
    Safely resolves a CustomUser from a username, email, phone number, or employee ID
    without matching blank strings or accidental digit substrings in usernames.
    """
    raw = (raw_identifier or '').strip()
    if not raw:
        return None

    # 1. Exact username match (case-insensitive)
    by_username = CustomUser.objects.filter(username__iexact=raw).first()
    if by_username:
        return by_username

    # 2. Exact email match
    if '@' in raw:
        return CustomUser.objects.filter(email__iexact=raw.lower()).exclude(email='').first()

    # 3. Official government employee ID match
    by_emp_id = CustomUser.objects.filter(gov_employee_id__iexact=raw).exclude(gov_employee_id='').first()
    if by_emp_id:
        return by_emp_id

    # 4. Bangladeshi mobile number match (only when input contains no letters and >= 10 digits)
    if not any(ch.isalpha() for ch in raw):
        clean_phone = normalize_identifier(raw)
        if len(clean_phone) >= 10:
            return CustomUser.objects.filter(phone_number__icontains=clean_phone).exclude(phone_number='').first()

    return None


def login_view(request):
    """
    Unified, strict Sign-In page.
    Distinguishes between Citizens and Municipal Authorities,
    supporting standard password login or fast OTP-based verification.
    """
    if request.user.is_authenticated:
        if request.user.is_official():
            return redirect('authority_dashboard')
        return redirect('profile')

    default_role = request.GET.get('role', 'citizen').upper()
    if default_role not in ['CITIZEN', 'OFFICIAL']:
        default_role = 'CITIZEN'

    if request.method == 'POST':
        form = LoginForm(request.POST)
        role = request.POST.get('role', 'CITIZEN')
        auth_type = request.POST.get('auth_type', 'password')
        raw_identifier = request.POST.get('identifier', '').strip()

        # 1. Password-based authentication
        if auth_type == 'password':
            password = request.POST.get('password', '')
            user_match = _find_user_by_identifier(raw_identifier)

            if user_match:
                if not user_match.is_active:
                    messages.error(request, _("This account has been blocked or deactivated by an administrator."))
                    return render(request, 'auth/login.html', {'form': form, 'active_role': role, 'auth_type': auth_type})
                user = authenticate(request, username=user_match.username, password=password)
                if user is not None:
                    if role == 'OFFICIAL' and not user.is_official():
                        messages.error(request, _("This account does not have municipal authority clearance. Please sign in as Citizen."))
                        return render(request, 'auth/login.html', {'form': form, 'active_role': role, 'auth_type': auth_type})

                    # Enforce email verification link before password sign-in
                    if user.email and not user.is_verified and not user.is_superuser:
                        link_res = send_email_verification_link(request, user)
                        request.session['unverified_user_id'] = user.id
                        if link_res.get('success') or link_res.get('cooldown'):
                            messages.warning(
                                request,
                                _("Please verify your email address before signing in. We sent a verification link to %(email)s.")
                                % {'email': user.email}
                            )
                        else:
                            messages.error(request, link_res.get('message'))

                        use_dev_link = settings.DEBUG and (
                            not getattr(settings, 'EMAIL_SMTP_CONFIGURED', False)
                            or link_res.get('fallback_console')
                            or bool(request.session.get('dev_verify_url'))
                        )
                        if link_res.get('fallback_console'):
                            request.session['dev_verify_url'] = link_res.get('verify_url')
                        dev_verify_url = link_res.get('verify_url') if use_dev_link else None
                        return render(request, 'auth/login.html', {
                            'form': form,
                            'active_role': role,
                            'auth_type': auth_type,
                            'unverified_email': user.email,
                            'dev_verify_url': dev_verify_url,
                        })

                    login(request, user)
                    if not request.POST.get('remember_me'):
                        request.session.set_expiry(0)
                    messages.success(request, _("Welcome back, %(name)s!") % {'name': user.first_name or user.username})
                    if user.is_official():
                        return redirect('authority_dashboard')
                    return redirect('index')

            messages.error(request, _("Invalid credentials. Please verify your Gmail/phone/username and password."))
            return render(request, 'auth/login.html', {'form': form, 'active_role': role, 'auth_type': auth_type})

        # 2. Fast OTP-based authentication (Gmail / SMS)
        elif auth_type == 'otp':
            user_match = _find_user_by_identifier(raw_identifier)

            if not user_match:
                messages.error(request, _("No registered account found matching '%(id)s'. Please create an account first.") % {'id': raw_identifier})
                return render(request, 'auth/login.html', {'form': form, 'active_role': role, 'auth_type': auth_type})

            if not user_match.is_active:
                messages.error(request, _("This account has been blocked or deactivated by an administrator."))
                return render(request, 'auth/login.html', {'form': form, 'active_role': role, 'auth_type': auth_type})

            dest = user_match.email or user_match.phone_number
            res = send_verification_otp(dest, purpose='login', full_name=user_match.first_name or user_match.username)
            request.session['pending_user_id'] = user_match.id
            request.session['pending_identifier'] = dest
            request.session['pending_purpose'] = 'login'

            messages.info(request, res['message'])
            return redirect('verify_otp')
    else:
        form = LoginForm(initial={'role': default_role, 'auth_type': 'password'})

    unverified_email = None
    dev_verify_url = None
    if request.GET.get('pending_verify') == '1':
        pending_uid = request.session.get('unverified_user_id')
        if pending_uid:
            pending_user = CustomUser.objects.filter(pk=pending_uid, is_verified=False).first()
            if pending_user and pending_user.email:
                unverified_email = pending_user.email
                if settings.DEBUG and (not getattr(settings, 'EMAIL_SMTP_CONFIGURED', False) or request.session.get('dev_verify_url')):
                    dev_verify_url = request.session.get('dev_verify_url')

    context = {
        'form': form,
        'active_role': default_role,
        'auth_type': 'password',
        'unverified_email': unverified_email,
        'dev_verify_url': dev_verify_url,
    }
    return render(request, 'auth/login.html', context)


def verify_email_link_view(request, token):
    """
    Confirms a user's email address from a signed email verification link,
    unlocking password sign-in on /login/.
    """
    res = verify_email_verification_token(token)
    if res.get('success'):
        user = res['user']
        for k in ['unverified_user_id', 'dev_verify_url']:
            request.session.pop(k, None)
        if res.get('already_verified'):
            messages.info(request, _("Your email address is already verified. Please sign in below."))
        else:
            messages.success(request, res['message'])
        if user.is_official():
            return redirect(f"{reverse('login')}?role=official")
        return redirect('login')

    messages.error(request, res['message'])
    return redirect('login')


@require_POST
def resend_verification_link_view(request):
    """
    Resends a signed email verification link for a pending unverified user.
    """
    pending_uid = request.session.get('unverified_user_id')
    raw_email = (request.POST.get('email') or '').strip().lower()

    user = None
    if pending_uid:
        user = CustomUser.objects.filter(pk=pending_uid).first()
    if not user and raw_email:
        user = CustomUser.objects.filter(email__iexact=raw_email).first()

    if not user or not user.email:
        messages.error(request, _("Could not find a pending account to verify. Please try signing in again."))
        return redirect('login')

    if user.is_verified:
        messages.info(request, _("Your email is already verified. You can sign in now."))
        return redirect('login')

    link_res = send_email_verification_link(request, user)
    request.session['unverified_user_id'] = user.id
    if settings.DEBUG and (not getattr(settings, 'EMAIL_SMTP_CONFIGURED', False) or link_res.get('fallback_console')):
        request.session['dev_verify_url'] = link_res.get('verify_url')
    else:
        request.session.pop('dev_verify_url', None)

    if link_res.get('success'):
        messages.success(request, link_res['message'])
    elif link_res.get('cooldown'):
        messages.warning(request, link_res['message'])
    else:
        messages.error(request, link_res['message'])

    role_qs = 'role=official&' if user.is_official() else ''
    return redirect(f"{reverse('login')}?{role_qs}pending_verify=1")


def register_citizen_view(request):
    """
    Citizen Sign-Up view strictly enforcing:
    1. '1 Man 1 Account' via salted SHA-256 NID hash
    2. Phone / Gmail verification via OTP
    """
    if request.user.is_authenticated:
        return redirect('profile')

    if request.method == 'POST':
        form = CitizenRegistrationForm(request.POST)
        if form.is_valid():
            cd = form.cleaned_data
            user = CustomUser.objects.create_user(
                username=cd['username'],
                email=cd.get('email', ''),
                phone_number=cd.get('phone_number', ''),
                first_name=cd['full_name'],
                password=cd['password'],
                role='CITIZEN',
                nid_number=cd.get('nid_clean', ''),
                nid_hash=cd.get('nid_hash') or None,
                is_verified=False
            )

            # If an email was provided, require clicking the email verification link before password sign-in
            if cd.get('email'):
                link_res = send_email_verification_link(request, user)
                request.session['unverified_user_id'] = user.id
                if settings.DEBUG and (not getattr(settings, 'EMAIL_SMTP_CONFIGURED', False) or link_res.get('fallback_console')):
                    request.session['dev_verify_url'] = link_res.get('verify_url')
                messages.success(
                    request,
                    _("Account created! %(msg)s Click the link in your email before signing in.")
                    % {'msg': link_res['message']}
                )
                return redirect(f"{reverse('login')}?pending_verify=1")

            # Fallback for phone-only registration (no email provided): SMS OTP
            dest = cd.get('phone_number')
            res = send_verification_otp(dest, purpose='signup_citizen', full_name=cd['full_name'])

            request.session['pending_user_id'] = user.id
            request.session['pending_identifier'] = dest
            request.session['pending_purpose'] = 'signup_citizen'

            messages.success(request, _("Account registered! %(msg)s") % {'msg': res['message']})
            return redirect('verify_otp')
    else:
        form = CitizenRegistrationForm()

    return render(request, 'auth/register_citizen.html', {'form': form})


def register_official_view(request):
    """
    Municipal Official & Ward Authority Sign-Up.
    Requires Government ID, Department, Ward allocation, and department security passcode.
    """
    if request.user.is_authenticated:
        return redirect('authority_dashboard')

    if request.method == 'POST':
        form = OfficialRegistrationForm(request.POST)
        if form.is_valid():
            cd = form.cleaned_data
            user = CustomUser.objects.create_user(
                username=cd['username'],
                email=cd['email'],
                phone_number=cd['phone_number'],
                first_name=cd['full_name'],
                password=cd['password'],
                role='OFFICIAL',
                gov_employee_id=cd['gov_employee_id'],
                designation=cd['designation'],
                assigned_ward=cd['assigned_ward'],
                assigned_department=cd['assigned_department'],
                is_verified=False,
                is_official_approved=True
            )

            link_res = send_email_verification_link(request, user)
            request.session['unverified_user_id'] = user.id
            if settings.DEBUG and (not getattr(settings, 'EMAIL_SMTP_CONFIGURED', False) or link_res.get('fallback_console')):
                request.session['dev_verify_url'] = link_res.get('verify_url')

            messages.success(
                request,
                _("Municipal Official profile registered! %(msg)s Click the link in your email before signing in.")
                % {'msg': link_res['message']}
            )
            return redirect(f"{reverse('login')}?role=official&pending_verify=1")
    else:
        form = OfficialRegistrationForm()

    return render(request, 'auth/register_official.html', {'form': form})


def verify_otp_view(request):
    """
    Processes 6-digit OTP code verification for Citizen / Official Sign-Up and Passwordless Login.
    """
    user_id = request.session.get('pending_user_id')
    identifier = request.session.get('pending_identifier')
    purpose = request.session.get('pending_purpose', 'signup_citizen')

    if not user_id or not identifier:
        messages.warning(request, _("No pending verification found. Please sign in or register."))
        return redirect('login')

    user = get_object_or_404(CustomUser, id=user_id)

    # Only expose dev_code in DEBUG mode
    clean_id = normalize_identifier(identifier)
    dev_code = None
    if settings.DEBUG:
        latest_otp = OTPRecord.objects.filter(identifier=clean_id, purpose=purpose, is_verified=False).first()
        dev_code = latest_otp.otp_code if (latest_otp and not latest_otp.is_expired()) else None

    if request.method == 'POST':
        form = OTPVerifyForm(request.POST)
        if form.is_valid():
            if not user.is_active:
                messages.error(request, _("This account has been blocked or deactivated by an administrator."))
                return redirect('login')
            code = form.cleaned_data['otp_code']
            res = verify_otp_code(clean_id, code, purpose=purpose)
            if res['success']:
                user.is_verified = True
                user.save(update_fields=['is_verified'])
                login(request, user)

                # Clear session verification variables
                for k in ['pending_user_id', 'pending_identifier', 'pending_purpose']:
                    if k in request.session:
                        del request.session[k]

                messages.success(request, _("🎉 Verification successful! Welcome %(name)s.") % {'name': user.first_name or user.username})
                if user.is_official():
                    return redirect('authority_dashboard')
                return redirect('profile')
            else:
                messages.error(request, res['message'])
    else:
        form = OTPVerifyForm()

    context = {
        'form': form,
        'user_obj': user,
        'identifier': identifier,
        'purpose': purpose,
        'dev_code': dev_code,
    }
    return render(request, 'auth/verify_otp.html', context)


def resend_otp_api(request):
    """
    AJAX endpoint to trigger an OTP resend.
    """
    if request.method == 'POST':
        identifier = request.session.get('pending_identifier') or request.POST.get('identifier')
        purpose = request.session.get('pending_purpose') or request.POST.get('purpose', 'signup_citizen')
        user_id = request.session.get('pending_user_id')
        user_name = ''
        if user_id:
            u = CustomUser.objects.filter(id=user_id).first()
            if u:
                user_name = u.first_name or u.username

        if not identifier:
            return JsonResponse({'status': 'error', 'message': 'Identifier required.'}, status=400)

        res = send_verification_otp(identifier, purpose=purpose, full_name=user_name)
        if res['success']:
            payload = {'status': 'success', 'message': res['message']}
            if settings.DEBUG:
                payload['dev_code'] = res.get('dev_code')
            return JsonResponse(payload)
        return JsonResponse({'status': 'error', 'message': res['message']}, status=429 if res.get('cooldown') else 400)

    return JsonResponse({'status': 'error', 'message': 'Method not allowed'}, status=405)


def logout_view(request):
    """
    Terminates user session and redirects to civic dashboard.
    """
    logout(request)
    messages.info(request, _("You have been logged out."))
    return redirect('index')


def _build_activity_item(issue, action_label, timestamp=None, note=''):
    ward_text = _format_ward_jurisdiction(issue.ward, _('Faridpur Pourashava'))
    location = issue.address or ward_text
    if issue.address and issue.ward and issue.ward.ward_number not in issue.address:
        location = f"{issue.address} · {issue.ward.ward_number}"
    return {
        'id': issue.id,
        'title': issue.title,
        'status': issue.status,
        'status_label': _(issue.status),
        'category_label': _(issue.category),
        'date': timestamp or issue.resolved_at or issue.updated_at or issue.created_at,
        'action_label': action_label,
        'location': location,
        'note': (note or '').strip(),
        'upvotes_count': issue.upvotes_count,
    }


def profile_view(request, username=None, member_id=None):
    """
    Unified Card-based Profile Page (Own Editable Profile + Read-Only Leaderboard Member Profile).
    Loads any Authority or Citizen member by their unique ID (`member_id`), displaying actual
    name, role, jurisdiction, verification status, rank, solved cases, upvotes, score, awards,
    and activity history while keeping other members' profiles strictly read-only.
    """
    profile_user = None
    virtual_ward = None
    virtual_guest_issue = None

    if member_id is not None:
        raw_mid = str(member_id).strip()
        if raw_mid.isdigit():
            profile_user = get_object_or_404(
                CustomUser.objects.select_related('assigned_ward', 'assigned_department'),
                pk=int(raw_mid),
            )
        elif raw_mid.startswith('ward-') and raw_mid[5:].isdigit():
            ward_pk = int(raw_mid[5:])
            virtual_ward = get_object_or_404(Ward, pk=ward_pk)
            linked_official = (
                CustomUser.objects.select_related('assigned_ward', 'assigned_department')
                .filter(role='OFFICIAL', assigned_ward=virtual_ward)
                .order_by('-credit_score', 'id')
                .first()
            )
            if linked_official:
                profile_user = linked_official
                virtual_ward = None
        elif raw_mid.startswith('guest-') and raw_mid[6:].isdigit():
            issue_pk = int(raw_mid[6:])
            virtual_guest_issue = get_object_or_404(
                Issue.objects.select_related('ward'),
                pk=issue_pk,
                reporter__isnull=True,
            )
            g_name = (virtual_guest_issue.reporter_name or '').strip()
            if not g_name or g_name == 'Anonymous Citizen':
                raise Http404("Member profile not found.")
        else:
            raise Http404("Member profile not found.")
    elif username is not None:
        raw_uname = str(username).strip()
        profile_user = (
            CustomUser.objects.select_related('assigned_ward', 'assigned_department')
            .filter(username=raw_uname)
            .first()
        )
        if not profile_user and raw_uname.isdigit():
            profile_user = (
                CustomUser.objects.select_related('assigned_ward', 'assigned_department')
                .filter(pk=int(raw_uname))
                .first()
            )
        if not profile_user:
            raise Http404("Member profile not found.")
    else:
        if not request.user.is_authenticated:
            return redirect(f"{reverse('login')}?next={request.path}")
        profile_user = (
            CustomUser.objects.select_related('assigned_ward', 'assigned_department')
            .filter(pk=request.user.pk)
            .first()
            or request.user
        )

    is_owner = bool(
        profile_user is not None
        and request.user.is_authenticated
        and request.user.pk == profile_user.pk
    )

    from_param = (request.GET.get('from') or request.POST.get('from_board') or '').strip().lower()
    if from_param not in ('authority', 'citizens'):
        referer = request.META.get('HTTP_REFERER') or ''
        if '/leaderboard/authority' in referer:
            from_param = 'authority'
        elif '/leaderboard/citizens' in referer:
            from_param = 'citizens'

    if request.method == 'POST':
        if not is_owner or profile_user is None:
            return HttpResponseForbidden("Read-only profile: you can only edit your own profile.")
        form = UserProfileUpdateForm(request.POST, request.FILES, instance=profile_user)
        if form.is_valid():
            form.save()
            messages.success(request, _("Profile details and image updated successfully!"))
            if member_id is not None:
                target_url = reverse('member_profile', args=[profile_user.id])
                if from_param in ('authority', 'citizens'):
                    target_url = f"{target_url}?from={from_param}"
                return redirect(target_url)
            if from_param in ('authority', 'citizens'):
                return redirect(f"{reverse('profile')}?from={from_param}")
            return redirect('profile')
    else:
        form = UserProfileUpdateForm(instance=profile_user) if (is_owner and profile_user is not None) else None

    # Build unified member profile data & activity history across all 4 member sources
    activity_items = []
    reported_issues = []

    if profile_user is not None and profile_user.is_official():
        auth_leaders = _build_authority_leaders()
        leader_entry = next((item for item in auth_leaders if item.get('user_id') == profile_user.id), None)

        if profile_user.assigned_ward_id:
            ward_scope_qs = Issue.objects.select_related('ward', 'department').filter(
                Q(resolved_by=profile_user) | Q(ward_id=profile_user.assigned_ward_id)
            ).distinct()
            solved_qs = Issue.objects.select_related('ward', 'department').filter(
                Q(resolved_by=profile_user) | Q(ward_id=profile_user.assigned_ward_id, status='Resolved')
            ).distinct()
        else:
            ward_scope_qs = Issue.objects.select_related('ward', 'department').filter(
                Q(resolved_by=profile_user) | Q(status_logs__changed_by=profile_user)
            ).distinct()
            solved_qs = Issue.objects.select_related('ward', 'department').filter(
                resolved_by=profile_user
            ).distinct()

        solved_list = list(solved_qs.order_by('-resolved_at', '-updated_at', '-created_at'))
        solved_count = leader_entry['solved_count'] if leader_entry else len(solved_list)
        upvotes_honored = leader_entry['upvotes_honored'] if leader_entry else sum(i.upvotes_count for i in solved_list)
        in_progress_count = ward_scope_qs.filter(status='In Progress').count()
        total_cases_handled = ward_scope_qs.count()
        upvotes_given = Issue.objects.filter(upvotes__user=profile_user).distinct().count()

        computed_credit = (
            leader_entry['credit_score']
            if leader_entry
            else max(profile_user.credit_score or 100, 400 + solved_count * 65 + upvotes_honored * 5)
        )
        display_name = profile_user.get_full_name() or profile_user.username
        fallback_role = _('System Administrator') if profile_user.role == 'ADMIN' else _('Municipal Engineer')
        clean_designation = (
            leader_entry['designation']
            if leader_entry
            else _clean_role_title(profile_user.designation, fallback_role)
        )
        jurisdiction_label = (
            leader_entry['ward_label']
            if leader_entry
            else _format_ward_jurisdiction(profile_user.assigned_ward, _('Faridpur Pourashava · Citywide Jurisdiction'))
        )
        dept_name = (
            leader_entry['department']
            if leader_entry
            else (_(profile_user.assigned_department.name) if profile_user.assigned_department else _('Civil Infrastructure & Road Engineering'))
        )
        raw_award = (profile_user.authority_prize_title or '').strip()
        award_title = raw_award or (leader_entry['badge'] if leader_entry else _('Public Support Star • Active Authority'))

        # Build rich activity history: resolved issues + triage audit logs + active ward issues
        seen_issue_ids = set()
        triage_logs = list(
            StatusHistory.objects.select_related('issue__ward', 'issue__department')
            .filter(changed_by=profile_user)
            .order_by('-timestamp')[:12]
        )
        latest_log_by_issue = {}
        for log in triage_logs:
            if log.issue_id not in latest_log_by_issue:
                latest_log_by_issue[log.issue_id] = log

        for iss in solved_list:
            if iss.id in seen_issue_ids:
                continue
            seen_issue_ids.add(iss.id)
            log = latest_log_by_issue.get(iss.id)
            note = iss.resolution_notes or (log.comment if log else '')
            activity_items.append(
                _build_activity_item(iss, _('Solved civic case'), iss.resolved_at or iss.updated_at, note)
            )

        for log in triage_logs:
            iss = log.issue
            if iss.id in seen_issue_ids:
                continue
            seen_issue_ids.add(iss.id)
            activity_items.append(
                _build_activity_item(iss, _('Triaged → %(status)s') % {'status': _(log.new_status)}, log.timestamp, log.comment)
            )

        if len(activity_items) < 8 and profile_user.assigned_ward_id:
            extra_ward_issues = (
                Issue.objects.select_related('ward', 'department')
                .filter(ward_id=profile_user.assigned_ward_id)
                .exclude(id__in=seen_issue_ids)
                .order_by('-upvotes_count', '-created_at')[: 8 - len(activity_items)]
            )
            for iss in extra_ward_issues:
                seen_issue_ids.add(iss.id)
                activity_items.append(
                    _build_activity_item(iss, _('Ward jurisdiction docket'), iss.updated_at or iss.created_at, '')
                )

        activity_items = activity_items[:10]
        reported_issues = solved_list[:8]

        if profile_user.is_official_approved and profile_user.is_verified:
            ver_label = _('Approved & OTP Verified')
            ver_ok = True
        elif profile_user.is_official_approved:
            ver_label = _('Official Approved')
            ver_ok = True
        elif profile_user.is_verified:
            ver_label = _('OTP Verified')
            ver_ok = True
        else:
            ver_label = _('Pending Verification')
            ver_ok = False

        member_profile = {
            'member_id': str(profile_user.id),
            'name': display_name,
            'username': profile_user.username,
            'handle': f"@{profile_user.username}",
            'initials': _compute_initials(display_name),
            'has_custom_avatar': bool(profile_user.profile_picture),
            'avatar_url': profile_user.avatar_url,
            'is_official': True,
            'role_code': profile_user.role,
            'role_badge_label': _('System Administrator') if profile_user.role == 'ADMIN' else _('Municipal Authority'),
            'designation': clean_designation,
            'jurisdiction_label': jurisdiction_label,
            'ward_full_label': (
                f"{profile_user.assigned_ward.ward_number} — {profile_user.assigned_ward.name}"
                if profile_user.assigned_ward
                else str(_("Faridpur — Pourashava Citywide"))
            ),
            'city_corporation': (
                profile_user.assigned_ward.city_corporation
                if profile_user.assigned_ward
                else 'Faridpur Pourashava'
            ),
            'department_name': dept_name,
            'employee_id_label': profile_user.gov_employee_id or 'FMC-OFFICIAL',
            'is_verified': ver_ok,
            'verification_label': ver_label,
            'credential_title': _('Official Clearance & ID'),
            'credential_value': profile_user.gov_employee_id or str(_('Approved Municipal Credential')),
            'credential_badge': _('Verified Authority') if profile_user.is_official_approved else '',
            'masked_nid': profile_user.masked_nid,
            'has_nid_hash': bool(profile_user.nid_hash),
            'display_email': profile_user.email if is_owner else _mask_email(profile_user.email),
            'masked_phone': profile_user.masked_phone,
            'member_since': profile_user.date_joined,
            'rank': leader_entry['rank'] if leader_entry else None,
            'rank_display': leader_entry['rank_display'] if leader_entry else '—',
            'total_board_members': leader_entry['total_members'] if leader_entry else len(auth_leaders),
            'board_name': _('Authority Board'),
            'credit_score': computed_credit,
            'credit_score_display': f"{computed_credit:,}",
            'award_title': award_title,
            'recognition_tier': leader_entry['recognition_tier'] if leader_entry else 'verified',
            'recognition_label': leader_entry['recognition_label'] if leader_entry else _('Verified'),
        }

        stats = {
            'total_reported': total_cases_handled,
            'resolved_count': solved_count,
            'solved_count': solved_count,
            'in_progress_count': in_progress_count,
            'upvotes_count': upvotes_honored,
            'upvotes_given': upvotes_given,
        }

    elif virtual_ward is not None:
        auth_leaders = _build_authority_leaders()
        target_mid = f"ward-{virtual_ward.id}"
        leader_entry = next((item for item in auth_leaders if item['member_id'] == target_mid), None)

        ward_issues_qs = virtual_ward.issues.select_related('ward', 'department').all()
        solved_list = list(ward_issues_qs.filter(status='Resolved').order_by('-resolved_at', '-updated_at', '-created_at'))
        active_list = list(ward_issues_qs.exclude(status='Resolved').order_by('-upvotes_count', '-created_at')[:6])

        solved_count = leader_entry['solved_count'] if leader_entry else len(solved_list)
        upvotes_honored = leader_entry['upvotes_honored'] if leader_entry else sum(i.upvotes_count for i in solved_list)
        in_progress_count = ward_issues_qs.filter(status='In Progress').count()
        total_cases_handled = ward_issues_qs.count()
        computed_credit = leader_entry['credit_score'] if leader_entry else (380 + solved_count * 60 + upvotes_honored * 5)

        for iss in solved_list[:8]:
            activity_items.append(
                _build_activity_item(iss, _('Solved in ward jurisdiction'), iss.resolved_at or iss.updated_at, iss.resolution_notes)
            )
        for iss in active_list[: max(0, 8 - len(activity_items))]:
            activity_items.append(
                _build_activity_item(iss, _('Active ward docket'), iss.updated_at or iss.created_at, '')
            )

        earliest_issue = ward_issues_qs.order_by('created_at').first()
        jurisdiction_label = _format_ward_jurisdiction(virtual_ward, _('Faridpur Pourashava'))
        emp_code = f"WARD-{virtual_ward.ward_number.upper().replace(' ', '-')}"

        member_profile = {
            'member_id': target_mid,
            'name': virtual_ward.councillor_name,
            'username': None,
            'handle': f"{virtual_ward.ward_number} · {virtual_ward.city_corporation}",
            'initials': _compute_initials(virtual_ward.councillor_name),
            'has_custom_avatar': False,
            'avatar_url': '/static/img/avatar_official.svg',
            'is_official': True,
            'role_code': 'OFFICIAL',
            'role_badge_label': _('Municipal Authority'),
            'designation': _('Ward Councillor'),
            'jurisdiction_label': jurisdiction_label,
            'ward_full_label': f"{virtual_ward.ward_number} — {virtual_ward.name}",
            'city_corporation': virtual_ward.city_corporation,
            'department_name': _('Municipal Ward Council Office'),
            'employee_id_label': emp_code,
            'is_verified': True,
            'verification_label': _('Ward Council Verified'),
            'credential_title': _('Official Clearance & ID'),
            'credential_value': emp_code,
            'credential_badge': _('Elected Ward Office'),
            'masked_nid': str(_('Verified Public Office')),
            'has_nid_hash': False,
            'display_email': virtual_ward.contact_email or '—',
            'masked_phone': _mask_phone_str(virtual_ward.contact_phone),
            'member_since': earliest_issue.created_at if earliest_issue else None,
            'rank': leader_entry['rank'] if leader_entry else None,
            'rank_display': leader_entry['rank_display'] if leader_entry else '—',
            'total_board_members': leader_entry['total_members'] if leader_entry else len(auth_leaders),
            'board_name': _('Authority Board'),
            'credit_score': computed_credit,
            'credit_score_display': f"{computed_credit:,}",
            'award_title': leader_entry['badge'] if leader_entry else _('Active Ward Jurisdiction'),
            'recognition_tier': leader_entry['recognition_tier'] if leader_entry else 'neutral',
            'recognition_label': leader_entry['recognition_label'] if leader_entry else _('Active ward'),
        }

        profile_user = SimpleNamespace(
            username=emp_code.lower(),
            get_full_name=virtual_ward.councillor_name,
            avatar_url='/static/img/avatar_official.svg',
            role='OFFICIAL',
            is_official=True,
            designation=str(_('Ward Councillor')),
            credit_score=computed_credit,
            authority_prize_title=member_profile['award_title'],
            is_verified=True,
            masked_nid=member_profile['masked_nid'],
            nid_hash=None,
            email=member_profile['display_email'],
            masked_phone=member_profile['masked_phone'],
            date_joined=member_profile['member_since'],
            assigned_ward=virtual_ward,
            assigned_department=SimpleNamespace(name=str(_('Municipal Ward Council Office'))),
            gov_employee_id=emp_code,
        )
        reported_issues = solved_list[:8]
        stats = {
            'total_reported': total_cases_handled,
            'resolved_count': solved_count,
            'solved_count': solved_count,
            'in_progress_count': in_progress_count,
            'upvotes_count': upvotes_honored,
            'upvotes_given': 0,
        }

    elif profile_user is not None:
        # Registered Citizen Member (own profile or clicked from Citizen Leaderboard)
        cit_leaders = _build_citizen_leaders()
        leader_entry = next((item for item in cit_leaders if item.get('user_id') == profile_user.id), None)

        reported_qs = profile_user.reported_issues.select_related('ward', 'department').order_by('-created_at')
        reported_list = list(reported_qs)
        total_reported = len(reported_list)
        resolved_count = sum(1 for i in reported_list if i.status == 'Resolved')
        in_progress_count = sum(1 for i in reported_list if i.status == 'In Progress')
        upvotes_mobilized = sum(i.upvotes_count for i in reported_list)

        endorsement_qs = (
            Upvote.objects.select_related('issue__ward', 'issue__department')
            .filter(user=profile_user)
            .order_by('-created_at')
        )
        upvotes_given = endorsement_qs.values('issue_id').distinct().count()

        first_ward = reported_list[0].ward if reported_list else profile_user.assigned_ward
        computed_credit = (
            leader_entry['credit_score']
            if leader_entry
            else max(profile_user.credit_score or 100, 150 + total_reported * 40 + upvotes_mobilized * 6)
        )
        display_name = profile_user.get_full_name() or profile_user.username
        jurisdiction_label = (
            leader_entry['ward_label']
            if leader_entry
            else _format_ward_jurisdiction(first_ward, _('Faridpur Pourashava'))
        )
        raw_award = (profile_user.authority_prize_title or '').strip()
        award_title = raw_award or (leader_entry['prize_badge'] if leader_entry else '')

        seen_issue_ids = set()
        for iss in reported_list[:10]:
            seen_issue_ids.add(iss.id)
            action_lbl = _('Reported · Resolved by authority') if iss.status == 'Resolved' else _('Reported civic issue')
            activity_items.append(_build_activity_item(iss, action_lbl, iss.created_at, iss.resolution_notes if iss.status == 'Resolved' else ''))

        if len(activity_items) < 10:
            for upv in endorsement_qs[:10]:
                if upv.issue_id in seen_issue_ids:
                    continue
                seen_issue_ids.add(upv.issue_id)
                activity_items.append(_build_activity_item(upv.issue, _('Endorsed community report'), upv.created_at, ''))
                if len(activity_items) >= 10:
                    break

        role_subtitle = (
            _clean_role_title(profile_user.designation, '')
            if profile_user.designation
            else (leader_entry['role_label'] if leader_entry else _('Verified Community Reporter'))
        )

        member_profile = {
            'member_id': str(profile_user.id),
            'name': display_name,
            'username': profile_user.username,
            'handle': f"@{profile_user.username}",
            'initials': _compute_initials(display_name),
            'has_custom_avatar': bool(profile_user.profile_picture),
            'avatar_url': profile_user.avatar_url,
            'is_official': False,
            'role_code': 'CITIZEN',
            'role_badge_label': _('Verified Citizen Reporter') if (profile_user.is_verified or total_reported > 0) else _('Community Citizen'),
            'designation': role_subtitle,
            'jurisdiction_label': jurisdiction_label,
            'ward_full_label': (
                f"{first_ward.ward_number} — {first_ward.name}"
                if first_ward
                else str(_("Faridpur Pourashava"))
            ),
            'city_corporation': first_ward.city_corporation if first_ward else 'Faridpur Pourashava',
            'department_name': '',
            'employee_id_label': '',
            'is_verified': bool(profile_user.is_verified),
            'verification_label': _('OTP Verified') if profile_user.is_verified else _('Pending OTP'),
            'credential_title': _('National ID Status (Optional)'),
            'credential_value': profile_user.masked_nid,
            'credential_badge': _('Salt-Hashed') if profile_user.nid_hash else '',
            'masked_nid': profile_user.masked_nid,
            'has_nid_hash': bool(profile_user.nid_hash),
            'display_email': (profile_user.email or '—') if is_owner else _mask_email(profile_user.email),
            'masked_phone': profile_user.masked_phone,
            'member_since': profile_user.date_joined,
            'rank': leader_entry['rank'] if leader_entry else None,
            'rank_display': leader_entry['rank_display'] if leader_entry else '—',
            'total_board_members': leader_entry['total_members'] if leader_entry else len(cit_leaders),
            'board_name': _('Citizen Board'),
            'credit_score': computed_credit,
            'credit_score_display': f"{computed_credit:,}",
            'award_title': award_title,
            'recognition_tier': leader_entry['recognition_tier'] if leader_entry else ('verified' if profile_user.is_verified else 'neutral'),
            'recognition_label': leader_entry['recognition_label'] if leader_entry else (_('Verified reporter') if profile_user.is_verified else _('Community member')),
        }

        reported_issues = reported_list[:8]
        stats = {
            'total_reported': total_reported,
            'resolved_count': resolved_count,
            'solved_count': resolved_count,
            'in_progress_count': in_progress_count,
            'upvotes_count': upvotes_mobilized,
            'upvotes_given': upvotes_given,
        }

    else:
        # Phone-Verified Guest Reporter on Citizen Leaderboard (`guest-<issue_id>`)
        guest_name = (virtual_guest_issue.reporter_name or '').strip()
        cit_leaders = _build_citizen_leaders()
        leader_entry = next(
            (item for item in cit_leaders if item.get('user_id') is None and item['name'].lower() == guest_name.lower()),
            None,
        )

        guest_qs = (
            Issue.objects.select_related('ward', 'department')
            .filter(reporter__isnull=True, reporter_name__iexact=guest_name)
            .order_by('-created_at')
        )
        guest_list = list(guest_qs)
        total_reported = len(guest_list)
        resolved_count = sum(1 for i in guest_list if i.status == 'Resolved')
        in_progress_count = sum(1 for i in guest_list if i.status == 'In Progress')
        upvotes_mobilized = sum(i.upvotes_count for i in guest_list)
        first_ward = guest_list[0].ward if guest_list else virtual_guest_issue.ward
        first_phone = next((i.reporter_phone for i in guest_list if i.reporter_phone), '')
        earliest_dt = guest_list[-1].created_at if guest_list else virtual_guest_issue.created_at

        computed_credit = leader_entry['credit_score'] if leader_entry else (140 + total_reported * 40 + upvotes_mobilized * 6)
        jurisdiction_label = (
            leader_entry['ward_label']
            if leader_entry
            else _format_ward_jurisdiction(first_ward, _('Faridpur Pourashava'))
        )
        ward_num = first_ward.ward_number if first_ward else 'Local Ward'
        award_title = (
            leader_entry['prize_badge']
            if leader_entry
            else (f"Prized by {ward_num} Authority • Civic Sentinel Prize" if upvotes_mobilized >= 15 else f"{ward_num} Authority Commendation")
        )

        for iss in guest_list[:10]:
            action_lbl = _('Reported · Resolved by authority') if iss.status == 'Resolved' else _('Reported civic issue')
            activity_items.append(_build_activity_item(iss, action_lbl, iss.created_at, iss.resolution_notes if iss.status == 'Resolved' else ''))

        target_mid = leader_entry['member_id'] if leader_entry else f"guest-{virtual_guest_issue.id}"
        member_profile = {
            'member_id': target_mid,
            'name': guest_name,
            'username': None,
            'handle': str(_('Phone OTP Verified Reporter')),
            'initials': _compute_initials(guest_name),
            'has_custom_avatar': False,
            'avatar_url': '/static/img/avatar_citizen.svg',
            'is_official': False,
            'role_code': 'CITIZEN',
            'role_badge_label': _('Verified Citizen Reporter'),
            'designation': _('Phone-Verified Reporter'),
            'jurisdiction_label': jurisdiction_label,
            'ward_full_label': f"{first_ward.ward_number} — {first_ward.name}" if first_ward else str(_('Faridpur Pourashava')),
            'city_corporation': first_ward.city_corporation if first_ward else 'Faridpur Pourashava',
            'department_name': '',
            'employee_id_label': '',
            'is_verified': True,
            'verification_label': _('Phone OTP Verified'),
            'credential_title': _('National ID Status (Optional)'),
            'credential_value': str(_('Not Provided')),
            'credential_badge': '',
            'masked_nid': str(_('Not Provided')),
            'has_nid_hash': False,
            'display_email': '—',
            'masked_phone': _mask_phone_str(first_phone),
            'member_since': earliest_dt,
            'rank': leader_entry['rank'] if leader_entry else None,
            'rank_display': leader_entry['rank_display'] if leader_entry else '—',
            'total_board_members': leader_entry['total_members'] if leader_entry else len(cit_leaders),
            'board_name': _('Citizen Board'),
            'credit_score': computed_credit,
            'credit_score_display': f"{computed_credit:,}",
            'award_title': award_title,
            'recognition_tier': leader_entry['recognition_tier'] if leader_entry else 'verified',
            'recognition_label': leader_entry['recognition_label'] if leader_entry else _('Verified reporter'),
        }

        profile_user = SimpleNamespace(
            username='',
            get_full_name=guest_name,
            avatar_url='/static/img/avatar_citizen.svg',
            role='CITIZEN',
            is_official=False,
            designation=str(_('Phone-Verified Reporter')),
            credit_score=computed_credit,
            authority_prize_title=award_title,
            is_verified=True,
            masked_nid=str(_('Not Provided')),
            nid_hash=None,
            email='—',
            masked_phone=member_profile['masked_phone'],
            date_joined=earliest_dt,
            assigned_ward=first_ward,
            assigned_department=None,
            gov_employee_id='',
        )
        reported_issues = guest_list[:8]
        stats = {
            'total_reported': total_reported,
            'resolved_count': resolved_count,
            'solved_count': resolved_count,
            'in_progress_count': in_progress_count,
            'upvotes_count': upvotes_mobilized,
            'upvotes_given': 0,
        }

    # Resolve Back to Leaderboard destination (Authority Board vs Citizen Board)
    if from_param == 'authority':
        target_board = 'authority'
    elif from_param == 'citizens':
        target_board = 'citizens'
    else:
        target_board = 'authority' if member_profile['is_official'] else 'citizens'

    if target_board == 'authority':
        back_leaderboard_url = reverse('authority_leaderboard')
        leaderboard_breadcrumb_label = _('Authority Leaderboard')
    else:
        back_leaderboard_url = reverse('citizen_leaderboard')
        leaderboard_breadcrumb_label = _('Citizen Leaderboard')

    if is_owner and profile_user is not None and hasattr(profile_user, 'pk'):
        if member_id is not None:
            edit_form_action = reverse('member_profile', args=[profile_user.pk])
        else:
            edit_form_action = reverse('profile')
    else:
        edit_form_action = reverse('profile')

    context = {
        'profile_user': profile_user,
        'member_profile': member_profile,
        'is_owner': is_owner,
        'form': form,
        'edit_form_action': edit_form_action,
        'from_board': from_param if from_param in ('authority', 'citizens') else '',
        'reported_issues': reported_issues,
        'activity_items': activity_items,
        'stats': stats,
        'back_leaderboard_url': back_leaderboard_url,
        'back_leaderboard_label': _('Back to Leaderboard'),
        'leaderboard_breadcrumb_label': leaderboard_breadcrumb_label,
    }
    return render(request, 'issues/profile.html', context)



def reverse_geocode_api(request):
    """
    Reverse geocoding endpoint (OpenStreetMap Nominatim proxy with coordinate caching).
    """
    lat = request.GET.get('lat')
    lng = request.GET.get('lng')

    if not lat or not lng:
        return JsonResponse({'status': 'error', 'message': 'Latitude and longitude parameters required'}, status=400)

    try:
        lat_f = float(lat)
        lng_f = float(lng)
    except (TypeError, ValueError):
        return JsonResponse({'status': 'error', 'message': 'Invalid latitude or longitude'}, status=400)

    cache_key = f"revgeo:{lat_f:.4f}:{lng_f:.4f}"
    cached_payload = cache.get(cache_key)
    if cached_payload is not None:
        return JsonResponse(cached_payload)

    try:
        url = f"https://nominatim.openstreetmap.org/reverse?format=json&lat={lat_f}&lon={lng_f}&zoom=18&addressdetails=1"
        headers = {'User-Agent': 'FixMyCity-Bangladesh/1.0 (academic civic tracker)'}
        resp = requests.get(url, headers=headers, timeout=3.5)
        if resp.status_code == 200:
            data = resp.json()
            full_addr = data.get('display_name', '')
            details = data.get('address', {})

            road = details.get('road', '')
            suburb = details.get('suburb', details.get('neighbourhood', details.get('residential', '')))
            city_dist = details.get('city_district', details.get('city', 'Dhaka'))

            clean_parts = [p for p in [road, suburb, city_dist] if p]
            clean_addr = ", ".join(clean_parts) if clean_parts else full_addr

            payload = {
                'status': 'success',
                'clean_address': clean_addr,
                'full_address': full_addr,
                'details': details,
            }
            cache.set(cache_key, payload, timeout=3600)
            return JsonResponse(payload)
    except Exception:
        pass

    return JsonResponse({
        'status': 'fallback',
        'clean_address': f"Location Pin ({lat_f:.4f}, {lng_f:.4f})",
    })


def ip_locate_api(request):
    """
    Network IP geolocation fallback when browser GPS is unavailable or denied.
    """
    # 1. Try FreeIPAPI (HTTPS)
    try:
        resp = requests.get('https://freeipapi.com/api/json', headers={'User-Agent': 'FixMyCity-BD/1.0'}, timeout=3)
        if resp.status_code == 200:
            d = resp.json()
            lat = d.get('latitude')
            lng = d.get('longitude')
            city = d.get('cityName', 'Dhaka')
            if lat and lng:
                return JsonResponse({
                    'status': 'success',
                    'method': 'ip_network',
                    'lat': float(lat),
                    'lng': float(lng),
                    'city': city,
                    'message': f'Located approx. via Network IP ({city}, Bangladesh)'
                })
    except Exception:
        pass

    # 2. Try IP-API
    try:
        resp = requests.get('http://ip-api.com/json', timeout=3)
        if resp.status_code == 200:
            d = resp.json()
            if d.get('status') == 'success':
                return JsonResponse({
                    'status': 'success',
                    'method': 'ip_network',
                    'lat': float(d.get('lat')),
                    'lng': float(d.get('lon')),
                    'city': d.get('city', 'Dhaka'),
                    'message': f'Located approx. via Network IP ({d.get("city")}, Bangladesh)'
                })
    except Exception:
        pass

    # 3. Default fallback to Dhaka city center
    return JsonResponse({
        'status': 'success',
        'method': 'default_dhaka',
        'lat': 23.8103,
        'lng': 90.4125,
        'city': 'Dhaka',
        'message': 'Defaulted to Dhaka City Center'
    })


@require_POST
@csrf_protect
def mark_notification_read_api(request, notif_id):
    """Marks a single issue notification as read for the connected user or session."""
    q_filter = get_notification_recipient_filter(request)
    if q_filter is None:
        return JsonResponse({'status': 'error', 'message': 'No active session'}, status=403)
    updated = IssueNotification.objects.filter(q_filter, pk=notif_id, is_read=False).update(is_read=True)
    remaining = IssueNotification.objects.filter(q_filter, is_read=False).count()
    return JsonResponse({'status': 'success', 'updated': updated, 'unread_count': remaining})


@require_POST
@csrf_protect
def mark_all_notifications_read_api(request):
    """Marks all unread issue notifications as read for the connected user or session."""
    q_filter = get_notification_recipient_filter(request)
    if q_filter is None:
        return JsonResponse({'status': 'error', 'message': 'No active session'}, status=403)
    updated = IssueNotification.objects.filter(q_filter, is_read=False).update(is_read=True)
    if request.headers.get('x-requested-with') == 'XMLHttpRequest':
        return JsonResponse({'status': 'success', 'updated': updated, 'unread_count': 0})
    next_url = request.POST.get('next') or request.META.get('HTTP_REFERER')
    if next_url and url_has_allowed_host_and_scheme(
        url=next_url,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return redirect(next_url)
    return redirect('index')


