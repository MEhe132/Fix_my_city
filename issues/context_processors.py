from django.db.models import Q
from .models import IssueNotification
from .otp_service import normalize_identifier


def get_notification_recipient_filter(request):
    """
    Builds a Q filter matching notifications for the current authenticated user,
    OTP-verified guest reporter phone, or voter session. Returns None if anonymous with no session.
    """
    clauses = []
    if request.user.is_authenticated:
        clauses.append(Q(recipient_user=request.user))

    session_key = request.session.session_key
    if session_key:
        clauses.append(Q(recipient_user__isnull=True, recipient_contact=f"session:{session_key}"))
        raw_phone = request.session.get('verified_reporter_phone', '')
        if raw_phone:
            norm_phone = normalize_identifier(raw_phone)
            if norm_phone:
                clauses.append(Q(recipient_user__isnull=True, recipient_contact=f"phone:{norm_phone}"))

    if not clauses:
        return None

    combined = clauses[0]
    for extra in clauses[1:]:
        combined |= extra
    return combined


def civic_notifications(request):
    """Exposes unread issue notifications (such as solved-problem alerts) to all templates."""
    q_filter = get_notification_recipient_filter(request)
    if q_filter is None:
        return {
            'unread_issue_notifications': [],
            'unread_notifications_count': 0,
            'solved_notifications_count': 0,
        }

    notif_read_id = request.GET.get('notif_read', '')
    if notif_read_id.isdigit():
        IssueNotification.objects.filter(q_filter, pk=int(notif_read_id), is_read=False).update(is_read=True)

    unread = list(
        IssueNotification.objects.filter(q_filter, is_read=False)
        .select_related('issue', 'issue__ward')
        .order_by('-created_at')[:10]
    )
    solved_count = sum(1 for n in unread if n.new_status == 'Resolved')

    return {
        'unread_issue_notifications': unread,
        'unread_notifications_count': len(unread),
        'solved_notifications_count': solved_count,
    }
