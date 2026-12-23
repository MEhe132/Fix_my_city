"""
Fix My City - Views & API Controllers
Provides citizen reporting, AI image verification pipeline, 1-click social campaigns,
formal PDF petitions, municipal authority dashboard, and public ward accountability board.
"""

from datetime import timedelta
from django.conf import settings
from django.db import IntegrityError, transaction
from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse
from django.http import JsonResponse, HttpResponse, HttpResponseForbidden, Http404
from django.db.models import Q, Count, Avg, Sum, F
from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext as _, gettext_lazy
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_POST
from .models import Issue, Ward, Department, Upvote, StatusHistory, CustomUser, OTPRecord, hash_nid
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
from .notifications import send_council_threshold_email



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
    resolved_issues = Issue.objects.select_related('ward', 'department', 'resolved_by').filter(
        status='Resolved'
    ).order_by('-resolved_at', '-upvotes_count')

    recent_resolved = [i for i in resolved_issues if i.resolved_at and i.resolved_at >= seven_days_ago]
    if not recent_resolved:
        recent_resolved = list(resolved_issues[:3])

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
    escalated_issues = Issue.objects.select_related('ward', 'department', 'reporter').filter(
        upvotes_count__gte=10
    ).order_by('-upvotes_count', '-created_at')

    recent_citizen_issues = [i for i in escalated_issues if i.created_at >= seven_days_ago]
    if not recent_citizen_issues:
        recent_citizen_issues = list(escalated_issues[:3])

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
    counts = dict(Issue.objects.values_list('category').annotate(c=Count('id')))
    open_counts = dict(
        Issue.objects.exclude(status__in=['Resolved', 'Rejected'])
        .values_list('category').annotate(c=Count('id'))
    )
    return [{
        'key': key, 'title': title, 'subtitle': sub,
        'image': f'img/categories/{img}',
        'total': counts.get(key, 0), 'open': open_counts.get(key, 0),
    } for key, title, sub, img in CATEGORY_CARDS]


def _build_top_contributors(limit=6):
    """Most-contributing people (citizens + officials) for the hero carousel."""
    users = CustomUser.objects.filter(role__in=['CITIZEN', 'OFFICIAL']).select_related('assigned_ward').order_by('-credit_score')[:limit]
    result = []
    for u in users:
        if u.role == 'OFFICIAL':
            count = Issue.objects.filter(resolved_by=u).count()
            stat_label = _('Issues Resolved')
        else:
            count = u.reported_issues.count()
            stat_label = _('Issues Reported')
        upvotes = u.reported_issues.aggregate(s=Sum('upvotes_count'))['s'] or 0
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


