"""
Fix My City - Views & API Controllers
Provides citizen reporting, AI image verification pipeline, 1-click social campaigns,
formal PDF petitions, municipal authority dashboard, and public ward accountability board.
"""

from datetime import timedelta
from django.shortcuts import render, redirect, get_object_or_404
from django.http import JsonResponse, HttpResponse
from django.db.models import Q, Count, Avg, Sum, F
from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.utils import timezone
from .models import Issue, Ward, Department, Upvote, StatusHistory, CustomUser, OTPRecord, hash_nid
from .forms import (
    IssueForm, MunicipalTriageForm, CitizenRegistrationForm,
    OfficialRegistrationForm, LoginForm, OTPVerifyForm, UserProfileUpdateForm
)
from .otp_service import send_verification_otp, verify_otp_code, normalize_identifier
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
    ('Pothole', 'Road', 'Potholes & broken roads', 'road.jpg'),
    ('Bridge', 'Bridge', 'Bridges & culverts', 'bridge.jpg'),
    ('Streetlight', 'Streetlight', 'Lights & electrical', 'streetlight.jpg'),
    ('Water Leak', 'Water Supply', 'Pipe leaks & supply', 'water.jpg'),
    ('Sanitation', 'Waste', 'Garbage & sanitation', 'waste.jpg'),
    ('Waterlogging', 'Drainage', 'Waterlogging & drains', 'drainage.jpg'),
    ('Footpath', 'Footpath', 'Sidewalks & manholes', 'footpath.jpg'),
    ('Other', 'Other', 'Other civic issues', 'other.jpg'),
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
            stat_label = 'Issues Resolved'
        else:
            count = u.reported_issues.count()
            stat_label = 'Issues Reported'
        upvotes = u.reported_issues.aggregate(s=Sum('upvotes_count'))['s'] or 0
        result.append({
            'name': u.get_full_name() or u.username,
            'username': u.username,
            'role': u.role,
            'designation': u.designation or ('Municipal Official' if u.role == 'OFFICIAL' else 'Community Reporter'),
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


def create_issue_view(request):
    """
    Processes Photo Upload, AI/EXIF Combine Verification, and Issue Submission.
    """
    if request.method == 'POST':
        form = IssueForm(request.POST, request.FILES)
        photo_file = request.FILES.get('photo')

        if form.is_valid():
            issue = form.save(commit=False)

            # Link logged-in reporter if authenticated
            if request.user.is_authenticated:
                issue.reporter = request.user
                if not issue.reporter_name or issue.reporter_name == 'Anonymous Citizen':
                    issue.reporter_name = request.user.get_full_name() or request.user.username

            # 1. Combine AI Verification & Hardware EXIF Pipeline
            if photo_file:
                verification = verify_civic_image(photo_file)

                # Rejection if flagged as AI or digital art
                if not verification['is_genuine']:
                    error_msg = verification.get(
                        'alert_message',
                        "⚠️ Image detected as AI-generated or digital art. Please upload a genuine on-site photograph."
                    )
                    if request.headers.get('x-requested-with') == 'XMLHttpRequest':
                        return JsonResponse({'status': 'error', 'ai_flagged': True, 'message': error_msg}, status=400)
                    messages.error(request, error_msg)
                    return redirect('index')

                # Store verification results
                issue.verification_status = verification['verification_status']
                issue.ai_confidence_score = verification['confidence_score']
                issue.camera_make = verification['camera_make']
                issue.camera_model = verification['camera_model']
                issue.exif_timestamp = verification['exif_timestamp']

                # Automatically adopt EXIF GPS if not manually dragged on map
                if verification['lat'] and verification['lng'] and (not issue.latitude or issue.latitude == 23.8103):
                    issue.latitude = verification['lat']
                    issue.longitude = verification['lng']

            # Dhaka center default fallback
            if not issue.latitude or not issue.longitude:
                issue.latitude = 23.8103
                issue.longitude = 90.4125

            issue.save()

            # Award Citizen Credit Score for reporting and calling the authority
            if request.user.is_authenticated:
                request.user.credit_score = (request.user.credit_score or 100) + 35
                if not request.user.authority_prize_title:
                    ward_tag = issue.ward.ward_number if issue.ward else "Municipal"
                    request.user.authority_prize_title = f"Prized by {ward_tag} Authority • Active Civic Reporter"
                request.user.save(update_fields=['credit_score', 'authority_prize_title'])

            # Record initial status log
            StatusHistory.objects.create(
                issue=issue,
                changed_by=request.user if request.user.is_authenticated else None,
                old_status='Created',
                new_status=issue.status,
                comment=f"Report logged by {issue.reporter_name}. Verification: {issue.verification_status}."
            )

            if request.headers.get('x-requested-with') == 'XMLHttpRequest':
                return JsonResponse({'status': 'success', 'issue_id': issue.id, 'redirect_url': f'/issues/{issue.id}/'})

            messages.success(request, f"Issue #{issue.id} registered successfully with {issue.verification_status}!")
            return redirect('issue_detail', issue_id=issue.id)
        else:
            if request.headers.get('x-requested-with') == 'XMLHttpRequest':
                errors = form.errors.as_json()
                return JsonResponse({'status': 'error', 'errors': errors}, status=400)
            messages.error(request, "Please check the form inputs.")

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


def upvote_issue_api(request, issue_id):
    """
    AJAX Upvote endpoint with session de-duplication and Priority Threshold alert.
    """
    if request.method == 'POST':
        issue = get_object_or_404(Issue, id=issue_id)
        
        # Ensure session exists
        if not request.session.session_key:
            request.session.save()
        session_key = request.session.session_key

        user = request.user if request.user.is_authenticated else None

        # Check existing upvote
        already_voted = False
        if user:
            already_voted = Upvote.objects.filter(issue=issue, user=user).exists()
        else:
            already_voted = Upvote.objects.filter(issue=issue, session_key=session_key).exists()

        if already_voted:
            return JsonResponse({
                'status': 'already_voted',
                'message': 'You have already upvoted this civic issue.',
                'upvotes': issue.upvotes_count
            })

        Upvote.objects.create(
            issue=issue,
            user=user,
            session_key=session_key
        )

        issue.upvotes_count = F('upvotes_count') + 1
        issue.save()
        issue.refresh_from_db()

        # Reward reporter's Citizen Credit Score when community supports their report
        if issue.reporter:
            issue.reporter.credit_score = (issue.reporter.credit_score or 100) + 5
            if issue.upvotes_count >= 10 and not issue.reporter.authority_prize_title:
                ward_tag = issue.ward.ward_number if issue.ward else "Municipal"
                issue.reporter.authority_prize_title = f"Prized by {ward_tag} Authority • Civic Hero Award"
            issue.reporter.save(update_fields=['credit_score', 'authority_prize_title'])

        # Check threshold (10+ upvotes triggers civic escalation)
        notified = False
        if issue.upvotes_count >= 10 and not issue.threshold_notified:
            issue.threshold_notified = True
            if issue.status == 'Pending Verification':
                issue.status = 'Under Review'
            issue.save()
            send_council_threshold_email(issue)
            notified = True

        return JsonResponse({
            'status': 'success',
            'upvotes': issue.upvotes_count,
            'is_escalated': issue.is_escalated,
            'threshold_notified': notified,
            'message': 'Upvote recorded!'
        })

    return JsonResponse({'status': 'error', 'message': 'Invalid HTTP method'}, status=400)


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

        authority_leaders.append({
            'name': off.get_full_name() or off.username,
            'username': off.username,
            'designation': off.designation or 'Municipal Executive Engineer',
            'ward_label': f"{off.assigned_ward.ward_number} — {off.assigned_ward.name}" if off.assigned_ward else 'Dhaka City Corporation',
            'city_corp': off.assigned_ward.city_corporation if off.assigned_ward else 'DNCC / DSCC',
            'department': off.assigned_department.name if off.assigned_department else 'Civil Infrastructure & Roads',
            'solved_count': solved_count,
            'upvotes_honored': upvotes_honored,
            'credit_score': computed_credit,
            'badge': off.authority_prize_title or 'Public Support Star • Active Authority',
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
        name_slug = w.councillor_name.replace(' ', '+')
        authority_leaders.append({
            'name': w.councillor_name,
            'username': None,
            'designation': f"Honorable Ward Councillor ({w.ward_number})",
            'ward_label': f"{w.ward_number} — {w.name}",
            'city_corp': w.city_corporation,
            'department': 'Municipal Ward Council Office',
            'solved_count': solved_count,
            'upvotes_honored': upvotes_honored,
            'credit_score': computed_credit,
            'badge': 'Public Support Verified • Ward Authority' if solved_count > 0 else 'Active Ward Jurisdiction',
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
    citizen_users = CustomUser.objects.filter(role='CITIZEN').order_by('-credit_score')
    citizen_leaders = []
    seen_names = set()

    for cit in citizen_users:
        full_name = cit.get_full_name() or cit.username
        seen_names.add(full_name.lower())
        reports_qs = Issue.objects.filter(Q(reporter=cit) | Q(reporter_name__iexact=full_name)).select_related('ward')
        reports_count = reports_qs.count()
        upvotes_mobilized = sum(i.upvotes_count for i in reports_qs)
        resolved_reports = reports_qs.filter(status='Resolved').count()
        first_ward = reports_qs.first().ward if reports_qs.exists() else None
        computed_credit = max(cit.credit_score, 150 + reports_count * 40 + upvotes_mobilized * 6)

        prize = cit.authority_prize_title
        if not prize:
            ward_num = first_ward.ward_number if first_ward else "Ward 19"
            prize = f"🏆 Prized by {ward_num} Authority • Civic Hero Medallion" if upvotes_mobilized >= 10 else f"🎖️ {ward_num} Civic Watch Recognition"

        citizen_leaders.append({
            'name': full_name,
            'username': cit.username,
            'ward_label': f"{first_ward.ward_number} ({first_ward.name})" if first_ward else "Dhaka Metropolitan Citizen",
            'reports_count': max(reports_count, 1),
            'upvotes_mobilized': upvotes_mobilized,
            'resolved_reports': resolved_reports,
            'credit_score': computed_credit,
            'prize_badge': prize,
            'avatar_url': cit.avatar_url,
            'is_promo_featured': upvotes_mobilized >= 10,
        })

    # Include citizen reporters from Issue records who reported issues
    for issue in Issue.objects.select_related('ward').all():
        r_name = (issue.reporter_name or '').strip()
        if not r_name or r_name.lower() in seen_names or r_name == 'Anonymous Citizen':
            continue
        seen_names.add(r_name.lower())
        r_issues = Issue.objects.filter(reporter_name__iexact=r_name)
        r_count = r_issues.count()
        r_upvotes = sum(i.upvotes_count for i in r_issues)
        r_resolved = r_issues.filter(status='Resolved').count()
        computed_credit = 140 + r_count * 40 + r_upvotes * 6
        ward_num = issue.ward.ward_number if issue.ward else "Local Ward"
        prize = f"🏆 Prized by {ward_num} Authority • Civic Sentinel Prize" if r_upvotes >= 15 else f"🎖️ {ward_num} Authority Commendation"
        name_slug = r_name.replace(' ', '+')

        citizen_leaders.append({
            'name': r_name,
            'username': None,
            'ward_label': f"{issue.ward.ward_number} ({issue.ward.name})" if issue.ward else "Dhaka Municipal Ward",
            'reports_count': r_count,
            'upvotes_mobilized': r_upvotes,
            'resolved_reports': r_resolved,
            'credit_score': computed_credit,
            'prize_badge': prize,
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



def update_issue_status_view(request, issue_id):
    """
    Processes official triage actions: changing status, resolution proof photo, remarks.
    """
    issue = get_object_or_404(Issue, id=issue_id)

    if request.method == 'POST':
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
            if new_status == 'Resolved' and request.user.is_authenticated:
                issue.resolved_by = request.user
                # Award Authority Credit Score for solving upvoted community problems
                bonus_points = 60 + (issue.upvotes_count * 4)
                request.user.credit_score = (request.user.credit_score or 100) + bonus_points
                if not request.user.authority_prize_title:
                    request.user.authority_prize_title = "Public Support Star • Rapid Problem Solver"
                request.user.save(update_fields=['credit_score', 'authority_prize_title'])

            issue.save()

            # Record audit history
            StatusHistory.objects.create(
                issue=issue,
                changed_by=request.user if request.user.is_authenticated else None,
                old_status=old_status,
                new_status=new_status,
                comment=notes or f"Status updated to {new_status} by municipal official.",
                proof_photo=proof_photo
            )

            messages.success(request, f"Issue #{issue.id} updated to '{new_status}' successfully.")
            
            next_url = request.POST.get('next') or request.META.get('HTTP_REFERER')
            if next_url:
                return redirect(next_url)
            return redirect('issue_detail', issue_id=issue.id)

    return redirect('issue_detail', issue_id=issue.id)


def quick_demo_role_switch(request, role):
    """
    Convenience view for academic project demo & grading.
    Allows testing both Citizen and Municipal Official personas instantly.
    """
    if role == 'official':
        official_user = CustomUser.objects.filter(role='OFFICIAL').first()
        if not official_user:
            ward = Ward.objects.first()
            dept = Department.objects.first()
            official_user = CustomUser.objects.create_user(
                username='ward19_official',
                email='official19@dncc.gov.bd',
                password='password123',
                role='OFFICIAL',
                assigned_ward=ward,
                assigned_department=dept,
                designation='Assistant Executive Engineer'
            )
        login(request, official_user)
        messages.info(request, f"Logged in as Municipal Authority: {official_user.username}")
        return redirect('authority_dashboard')
    elif role == 'citizen':
        citizen_user = CustomUser.objects.filter(role='CITIZEN').first()
        if not citizen_user:
            citizen_user = CustomUser.objects.create_user(
                username='citizen_arif',
                email='arif@gmail.com',
                password='password123',
                role='CITIZEN'
            )
        login(request, citizen_user)
        messages.info(request, f"Logged in as Citizen: {citizen_user.username}")
        return redirect('index')
    else:
        logout(request)
        messages.info(request, "Logged out to Anonymous Citizen mode.")
        return redirect('index')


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
            user_match = CustomUser.objects.filter(
                Q(username__iexact=raw_identifier) |
                Q(email__iexact=clean_id) |
                Q(phone_number__icontains=clean_id)
            ).first()

            if user_match:
                user = authenticate(request, username=user_match.username, password=password)
                if user is not None:
                    if role == 'OFFICIAL' and not user.is_official():
                        messages.error(request, "This account does not have municipal authority clearance. Please sign in as Citizen.")
                        return render(request, 'auth/login.html', {'form': form, 'active_role': role, 'auth_type': auth_type})
                    login(request, user)
                    messages.success(request, f"Welcome back, {user.first_name or user.username}!")
                    if user.is_official():
                        return redirect('authority_dashboard')
                    return redirect('index')

            messages.error(request, "Invalid credentials. Please verify your Gmail/phone/username and password.")
            return render(request, 'auth/login.html', {'form': form, 'active_role': role, 'auth_type': auth_type})

        # 2. Fast OTP-based authentication (Gmail / SMS)
        elif auth_type == 'otp':
            user_match = CustomUser.objects.filter(
                Q(email__iexact=clean_id) |
                Q(phone_number__icontains=clean_id) |
                Q(username__iexact=raw_identifier)
            ).first()

            if not user_match:
                messages.error(request, f"No registered account found matching '{raw_identifier}'. Please create an account first.")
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

    context = {
        'form': form,
        'active_role': default_role,
        'auth_type': 'password',
    }
    return render(request, 'auth/login.html', context)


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
                nid_hash=cd.get('nid_hash', ''),
                is_verified=False
            )

            # Determine OTP dispatch destination (Email preferred, else Phone)
            dest = cd.get('email') or cd.get('phone_number')
            res = send_verification_otp(dest, purpose='signup_citizen', full_name=cd['full_name'])

            request.session['pending_user_id'] = user.id
            request.session['pending_identifier'] = dest
            request.session['pending_purpose'] = 'signup_citizen'

            messages.success(request, f"Account registered! {res['message']}")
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

            res = send_verification_otp(cd['email'], purpose='signup_official', full_name=cd['full_name'])

            request.session['pending_user_id'] = user.id
            request.session['pending_identifier'] = cd['email']
            request.session['pending_purpose'] = 'signup_official'

            messages.success(request, f"Municipal Official profile registered! {res['message']}")
            return redirect('verify_otp')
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
        messages.warning(request, "No pending verification found. Please sign in or register.")
        return redirect('login')

    user = get_object_or_404(CustomUser, id=user_id)

    # In dev mode, fetch active OTP for grading convenience
    clean_id = normalize_identifier(identifier)
    latest_otp = OTPRecord.objects.filter(identifier=clean_id, purpose=purpose, is_verified=False).first()
    dev_code = latest_otp.otp_code if (latest_otp and not latest_otp.is_expired()) else None

    if request.method == 'POST':
        form = OTPVerifyForm(request.POST)
        if form.is_valid():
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

                messages.success(request, f"🎉 Verification successful! Welcome {user.first_name or user.username}.")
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
            return JsonResponse({'status': 'success', 'message': res['message'], 'dev_code': res.get('dev_code')})
        return JsonResponse({'status': 'error', 'message': res['message']}, status=429 if res.get('cooldown') else 400)

    return JsonResponse({'status': 'error', 'message': 'Method not allowed'}, status=405)


def logout_view(request):
    """
    Terminates user session and redirects to civic dashboard.
    """
    logout(request)
    messages.info(request, "You have been logged out.")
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


