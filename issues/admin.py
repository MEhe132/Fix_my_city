from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from .models import CustomUser, Ward, Department, Issue, IssueImage, IssueNotification, Upvote, StatusHistory


@admin.register(CustomUser)
class CustomUserAdmin(UserAdmin):
    list_display = ['username', 'email', 'role', 'is_active', 'is_verified', 'credit_score', 'assigned_ward', 'phone_number', 'is_staff']
    list_filter = ['role', 'is_active', 'is_verified', 'assigned_ward', 'is_staff']
    search_fields = ['username', 'email', 'first_name', 'phone_number', 'gov_employee_id']
    actions = ['block_users', 'unblock_users']
    fieldsets = UserAdmin.fieldsets + (
        ('Civic Role & Ward Assignment', {
            'fields': (
                'role', 'phone_number', 'is_verified', 'is_official_approved',
                'credit_score', 'authority_prize_title',
                'gov_employee_id', 'assigned_ward', 'assigned_department', 'designation',
            )
        }),
    )
    add_fieldsets = UserAdmin.add_fieldsets + (
        ('Civic Role & Ward Assignment', {'fields': ('role', 'phone_number', 'assigned_ward', 'assigned_department', 'designation')}),
    )

    @admin.action(description='Block / deactivate selected users')
    def block_users(self, request, queryset):
        updated = queryset.exclude(pk=request.user.pk).update(is_active=False)
        self.message_user(request, f"{updated} user account(s) have been blocked.")

    @admin.action(description='Unblock / reactivate selected users')
    def unblock_users(self, request, queryset):
        updated = queryset.update(is_active=True)
        self.message_user(request, f"{updated} user account(s) have been unblocked.")

    def has_delete_permission(self, request, obj=None):
        # Prevent an admin from deleting their own currently signed-in account
        if obj is not None and obj.pk == request.user.pk:
            return False
        return super().has_delete_permission(request, obj=obj)

    def delete_queryset(self, request, queryset):
        # Exclude the currently signed-in admin from bulk "Delete selected users"
        if queryset.filter(pk=request.user.pk).exists():
            self.message_user(
                request,
                "Skipped deleting your own currently signed-in Super Admin account for safety.",
                level='WARNING',
            )
            queryset = queryset.exclude(pk=request.user.pk)
        super().delete_queryset(request, queryset)


@admin.register(Ward)
class WardAdmin(admin.ModelAdmin):
    list_display = ['ward_number', 'name', 'city_corporation', 'councillor_name', 'contact_phone', 'total_issues_count', 'resolution_rate']
    search_fields = ['ward_number', 'name', 'councillor_name', 'city_corporation']
    list_filter = ['city_corporation']


@admin.register(Department)
class DepartmentAdmin(admin.ModelAdmin):
    list_display = ['name', 'code', 'emergency_hotline', 'contact_email']
    search_fields = ['name', 'code']


class IssueImageInline(admin.TabularInline):
    model = IssueImage
    extra = 1
    max_num = IssueImage.MAX_IMAGES_PER_ISSUE
    fields = ['image', 'order', 'created_at']
    readonly_fields = ['created_at']


class StatusHistoryInline(admin.TabularInline):
    model = StatusHistory
    extra = 0
    readonly_fields = ['changed_by', 'old_status', 'new_status', 'comment', 'proof_photo', 'timestamp']


@admin.register(Issue)
class IssueAdmin(admin.ModelAdmin):
    list_display = ['id', 'title', 'category', 'severity', 'ward', 'status', 'verification_status', 'upvotes_count', 'downvotes_count', 'created_at']
    list_filter = ['status', 'category', 'severity', 'ward', 'verification_status']
    search_fields = ['title', 'description', 'address', 'reporter_name']
    inlines = [IssueImageInline, StatusHistoryInline]


@admin.register(Upvote)
class UpvoteAdmin(admin.ModelAdmin):
    list_display = ['issue', 'vote_type', 'user', 'session_key', 'created_at']
    list_filter = ['vote_type', 'created_at']


@admin.register(StatusHistory)
class StatusHistoryAdmin(admin.ModelAdmin):
    list_display = ['issue', 'changed_by', 'old_status', 'new_status', 'timestamp']
    list_filter = ['old_status', 'new_status', 'timestamp']


@admin.register(IssueNotification)
class IssueNotificationAdmin(admin.ModelAdmin):
    list_display = ['issue', 'recipient_user', 'recipient_contact', 'new_status', 'is_read', 'created_at']
    list_filter = ['new_status', 'is_read', 'created_at']
    search_fields = ['issue__title', 'recipient_user__username', 'recipient_contact', 'message']
