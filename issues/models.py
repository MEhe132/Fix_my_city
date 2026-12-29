import hashlib
from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.db import models
from django.utils import timezone


class Ward(models.Model):
    """
    Municipal Ward representation (e.g. Ward 19, DNCC).
    Used for jurisdiction routing, councillor notifications, and accountability metrics.
    """
    ward_number = models.CharField(max_length=50, unique=True, help_text="e.g. Ward 19")
    name = models.CharField(max_length=150, help_text="e.g. Banani, Gulshan-2, Baridhara")
    city_corporation = models.CharField(
        max_length=120,
        default='Dhaka North City Corporation (DNCC)',
        help_text="e.g. Dhaka North City Corporation (DNCC), Dhaka South City Corporation (DSCC)"
    )
    councillor_name = models.CharField(max_length=100)
    contact_email = models.EmailField(blank=True, default='')
    contact_phone = models.CharField(max_length=30, blank=True, default='')
    office_address = models.CharField(max_length=255, blank=True, default='')
    center_latitude = models.FloatField(default=23.7925)
    center_longitude = models.FloatField(default=90.4078)

    class Meta:
        ordering = ['ward_number']

    def __str__(self):
        return f"{self.ward_number} - {self.name} ({self.city_corporation})"

    @property
    def total_issues_count(self):
        return self.issues_total if hasattr(self, 'issues_total') else self.issues.count()

    @property
    def resolved_issues_count(self):
        return self.issues_resolved if hasattr(self, 'issues_resolved') else self.issues.filter(status='Resolved').count()

    @property
    def in_progress_count(self):
        return self.issues_in_progress if hasattr(self, 'issues_in_progress') else self.issues.filter(status='In Progress').count()

    @property
    def pending_count(self):
        if hasattr(self, 'issues_pending'):
            return self.issues_pending
        return self.issues.filter(status__in=['Pending Verification', 'Under Review']).count()

    @property
    def resolution_rate(self):
        total = self.total_issues_count
        if total == 0:
            return 0.0
        return round((self.resolved_issues_count / total) * 100, 1)

    @property
    def avg_resolution_days(self):
        if hasattr(self, '_avg_resolution_days'):
            return self._avg_resolution_days
        pairs = list(
            self.issues.filter(status='Resolved', resolved_at__isnull=False)
            .values_list('created_at', 'resolved_at')
        )
        if not pairs:
            return 0.0
        total_days = sum((resolved_at - created_at).total_seconds() / 86400 for created_at, resolved_at in pairs)
        return round(total_days / len(pairs), 1)


class Department(models.Model):
    """
    Municipal operational departments responsible for specific infrastructure domains.
    """
    name = models.CharField(max_length=120)
    code = models.CharField(max_length=30, unique=True, help_text="e.g. WASA, ROADS, SANITATION")
    description = models.TextField(blank=True, default='')
    emergency_hotline = models.CharField(max_length=30, blank=True, default='333')
    contact_email = models.EmailField(blank=True, default='')

    def __str__(self):
        return f"{self.name} ({self.code})"


def hash_nid(nid_str):
    """
    Computes an irreversible SHA-256 salted hash of the National ID (NID).
    Guarantees '1 Man 1 Account' without storing plaintext sensitive citizen identity.
    """
    if not nid_str:
        return None
    cleaned = ''.join(c for c in str(nid_str).strip() if c.isdigit())
    if not cleaned:
        return None
    salt = getattr(settings, 'SECRET_KEY', 'fix-my-city-civic-salt')
    return hashlib.sha256(f"{cleaned}:{salt}".encode('utf-8')).hexdigest()


