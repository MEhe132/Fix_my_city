from django.urls import path
from . import views

urlpatterns = [
    # Citizen Interface
    path('', views.index_view, name='index'),
    path('category/<str:category_key>/', views.category_issues_view, name='category_issues'),
    path('create/', views.create_issue_view, name='create_issue'),
    path('issues/<int:issue_id>/', views.issue_detail_view, name='issue_detail'),
    path('issues/<int:issue_id>/edit/', views.edit_issue_view, name='edit_issue'),
    path('issues/<int:issue_id>/petition-pdf/', views.download_petition_pdf_view, name='download_petition_pdf'),
    path('issues/<int:issue_id>/campaign/', views.social_campaign_api, name='social_campaign_api'),
    path('issues/<int:issue_id>/update-status/', views.update_issue_status_view, name='update_issue_status'),

    # Public Ward Accountability Board & Dual Leaderboards (Authority + Citizens)
    path('accountability/', views.accountability_board_view, name='accountability_board'),
    path('leaderboard/authority/', views.authority_leaderboard_view, name='authority_leaderboard'),
    path('leaderboard/citizens/', views.citizen_leaderboard_view, name='citizen_leaderboard'),

    # Municipal Authority Dashboard
    path('authority/dashboard/', views.authority_dashboard_view, name='authority_dashboard'),

    # Authentication & Identity Verification
    path('login/', views.login_view, name='login'),
    path('logout/', views.logout_view, name='logout'),
    path('register/citizen/', views.register_citizen_view, name='register_citizen'),
    path('register/official/', views.register_official_view, name='register_official'),
    path('verify-otp/', views.verify_otp_view, name='verify_otp'),
    path('verify-email/<str:token>/', views.verify_email_link_view, name='verify_email_link'),
    path('resend-verification-link/', views.resend_verification_link_view, name='resend_verification_link'),
    path('api/resend-otp/', views.resend_otp_api, name='api_resend_otp'),
    
    # User Profile (Card-Like Design — Own Profile + Unique Member ID Lookup)
    path('profile/', views.profile_view, name='profile'),
    path('profile/id/<str:member_id>/', views.profile_view, name='member_profile'),
    path('profile/<str:username>/', views.profile_view, name='user_profile'),

    # Quick Demo Persona Switcher (Citizen vs Municipal Official)
    path('demo-role/<str:role>/', views.quick_demo_role_switch, name='quick_demo_role'),

    # PWA Service Worker (root scope)
    path('sw.js', views.service_worker_view, name='service_worker'),

    # JSON APIs
    path('api/issues/', views.api_issues_json, name='api_issues'),
    path('api/issues/<int:issue_id>/vote/', views.vote_issue_api, name='api_vote_issue'),
    path('api/upvote/<int:issue_id>/', views.upvote_issue_api, name='api_upvote'),
    path('api/verify-image/', views.verify_image_api, name='api_verify_image'),
    path('api/report-otp/send/', views.send_report_otp_api, name='api_send_report_otp'),
    path('api/report-otp/verify/', views.verify_report_otp_api, name='api_verify_report_otp'),
    path('api/reverse-geocode/', views.reverse_geocode_api, name='api_reverse_geocode'),
    path('api/ip-locate/', views.ip_locate_api, name='api_ip_locate'),
    path('api/notifications/<int:notif_id>/read/', views.mark_notification_read_api, name='api_mark_notification_read'),
    path('api/notifications/read-all/', views.mark_all_notifications_read_api, name='api_mark_all_notifications_read'),
]


