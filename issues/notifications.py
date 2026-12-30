import logging
from django.conf import settings
from django.core.mail import send_mail
from django.urls import reverse
from django.utils.translation import gettext as _
from .models import CustomUser, IssueFollow, IssueNotification, StatusHistory, Upvote
from .otp_service import normalize_identifier

logger = logging.getLogger(__name__)


def send_council_threshold_email(issue):
    """
    Sends a formal report email to the municipal authority once an issue reaches 10+ upvotes.
    """
    subject = f"[URGENT MUNICIPAL REPORT] {issue.title} - Priority Upvote Threshold Reached"

    message = f"""
    OFFICIAL CIVIC ISSUE DISPATCH REPORT
    ==================================================
    Issue ID       : #{issue.id}
    Title          : {issue.title}
    Category       : {issue.category}
    Severity       : {issue.severity}
    Community Votes: {issue.upvotes_count} Upvotes (Threshold: 10)
    Location Pin   : Lat {issue.latitude}, Lng {issue.longitude}
    Address        : {issue.address}
    Date Reported  : {issue.created_at.strftime('%Y-%m-%d %H:%M:%S UTC')}
    ==================================================

    Description:
    {issue.description}

    Status Notice:
    This civic infrastructure issue has been validated and prioritized by the local community.
    It has automatically crossed the upvote threshold and requires formal inspection and repair scheduling.
    """

    recipient_list = [settings.COUNCIL_CONTACT_EMAIL]

    try:
        send_mail(
            subject=subject,
            message=message,
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=recipient_list,
            fail_silently=False,
        )
        logger.info("Dispatched council notification email for Issue #%s", issue.id)
        return True
    except Exception as exc:
        logger.error("Failed to dispatch email notification: %s", exc)
        return False


def notify_issue_resolved(issue, resolved_by=None, old_status='', request=None):
    """
    Notifies everyone connected to an issue when an official resolves it with proof:
    - Registered citizen reporter & phone-OTP guest reporter
    - Citizens & guest sessions who voted on the issue
    - Issue followers
    - Other ward/triage officials connected to the issue
    """
    user_ids = set()
    contact_tokens = set()
    email_recipients = set()

    # 1. Reporter (registered user or phone-verified guest)
    if issue.reporter_id:
        user_ids.add(issue.reporter_id)
    if issue.reporter_phone:
        norm_phone = normalize_identifier(issue.reporter_phone)
        if norm_phone and not issue.reporter_id:
            contact_tokens.add(f"phone:{norm_phone}")

    # 2. Voters (registered users & guest sessions)
    for voter_uid, sess_key in Upvote.objects.filter(issue=issue).values_list('user_id', 'session_key'):
        if voter_uid:
            user_ids.add(voter_uid)
        elif sess_key:
            contact_tokens.add(f"session:{sess_key}")

    # 3. Followers
    for f_uid, f_phone, f_email in IssueFollow.objects.filter(issue=issue).values_list('user_id', 'phone_number', 'email'):
        if f_uid:
            user_ids.add(f_uid)
        else:
            if f_phone:
                norm_fp = normalize_identifier(f_phone)
                if norm_fp:
                    contact_tokens.add(f"phone:{norm_fp}")
            if f_email and '@' in f_email:
                clean_em = f_email.strip().lower()
                contact_tokens.add(f"email:{clean_em}")
                email_recipients.add(clean_em)

    # 4. Other officials connected to this issue's triage log or ward (excluding the resolving actor)
    actor_id = getattr(resolved_by, 'id', None)
    for log_uid in StatusHistory.objects.filter(issue=issue, changed_by__isnull=False).values_list('changed_by_id', flat=True):
        if log_uid and log_uid != actor_id:
            user_ids.add(log_uid)

    if issue.ward_id:
        for off_uid in CustomUser.objects.filter(
            role='OFFICIAL', is_official_approved=True, assigned_ward_id=issue.ward_id, is_active=True
        ).values_list('id', flat=True):
            if off_uid != actor_id:
                user_ids.add(off_uid)

    ward_label = issue.ward.ward_number if issue.ward else "Faridpur"
    alert_msg = _(
        "Solved Problem Alert: Issue #%(id)s (%(title)s) in %(ward)s has been resolved with official photographic proof."
    ) % {
        'id': issue.id,
        'title': issue.title,
        'ward': ward_label,
    }

    notifications_to_create = []
    if user_ids:
        connected_users = list(CustomUser.objects.filter(id__in=user_ids, is_active=True).only('id', 'email'))
        for u in connected_users:
            notifications_to_create.append(
                IssueNotification(
                    issue=issue,
                    recipient_user=u,
                    recipient_contact='',
                    old_status=old_status or 'In Progress',
                    new_status='Resolved',
                    message=alert_msg,
                    is_read=False,
                )
            )
            if u.email and '@' in u.email:
                email_recipients.add(u.email.strip().lower())

    for token in sorted(contact_tokens):
        notifications_to_create.append(
            IssueNotification(
                issue=issue,
                recipient_user=None,
                recipient_contact=token[:160],
                old_status=old_status or 'In Progress',
                new_status='Resolved',
                message=alert_msg,
                is_read=False,
            )
        )

    if notifications_to_create:
        IssueNotification.objects.bulk_create(notifications_to_create)

    # Send non-blocking email alert when SMTP is configured
    if email_recipients and getattr(settings, 'EMAIL_SMTP_CONFIGURED', False):
        rel_url = reverse('issue_detail', args=[issue.id])
        issue_url = request.build_absolute_uri(rel_url) if request is not None else rel_url
        subject = f"[Solved] Issue #{issue.id}: {issue.title} — Fix My City Faridpur"
        body = (
            f"{alert_msg}\n\n"
            f"Resolution Notes: {issue.resolution_notes or 'Repair completed and verified with proof photo.'}\n"
            f"View before & after proof: {issue_url}\n"
        )
        try:
            send_mail(
                subject=subject,
                message=body,
                from_email=settings.DEFAULT_FROM_EMAIL,
                recipient_list=sorted(email_recipients),
                fail_silently=True,
            )
        except Exception as exc:
            logger.warning("Email alert skipped for solved Issue #%s: %s", issue.id, exc)

    return len(notifications_to_create)