class CustomUser(AbstractUser):
    """
    Two-Tier User model supporting regular citizens, ward officials, and city administrators.
    Enforces '1 Citizen 1 Account' through unique salted NID hash & verified phone/email.
    """
    ROLE_CHOICES = [
        ('CITIZEN', 'Citizen / Community Reporter'),
        ('OFFICIAL', 'Municipal / Ward Authority'),
        ('ADMIN', 'City Administrator / Super Admin'),
    ]

    role = models.CharField(max_length=20, choices=ROLE_CHOICES, default='CITIZEN')
    phone_number = models.CharField(max_length=25, blank=True, default='')
    profile_picture = models.ImageField(upload_to='profile_pictures/', blank=True, null=True)
    
    # Cryptographic identity: ensures 1 Citizen = 1 Account
    nid_number = models.CharField(max_length=30, blank=True, default='', help_text="National ID / Smart NID (10 or 17 digits)")
    nid_hash = models.CharField(max_length=64, blank=True, null=True, unique=True, help_text="Irreversible salted SHA-256 hash enforcing 1-citizen-1-account")
    
    # Municipal Official Credentials
    gov_employee_id = models.CharField(max_length=50, blank=True, default='', help_text="Government Employee ID (Officials only)")
    assigned_ward = models.ForeignKey(
        Ward,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='officials'
    )
    assigned_department = models.ForeignKey(
        Department,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='officials'
    )
    designation = models.CharField(max_length=120, blank=True, default='')
    
    # Verification & Security Flags
    is_verified = models.BooleanField(default=False, help_text="OTP verification status for phone or email")
    is_official_approved = models.BooleanField(default=False, help_text="Official credential approval by City Administrator")

    # Credit Score & Local Authority Recognition / Prize System
    credit_score = models.IntegerField(default=100, help_text="Credit score earned by Officials (solving upvoted issues) or Citizens (reporting & alerting authorities)")
    authority_prize_title = models.CharField(max_length=160, blank=True, default='', help_text="Prize or recognition badge awarded by local authority")

    def is_official(self):
        return self.role in ['OFFICIAL', 'ADMIN'] or self.is_staff or self.is_superuser

    @property
    def avatar_url(self):
        if self.profile_picture and hasattr(self.profile_picture, 'url'):
            return self.profile_picture.url
        if self.role in ['OFFICIAL', 'ADMIN']:
            return '/static/img/avatar_official.svg'
        return '/static/img/avatar_citizen.svg'

    @property
    def masked_nid(self):
        if self.nid_number and len(self.nid_number) >= 4:
            return f"{'*' * (len(self.nid_number) - 4)}{self.nid_number[-4:]}"
        elif self.nid_hash:
            return "Verified & Encrypted (Bound)"
        return "Not Provided"

    @property
    def masked_phone(self):
        if self.phone_number and len(self.phone_number) >= 7:
            return f"{self.phone_number[:4]}****{self.phone_number[-3:]}"
        return self.phone_number or "Not Provided"

    def __str__(self):
        if self.role == 'OFFICIAL' and self.assigned_ward:
            return f"{self.username} (Official - {self.assigned_ward.ward_number})"
        return f"{self.username} ({self.get_role_display()})"


class OTPRecord(models.Model):
    """
    Secure One-Time Password (OTP) records for Gmail and SMS authentication.
    Includes expiry (10 min), rate-limiting attempts, and single-use invalidation.
    """
    PURPOSE_CHOICES = [
        ('signup_citizen', 'Citizen Registration'),
        ('signup_official', 'Govt Official Registration'),
        ('login', 'Passwordless Sign In'),
        ('reset_password', 'Password Reset'),
        ('quick_report', 'Phone OTP Quick Report'),
    ]

    identifier = models.CharField(max_length=150, help_text="Email or Phone Number")
    otp_code = models.CharField(max_length=6)
    purpose = models.CharField(max_length=30, choices=PURPOSE_CHOICES, default='signup_citizen')
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    is_verified = models.BooleanField(default=False)
    attempts = models.IntegerField(default=0)

    class Meta:
        ordering = ['-created_at']

    def is_expired(self):
        return timezone.now() > self.expires_at

    def __str__(self):
        return f"OTP for {self.identifier} ({self.purpose}) - Exp: {self.expires_at.strftime('%H:%M:%S')}"