def category_issues_view(request, category_key):
    """
    Dedicated page for a specific problem category (e.g., Road, Bridge, Streetlight).
    Displays all reported posts in that category as 3-column 3:5 cards.
    """
    cat_meta = next(
        ({'key': k, 'title': t, 'subtitle': s, 'image': f'img/categories/{img}'}
         for k, t, s, img in CATEGORY_CARDS if k == category_key),
        {'key': category_key, 'title': category_key, 'subtitle': 'Civic infrastructure reports', 'image': 'img/categories/other.jpg'}
    )
    issues = Issue.objects.select_related('ward', 'department', 'reporter').filter(
        category=category_key
    ).order_by('-upvotes_count', '-created_at')

    return render(request, 'issues/category_issues.html', {
        'category': cat_meta,
        'issues': issues,
        'total_count': issues.count(),
        'open_count': issues.exclude(status__in=['Resolved', 'Rejected']).count(),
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

    issues = Issue.objects.select_related('ward', 'department').all()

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

    # Aggregated civic statistics
    total_count = Issue.objects.count()
    in_progress_count = Issue.objects.filter(status='In Progress').count()
    resolved_count = Issue.objects.filter(status='Resolved').count()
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
        'verified_reporter_phone': request.session.get('verified_reporter_phone', ''),
    }
    return render(request, 'issues/index.html', context)


def issue_detail_view(request, issue_id):
    """
    Dedicated SEO-Indexable public page for an individual civic issue.
    Shows timeline, evidence photo, verification badge, and citizen action buttons.
    """
    issue = get_object_or_404(Issue.objects.select_related('ward', 'department', 'reporter'), id=issue_id)
    history = issue.status_logs.select_related('changed_by').all().order_by('timestamp')
    campaign = generate_social_campaign_data(issue, request)
    triage_form = MunicipalTriageForm(initial={
        'status': issue.status,
        'department': issue.department,
        'resolution_notes': issue.resolution_notes
    })

    context = {
        'issue': issue,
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


@require_POST
@csrf_protect
def create_issue_view(request):
    """
    Processes 3-Step Mobile Issue Submission:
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

    form = IssueForm(request.POST, request.FILES)
    photo_file = request.FILES.get('photo')

    if form.is_valid():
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

        # 1. Combine AI Verification & Hardware EXIF Pipeline
        if photo_file:
            verification = verify_civic_image(photo_file)

            if not verification['is_genuine']:
                error_msg = verification.get(
                    'alert_message',
                    _("⚠️ Image detected as AI-generated or digital art. Please upload a genuine on-site photograph.")
                )
                if request.headers.get('x-requested-with') == 'XMLHttpRequest':
                    return JsonResponse({'status': 'error', 'ai_flagged': True, 'message': error_msg}, status=400)
                messages.error(request, error_msg)
                return redirect('index')

            issue.verification_status = verification['verification_status']
            issue.ai_confidence_score = verification['confidence_score']
            issue.camera_make = verification['camera_make']
            issue.camera_model = verification['camera_model']
            issue.exif_timestamp = verification['exif_timestamp']

            if verification['lat'] and verification['lng'] and (not issue.latitude or issue.latitude in (23.8103, 23.6070)):
                issue.latitude = verification['lat']
                issue.longitude = verification['lng']

        # Faridpur Sadar center default fallback
        if not issue.latitude or not issue.longitude:
            issue.latitude = 23.6070
            issue.longitude = 89.8429

        # Auto-assign nearest ward if omitted in quick 3-step flow
        if not issue.ward_id:
            issue.ward = _find_nearest_ward(issue.latitude, issue.longitude)

        issue.save()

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
            comment=f"Report logged by {issue.reporter_name}. Verification: {issue.verification_status}."
        )

        if request.headers.get('x-requested-with') == 'XMLHttpRequest':
            return JsonResponse({'status': 'success', 'issue_id': issue.id, 'redirect_url': f'/issues/{issue.id}/'})

        messages.success(request, _("Issue #%(id)s registered successfully!") % {'id': issue.id})
        return redirect('issue_detail', issue_id=issue.id)

    if request.headers.get('x-requested-with') == 'XMLHttpRequest':
        errors = form.errors.as_json()
        return JsonResponse({'status': 'error', 'errors': errors, 'message': _('Please enter a category and short note.')}, status=400)
    messages.error(request, _("Please check the form inputs."))
    return redirect('index')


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

    qs = Issue.objects.select_related('ward').all()

    if ward_id and ward_id != 'all':
        qs = qs.filter(ward_id=ward_id)
    if category and category != 'all':
        qs = qs.filter(category=category)

    data = []
    for issue in qs:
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
            'status': issue.status,
            'verification_status': issue.verification_status,
            'photo_url': issue.photo.url if issue.photo else None,
            'created_at': issue.created_at.strftime('%Y-%m-%d %H:%M')
        })
    return JsonResponse({'issues': data})


@require_POST
@csrf_protect
def upvote_issue_api(request, issue_id):
    """
    AJAX Upvote endpoint with user/session de-duplication, IP rate-limiting,
    per-issue reporter credit cap, and Priority Threshold alert.
    """
    issue = get_object_or_404(Issue, id=issue_id)

    # Ensure session exists
    if not request.session.session_key:
        request.session.save()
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
    issue.refresh_from_db()

    # Reward reporter's Citizen Credit Score (capped per issue, no self-upvote farming)
    if issue.reporter and (not user or user.id != issue.reporter_id):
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

    # Check threshold (10+ upvotes triggers civic escalation)
    notified = False
    if issue.upvotes_count >= 10 and not issue.threshold_notified:
        issue.threshold_notified = True
        if issue.status == 'Pending Verification':
            issue.status = 'Under Review'
        issue.save(update_fields=['threshold_notified', 'status'])
        send_council_threshold_email(issue)
        notified = True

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
    wards = Ward.objects.annotate(
        issues_total=Count('issues'),
        issues_resolved=Count('issues', filter=Q(issues__status='Resolved')),
        issues_in_progress=Count('issues', filter=Q(issues__status='In Progress')),
        issues_pending=Count('issues', filter=Q(issues__status__in=['Pending Verification', 'Under Review']))
    ).all()

    ward_metrics = []
    total_city_issues = 0
    total_city_resolved = 0

    for w in wards:
        total = w.issues_total
        resolved = w.issues_resolved
        total_city_issues += total
        total_city_resolved += resolved

        rate = round((resolved / total * 100), 1) if total > 0 else 0.0
        avg_days = w.avg_resolution_days

        ward_metrics.append({
            'ward': w,
            'total': total,
            'resolved': resolved,
            'in_progress': w.issues_in_progress,
            'pending': w.issues_pending,
            'rate': rate,
            'avg_days': avg_days,
        })

    # Sort by highest resolution rate
    ward_metrics.sort(key=lambda x: x['rate'], reverse=True)

    citywide_rate = round((total_city_resolved / total_city_issues * 100), 1) if total_city_issues > 0 else 0.0

    context = {
        'ward_metrics': ward_metrics,
        'citywide_total': total_city_issues,
        'citywide_resolved': total_city_resolved,
        'citywide_rate': citywide_rate,
    }
    return render(request, 'issues/accountability_board.html', context)


import re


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


def authority_leaderboard_view(request):
    """
    Dedicated Leaderboard for Municipal Authority Members.
    Ranks authority officials and ward councillors by Credit Score, upvoted issues solved,
    and public support so officials are motivated to resolve citizen problems quickly.
    """
    officials = CustomUser.objects.filter(role='OFFICIAL').select_related('assigned_ward', 'assigned_department').order_by('-credit_score')
    authority_leaders = []

    for off in officials:
        solved_qs = Issue.objects.filter(Q(resolved_by=off) | Q(ward=off.assigned_ward, status='Resolved')).distinct()
        solved_count = solved_qs.count()
        upvotes_honored = sum(i.upvotes_count for i in solved_qs)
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

        authority_leaders.append({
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
        })

    # Also include Ward Councillors from Wards not yet represented by an official user account
    existing_wards = {off.assigned_ward_id for off in officials if off.assigned_ward_id}
    for w in Ward.objects.exclude(id__in=existing_wards):
        solved_qs = w.issues.filter(status='Resolved')
        solved_count = solved_qs.count()
        upvotes_honored = sum(i.upvotes_count for i in solved_qs)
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

        authority_leaders.append({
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
        })

    authority_leaders.sort(key=lambda x: x['credit_score'], reverse=True)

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
    citizen_users = (
        CustomUser.objects.filter(role='CITIZEN')
        .select_related('assigned_ward')
        .prefetch_related('reported_issues__ward')
        .order_by('-credit_score')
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

        citizen_leaders.append({
            'name': full_name,
            'username': cit.username,
            'initials': _compute_initials(full_name),
            'has_custom_avatar': bool(cit.profile_picture),
            'role_label': _('Verified Community Reporter') if (cit.is_verified or reports_count > 0) else _('Community Citizen'),
            'ward_label': _format_ward_jurisdiction(first_ward, _('Faridpur Pourashava')),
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
        })

    # Include guest citizen reporters from Issue records without a linked account
    guest_issues = Issue.objects.filter(reporter__isnull=True).select_related('ward')
    guest_buckets = {}
    for issue in guest_issues:
        r_name = (issue.reporter_name or '').strip()
        if not r_name or r_name.lower() in seen_names or r_name == 'Anonymous Citizen':
            continue
        key = r_name.lower()
        bucket = guest_buckets.setdefault(key, {
            'name': r_name,
            'ward': issue.ward,
            'count': 0,
            'upvotes': 0,
            'resolved': 0,
        })
        bucket['count'] += 1
        bucket['upvotes'] += issue.upvotes_count
        if issue.status == 'Resolved':
            bucket['resolved'] += 1
        if not bucket['ward'] and issue.ward:
            bucket['ward'] = issue.ward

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

        citizen_leaders.append({
            'name': r_name,
            'username': None,
            'initials': _compute_initials(r_name),
            'has_custom_avatar': False,
            'role_label': _('Phone-Verified Reporter'),
            'ward_label': _format_ward_jurisdiction(ward_obj, _('Faridpur Pourashava')),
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
        })

    citizen_leaders.sort(key=lambda x: x['credit_score'], reverse=True)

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

    selected_ward_id = request.GET.get('ward', 'all')
    status_filter = request.GET.get('status', 'all')

    issues = Issue.objects.select_related('ward', 'department').all()

    if selected_ward_id != 'all':
        issues = issues.filter(ward_id=selected_ward_id)
    elif request.user.is_authenticated and request.user.assigned_ward:
        # Default to official's ward
        issues = issues.filter(ward=request.user.assigned_ward)
        selected_ward_id = str(request.user.assigned_ward.id)

    if status_filter != 'all':
        issues = issues.filter(status=status_filter)

    wards = Ward.objects.all().order_by('ward_number')
    departments = Department.objects.all()

    context = {
        'issues': issues,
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

    issue = get_object_or_404(Issue, id=issue_id)

    if not user.is_superuser:
        in_ward = bool(user.assigned_ward_id and issue.ward_id == user.assigned_ward_id)
        in_dept = bool(user.assigned_department_id and issue.department_id == user.assigned_department_id)
        if not (in_ward or in_dept):
            return HttpResponseForbidden("You do not have jurisdiction over this issue's ward or department.")

    form = MunicipalTriageForm(request.POST, request.FILES)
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

        messages.success(request, _("Issue #%(id)s updated to '%(status)s' successfully.") % {'id': issue.id, 'status': new_status})

        next_url = request.POST.get('next') or request.META.get('HTTP_REFERER')
        if next_url and url_has_allowed_host_and_scheme(
            url=next_url,
            allowed_hosts={request.get_host()},
            require_https=request.is_secure(),
        ):
            return redirect(next_url)
        return redirect('issue_detail', issue_id=issue.id)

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
        clean_id = normalize_identifier(raw_identifier)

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
                user.save()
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


@login_required(login_url='login')
def profile_view(request, username=None):
    """
    Card-based user profile page.
    Displays profile photo, verification badges, masked NID status,
    jurisdiction info (for officials), civic contribution statistics, and recent activity.
    """
    if username and username != request.user.username:
        profile_user = get_object_or_404(
            CustomUser.objects.select_related('assigned_ward', 'assigned_department'),
            username=username
        )
        is_owner = False
    else:
        profile_user = request.user
        is_owner = True

    if request.method == 'POST' and is_owner:
        form = UserProfileUpdateForm(request.POST, request.FILES, instance=profile_user)
        if form.is_valid():
            form.save()
            messages.success(request, "Profile details and image updated successfully!")
            return redirect('profile')
    else:
        form = UserProfileUpdateForm(instance=profile_user)

    reported_issues = profile_user.reported_issues.select_related('ward', 'department').all().order_by('-created_at')
    upvoted_issues = Issue.objects.filter(upvotes__user=profile_user).select_related('ward').distinct()

    stats = {
        'total_reported': reported_issues.count(),
        'resolved_count': reported_issues.filter(status='Resolved').count(),
        'in_progress_count': reported_issues.filter(status='In Progress').count(),
        'upvotes_given': upvoted_issues.count(),
    }

    context = {
        'profile_user': profile_user,
        'is_owner': is_owner,
        'form': form,
        'reported_issues': reported_issues[:8],
        'stats': stats,
    }
    return render(request, 'issues/profile.html', context)



def reverse_geocode_api(request):
    """
    High-Speed Free Reverse Geocoding API (OpenStreetMap Nominatim proxy)
    Resolves decimal latitude and longitude into human-readable Bangladesh street address & ward.
    """
    import requests
    lat = request.GET.get('lat')
    lng = request.GET.get('lng')

    if not lat or not lng:
        return JsonResponse({'status': 'error', 'message': 'Latitude and longitude parameters required'}, status=400)

    try:
        url = f"https://nominatim.openstreetmap.org/reverse?format=json&lat={lat}&lon={lng}&zoom=18&addressdetails=1"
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

            return JsonResponse({
                'status': 'success',
                'clean_address': clean_addr,
                'full_address': full_addr,
                'details': details
            })
    except Exception as e:
        pass

    return JsonResponse({
        'status': 'fallback',
        'clean_address': f"Location Pin ({float(lat):.4f}, {float(lng):.4f})"
    })


def ip_locate_api(request):
    """
    Automatic Network IP Geolocation Fallback
    Provides seamless location estimation when browser GPS permission is denied or device lacks GPS chip.
    """
    import requests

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