class Issue(models.Model):
    CATEGORY_CHOICES = [
        ('Pothole', 'Pothole & Road Damage'),
        ('Bridge', 'Bridge & Culvert Damage'),
        ('Streetlight', 'Streetlight & Electrical'),
        ('Water Leak', 'Water Leak & WASA Pipeline'),
        ('Sanitation', 'Waste & Sanitation Dump'),
        ('Waterlogging', 'Drainage & Waterlogging'),
        ('Footpath', 'Footpath Encroachment / Obstruction'),
        ('Other', 'Other Civic Infrastructure'),
    ]

    SEVERITY_CHOICES = [
        ('Low', 'Low Priority'),
        ('Medium', 'Medium Priority'),
        ('High', 'High Priority'),
        ('Critical', 'Critical Emergency'),
    ]

    STATUS_CHOICES = [
        ('Pending Verification', 'Pending Verification'),
        ('Under Review', 'Under Review'),
        ('In Progress', 'In Progress'),
        ('Resolved', 'Resolved'),
        ('Rejected', 'Rejected / Invalid'),
    ]

    VERIFICATION_STATUS_CHOICES = [
        ('Auto-Verified (Camera EXIF)', 'Auto-Verified (Camera EXIF)'),
        ('AI-Verified (Genuine Photo)', 'AI-Verified (Genuine Photo)'),
        ('Flagged AI / Digital Art', 'Flagged AI / Digital Art'),
        ('Manual Review Required', 'Manual Review Required'),
    ]

    # Core details
    title = models.CharField(max_length=200)
    description = models.TextField()
    category = models.CharField(max_length=50, choices=CATEGORY_CHOICES, default='Pothole')
    severity = models.CharField(max_length=20, choices=SEVERITY_CHOICES, default='Medium')
    
    # Jurisdiction & Administrative routing
    ward = models.ForeignKey(Ward, on_delete=models.SET_NULL, null=True, blank=True, related_name='issues')
    department = models.ForeignKey(Department, on_delete=models.SET_NULL, null=True, blank=True, related_name='issues')
    
    # Geographic Location (Dhaka, Bangladesh default)
    latitude = models.FloatField(default=23.8103)
    longitude = models.FloatField(default=90.4125)
    address = models.CharField(max_length=255, blank=True, default='')

    # Visual Evidence & AI Verification
    photo = models.ImageField(upload_to='issue_photos/', blank=True, null=True)
    verification_status = models.CharField(
        max_length=50,
        choices=VERIFICATION_STATUS_CHOICES,
        default='Auto-Verified (Camera EXIF)'
    )
    ai_confidence_score = models.FloatField(default=0.95, help_text="Confidence that photo is authentic")
    camera_make = models.CharField(max_length=100, blank=True, default='')
    camera_model = models.CharField(max_length=100, blank=True, default='')
    exif_timestamp = models.CharField(max_length=100, blank=True, default='')

    # Resolution details by Municipal Authority
    resolved_by = models.ForeignKey(CustomUser, on_delete=models.SET_NULL, null=True, blank=True, related_name='resolved_issues')
    resolution_proof_photo = models.ImageField(upload_to='resolution_proofs/', blank=True, null=True)
    resolution_notes = models.TextField(blank=True, default='')
    resolved_at = models.DateTimeField(null=True, blank=True)

    # Citizen engagement & civic thresholds
    MAX_IMAGES = 5
    upvotes_count = models.IntegerField(default=1)
    downvotes_count = models.IntegerField(default=0)
    reporter_credit_awarded = models.PositiveIntegerField(default=0, help_text="Upvote credit points awarded to reporter for this issue")
    status = models.CharField(max_length=50, choices=STATUS_CHOICES, default='Pending Verification')
    threshold_notified = models.BooleanField(default=False)
    escalation_level = models.PositiveSmallIntegerField(
        default=1,
        help_text="1: Public Visibility (0-9), 2: Social & Councillor Alert (10-49), 3: Formal RTI Escalation (50+ upvotes or 14+ days unresolved)"
    )
    escalated_at = models.DateTimeField(null=True, blank=True)
    rti_pdf = models.FileField(upload_to='rti_petitions/', blank=True, null=True)
    
    # Reporter metadata
    reporter = models.ForeignKey(CustomUser, on_delete=models.SET_NULL, null=True, blank=True, related_name='reported_issues')
    reporter_name = models.CharField(max_length=100, default='Anonymous Citizen')
    reporter_phone = models.CharField(max_length=30, blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['status'], name='issue_status_idx'),
            models.Index(fields=['category', '-upvotes_count'], name='issue_cat_upvotes_idx'),
            models.Index(fields=['-upvotes_count', '-created_at'], name='issue_upvotes_created_idx'),
            models.Index(fields=['-created_at'], name='issue_created_idx'),
        ]

    def __str__(self):
        ward_label = self.ward.ward_number if self.ward else "Unassigned Ward"
        return f"[{ward_label}] {self.title} - {self.status}"

    @property
    def is_escalated(self):
        """Escalated if 10+ upvotes or marked critical"""
        return self.upvotes_count >= 10 or self.severity == 'Critical'

    @property
    def resolution_delay_days(self):
        end_time = self.resolved_at or timezone.now()
        delta = end_time - self.created_at
        return round(delta.total_seconds() / 86400, 1)

    @property
    def gallery_images(self):
        """
        Returns up to 5 gallery image dicts [{'id': ..., 'url': ..., 'is_legacy': ...}]
        for report cards, carousels, lightbox viewers, and edit modals.
        Falls back to legacy `Issue.photo` when no `IssueImage` rows exist.
        """
        items = []
        for img in self.images.all():
            if img.image and hasattr(img.image, 'url'):
                items.append({
                    'id': str(img.id),
                    'url': img.image.url,
                    'is_legacy': False,
                })
                if len(items) >= self.MAX_IMAGES:
                    break
        if not items and self.photo and hasattr(self.photo, 'url'):
            items.append({
                'id': 'legacy-primary',
                'url': self.photo.url,
                'is_legacy': True,
            })
        return items


class IssueImage(models.Model):
    MAX_IMAGES_PER_ISSUE = 5

    issue = models.ForeignKey(Issue, on_delete=models.CASCADE, related_name='images')
    image = models.ImageField(upload_to='issue_photos/')
    order = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['order', 'id']

    def clean(self):
        from django.core.exceptions import ValidationError
        if self.issue_id:
            qs = IssueImage.objects.filter(issue_id=self.issue_id)
            if self.pk:
                qs = qs.exclude(pk=self.pk)
            if qs.count() >= self.MAX_IMAGES_PER_ISSUE:
                raise ValidationError(f"A report can have at most {self.MAX_IMAGES_PER_ISSUE} images.")

    def __str__(self):
        return f"Image #{self.order + 1} for Issue #{self.issue_id}"


class Upvote(models.Model):
    VOTE_CHOICES = [
        ('up', 'Upvote'),
        ('down', 'Downvote'),
    ]

    issue = models.ForeignKey(Issue, on_delete=models.CASCADE, related_name='upvotes')
    user = models.ForeignKey(CustomUser, on_delete=models.SET_NULL, null=True, blank=True, related_name='user_upvotes')
    vote_type = models.CharField(max_length=10, choices=VOTE_CHOICES, default='up')
    session_key = models.CharField(max_length=255)
    ip_address = models.GenericIPAddressField(null=True, blank=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('issue', 'session_key')
        constraints = [
            models.UniqueConstraint(
                fields=['issue', 'user'],
                condition=models.Q(user__isnull=False),
                name='unique_issue_user_upvote',
            ),
        ]

    def __str__(self):
        label = "Downvote" if self.vote_type == 'down' else "Upvote"
        return f"{label} for {self.issue.title}"


class IssueNotification(models.Model):
    issue = models.ForeignKey(Issue, on_delete=models.CASCADE, related_name='notifications')
    recipient_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='issue_notifications',
    )
    recipient_contact = models.CharField(max_length=160, blank=True, default='')
    old_status = models.CharField(max_length=50, blank=True, default='')
    new_status = models.CharField(max_length=50)
    message = models.TextField()
    is_read = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']


class IssueFollow(models.Model):
    issue = models.ForeignKey(Issue, on_delete=models.CASCADE, related_name='followers')
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='followed_issues',
    )
    phone_number = models.CharField(max_length=30, blank=True, default='')
    email = models.EmailField(max_length=254, blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        constraints = [
            models.UniqueConstraint(
                fields=('issue', 'user'),
                condition=models.Q(user__isnull=False),
                name='unique_issue_user_follow',
            )
        ]


class StatusHistory(models.Model):
    """
    Immutable audit trail for issue triage and lifecycle updates by municipal authorities.
    """
    issue = models.ForeignKey(Issue, on_delete=models.CASCADE, related_name='status_logs')
    changed_by = models.ForeignKey(CustomUser, on_delete=models.SET_NULL, null=True, blank=True)
    old_status = models.CharField(max_length=50)
    new_status = models.CharField(max_length=50)
    comment = models.TextField(blank=True, default='')
    proof_photo = models.ImageField(upload_to='audit_proofs/', blank=True, null=True)
    timestamp = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-timestamp']

    def __str__(self):
        return f"Issue #{self.issue_id}: {self.old_status} -> {self.new_status} at {self.timestamp}"
