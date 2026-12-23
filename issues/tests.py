"""
Comprehensive Unit & Integration Test Suite for Fix My City (Bangladesh)
Covers:
1. Two-Tier User Roles (Citizen vs Municipal Authority)
2. AI-Generated Image & Spam Verification Combine Pipeline
3. 1-Click Social Campaign Generator
4. Automated Official PDF Petition/Memorandum Generator
5. Public Ward Accountability Board
6. Municipal Authority Dashboard & Triage Audit Trail
"""

import io
from PIL import Image
from django.test import TestCase, Client, override_settings
from django.urls import reverse
from django.utils import translation
from django.core.files.uploadedfile import SimpleUploadedFile
from issues.models import CustomUser, Ward, Department, Issue, Upvote, StatusHistory
from issues.image_verifier import verify_civic_image
from issues.campaign_utils import generate_social_campaign_data
from issues.pdf_generator import generate_petition_pdf


class TwoTierUserModelTest(TestCase):
    def setUp(self):
        self.ward = Ward.objects.create(
            ward_number="Ward 19",
            name="Banani, Gulshan-2 & Baridhara",
            city_corporation="Dhaka North City Corporation (DNCC)",
            councillor_name="Md. Mofizur Rahman",
            contact_phone="+880 1711-543019",
            center_latitude=23.7937,
            center_longitude=90.4066
        )
        self.dept = Department.objects.create(
            name="Civil Infrastructure & Road Engineering",
            code="ENG-ROADS",
            emergency_hotline="333"
        )

    def test_one_man_one_account_nid_hash(self):
        """Verifies that duplicate NIDs are prevented and hashed to protect privacy."""
        from issues.models import hash_nid
        raw_nid = "1990269251"
        nid_hash = hash_nid(raw_nid)
        
        user1 = CustomUser.objects.create_user(
            username='citizen_one',
            password='password123',
            nid_number=raw_nid,
            nid_hash=nid_hash
        )
        self.assertEqual(user1.masked_nid, "******9251")

        # Second user with same NID hash must trigger IntegrityError
        from django.db import IntegrityError, transaction
        with self.assertRaises(IntegrityError):
            CustomUser.objects.create_user(
                username='citizen_two',
                password='password123',
                nid_number=raw_nid,
                nid_hash=nid_hash
            )


class AuthenticationAndIdentityTest(TestCase):
    def setUp(self):
        self.client = Client()
        self.client.cookies['django_language'] = 'en'
        self.citizen = CustomUser.objects.create_user(
            username='test_citizen',
            email='citizen@test.com',
            phone_number='01711223344',
            password='Password123!',
            role='CITIZEN',
            is_verified=True
        )

    def test_otp_service_lifecycle(self):
        from issues.otp_service import send_verification_otp, verify_otp_code
        res = send_verification_otp('01799887766', purpose='signup_citizen', full_name='Test Reporter')
        self.assertTrue(res['success'])
        code = res['dev_code']
        self.assertEqual(len(code), 6)

        # Test verification with wrong code
        fail_res = verify_otp_code('01799887766', '000000', purpose='signup_citizen')
        self.assertFalse(fail_res['success'])

        # Test verification with correct code
        ok_res = verify_otp_code('01799887766', code, purpose='signup_citizen')
        self.assertTrue(ok_res['success'])

    def test_profile_card_view_renders(self):
        self.client.login(username='test_citizen', password='Password123!')
        response = self.client.get(reverse('profile'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "test_citizen")
        self.assertContains(response, "Identity & Verification")
        self.assertContains(response, "Civic Engagement Summary")

    def test_login_and_logout_flow(self):
        # GET login
        response = self.client.get(reverse('login'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Welcome back")

        # POST login with credentials (email)
        login_res = self.client.post(reverse('login'), {
            'role': 'CITIZEN',
            'auth_type': 'password',
            'identifier': 'citizen@test.com',
            'password': 'Password123!'
        }, follow=True)
        self.assertEqual(login_res.status_code, 200)
        self.assertTrue(login_res.wsgi_request.user.is_authenticated)

        # Logout
        logout_res = self.client.get(reverse('logout'), follow=True)
        self.assertEqual(logout_res.status_code, 200)
        self.assertContains(logout_res, "You have been logged out.")

        # Verify username login works even for later-created accounts (regression for blank clean_id matching first DB row)
        admin_user = CustomUser.objects.create_superuser(
            username='admin',
            email='admin@fixmycity.bd',
            password='adminpassword123',
            role='ADMIN',
            is_verified=True,
        )
        admin_login = self.client.post(reverse('login'), {
            'role': 'CITIZEN',
            'auth_type': 'password',
            'identifier': 'admin',
            'password': 'adminpassword123',
        }, follow=True)
        self.assertEqual(admin_login.status_code, 200)
        self.assertEqual(admin_login.wsgi_request.user.pk, admin_user.pk)
        self.client.get(reverse('logout'))

    def test_unverified_email_blocked_until_verification_link_clicked(self):
        from django.core import mail
        from django.core.cache import cache
        from issues.otp_service import generate_email_verification_token

        cache.clear()
        unverified = CustomUser.objects.create_user(
            username='pending_citizen',
            email='pending@faridpur.bd',
            phone_number='01811223344',
            password='Password123!',
            role='CITIZEN',
            is_verified=False,
        )

        # 1. Password login must be BLOCKED while is_verified=False, and send a verification link email
        blocked_res = self.client.post(reverse('login'), {
            'role': 'CITIZEN',
            'auth_type': 'password',
            'identifier': 'pending@faridpur.bd',
            'password': 'Password123!',
        })
        self.assertEqual(blocked_res.status_code, 200)
        self.assertFalse(blocked_res.wsgi_request.user.is_authenticated)
        self.assertContains(blocked_res, "Email verification required")
        self.assertContains(blocked_res, "pending@faridpur.bd")
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn('/verify-email/', mail.outbox[0].body)

        # 2. Tampered token must be rejected without verifying user
        bad_res = self.client.get(reverse('verify_email_link', args=['invalid-tampered-token']), follow=True)
        self.assertEqual(bad_res.status_code, 200)
        unverified.refresh_from_db()
        self.assertFalse(unverified.is_verified)

        # 3. Clicking the valid signed verification link marks is_verified=True
        token = generate_email_verification_token(unverified)
        verify_res = self.client.get(reverse('verify_email_link', args=[token]), follow=True)
        self.assertEqual(verify_res.status_code, 200)
        self.assertContains(verify_res, "Email verified successfully")
        unverified.refresh_from_db()
        self.assertTrue(unverified.is_verified)

        # 4. Password login now succeeds
        ok_login = self.client.post(reverse('login'), {
            'role': 'CITIZEN',
            'auth_type': 'password',
            'identifier': 'pending@faridpur.bd',
            'password': 'Password123!',
        }, follow=True)
        self.assertEqual(ok_login.status_code, 200)
        self.assertTrue(ok_login.wsgi_request.user.is_authenticated)

    def test_citizen_email_signup_and_smtp_fallback_in_debug(self):
        from unittest.mock import patch
        from django.core.cache import cache

        cache.clear()
        with override_settings(DEBUG=True, EMAIL_SMTP_CONFIGURED=True):
            with patch('issues.otp_service.send_mail', side_effect=[ConnectionError("SMTP blocked"), 1]):
                signup_res = self.client.post(reverse('register_citizen'), {
                    'full_name': 'Test Signup User',
                    'username': 'signup_email_tester',
                    'phone_number': '01755001122',
                    'email': 'tester@faridpur.bd',
                    'nid_number': '',
                    'password': 'Password123!',
                    'confirm_password': 'Password123!',
                }, follow=True)
        self.assertEqual(signup_res.status_code, 200)
        self.assertContains(signup_res, "Email verification required")
        self.assertContains(signup_res, "Dev Console: Verify now")


class AIImageVerificationTest(TestCase):
    def test_synthetic_ai_marker_rejection(self):
        """Images containing AI prompt / generative markers must be flagged and rejected."""
        bio = io.BytesIO()
        img = Image.new('RGB', (100, 100), color=(100, 100, 100))
        img.save(bio, format='PNG')
        # Inject AI synthetic marker into binary payload
        fake_ai_bytes = bio.getvalue() + b"\x00prompt: a photorealistic road crater generated by midjourney v6"
        uploaded = SimpleUploadedFile("ai_pothole.png", fake_ai_bytes, content_type="image/png")

        with translation.override('en'):
            res = verify_civic_image(uploaded)
        self.assertFalse(res['is_genuine'])
        self.assertEqual(res['verification_status'], 'Flagged AI / Digital Art')
        self.assertIn("⚠️ Image detected as AI-generated or digital art", res['alert_message'])

    def test_genuine_photo_verification(self):
        """Natural images without AI markers must pass verification."""
        bio = io.BytesIO()
        img = Image.new('RGB', (200, 200), color=(120, 110, 100))
        img.save(bio, format='JPEG')
        uploaded = SimpleUploadedFile("real_road.jpg", bio.getvalue(), content_type="image/jpeg")

        res = verify_civic_image(uploaded)
        self.assertTrue(res['is_genuine'])
        self.assertIn(res['verification_status'], ['Auto-Verified (Camera EXIF)', 'AI-Verified (Genuine Photo)'])


class SocialCampaignAndPDFTest(TestCase):
    def setUp(self):
        self.ward = Ward.objects.create(
            ward_number="Ward 19",
            name="Banani",
            city_corporation="Dhaka North City Corporation (DNCC)",
            councillor_name="Md. Mofizur Rahman"
        )
        self.issue = Issue.objects.create(
            title="Dangerous Deep Crater on Road 11",
            description="Deep crater with exposed rebar posing urgent hazard.",
            category="Pothole",
            severity="Critical",
            ward=self.ward,
            latitude=23.7938,
            longitude=90.4045,
            address="Road 11, Block D, Banani",
            upvotes_count=45
        )

    def test_social_campaign_generator(self):
        campaign = generate_social_campaign_data(self.issue)
        self.assertIn("Ward 19", campaign['headline'])
        self.assertIn("45", campaign['headline'])
        self.assertIn("whatsapp.com", campaign['whatsapp_url'])
        self.assertIn("facebook.com", campaign['facebook_url'])
        self.assertIn("#Ward19", campaign['full_text'])
        self.assertIn("#DNCC", campaign['full_text'])

    def test_automated_official_pdf_petition_generator(self):
        pdf_bytes = generate_petition_pdf(self.issue)
        self.assertIsInstance(pdf_bytes, bytes)
        self.assertTrue(len(pdf_bytes) > 1000)
        self.assertTrue(pdf_bytes.startswith(b"%PDF"))


class PublicAccountabilityAndTriageViewsTest(TestCase):
    def setUp(self):
        self.client = Client()
        self.client.cookies['django_language'] = 'en'
        self.ward = Ward.objects.create(
            ward_number="Ward 19",
            name="Banani",
            city_corporation="Dhaka North City Corporation (DNCC)",
            councillor_name="Md. Mofizur Rahman",
            center_latitude=23.7937,
            center_longitude=90.4066
        )
        self.official = CustomUser.objects.create_user(
            username='ward_officer',
            password='password123',
            role='OFFICIAL',
            assigned_ward=self.ward,
            is_official_approved=True,
        )
        self.issue = Issue.objects.create(
            title="Sewer Leak on Road 4",
            description="Sewage overflow on main road.",
            category="Water Leak",
            severity="High",
            ward=self.ward,
            latitude=23.7938,
            longitude=90.4045,
            upvotes_count=12,
            status="In Progress"
        )

    def test_index_view_renders_successfully(self):
        response = self.client.get(reverse('index'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Fix My City")
        self.assertContains(response, "Ward 19")

    def test_accountability_board_renders(self):
        response = self.client.get(reverse('accountability_board'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Ward Accountability Board")
        self.assertContains(response, "Md. Mofizur Rahman")

    def test_authority_dashboard_renders(self):
        self.client.login(username='ward_officer', password='password123')
        response = self.client.get(reverse('authority_dashboard'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Municipal Authority & Ward Console")

    def test_download_pdf_petition_view(self):
        response = self.client.get(reverse('download_petition_pdf', args=[self.issue.id]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'application/pdf')
        self.assertIn("attachment; filename=", response['Content-Disposition'])

    def test_ajax_upvote_endpoint(self):
        initial_upvotes = self.issue.upvotes_count
        response = self.client.post(reverse('api_upvote', args=[self.issue.id]))
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data['status'], 'success')
        self.assertEqual(data['upvotes'], initial_upvotes + 1)

    def test_official_status_triage_audit_log(self):
        self.client.login(username='ward_officer', password='password123')
        post_data = {
            'status': 'Resolved',
            'resolution_notes': 'Repairs finished by DNCC squad.',
        }
        response = self.client.post(
            reverse('update_issue_status', args=[self.issue.id]),
            data=post_data,
            follow=True
        )
        self.assertEqual(response.status_code, 200)
        self.issue.refresh_from_db()
        self.assertEqual(self.issue.status, 'Resolved')
        self.assertIsNotNone(self.issue.resolved_at)

        # Verify audit history
        latest_log = StatusHistory.objects.filter(issue=self.issue).first()
        self.assertIsNotNone(latest_log)
        self.assertEqual(latest_log.new_status, 'Resolved')
        self.assertEqual(latest_log.changed_by, self.official)

        # Verify official credit score increased and resolved_by recorded
        self.official.refresh_from_db()
        self.assertEqual(self.issue.resolved_by, self.official)
        self.assertGreater(self.official.credit_score, 100)

    def test_promo_slideshow_and_approval_certificate_section_on_index(self):
        response = self.client.get(reverse('index'))
        self.assertEqual(response.status_code, 200)
        self.assertIn('promo_slides', response.context)
        self.assertGreaterEqual(len(response.context['promo_slides']), 2)
        self.assertContains(response, "hero-carousel")
        self.assertContains(response, "Category")
        self.assertContains(response, "Permission Certificate")
        self.assertContains(response, "Authority Authentication")

    def test_dual_leaderboards_render(self):
        auth_res = self.client.get(reverse('authority_leaderboard'))
        self.assertEqual(auth_res.status_code, 200)
        self.assertContains(auth_res, "Municipal Authority Leaderboard")
        self.assertContains(auth_res, "ward_officer")

        cit_res = self.client.get(reverse('citizen_leaderboard'))
        self.assertEqual(cit_res.status_code, 200)
        self.assertContains(cit_res, "Local Citizen Leaderboard")

    def test_reverse_geocode_endpoint(self):
        response = self.client.get(reverse('api_reverse_geocode'), {'lat': '23.7937', 'lng': '90.4066'})
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertIn(data['status'], ['success', 'fallback'])
        self.assertIn('clean_address', data)


class SecurityHardeningTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.ward1 = Ward.objects.create(
            ward_number="Ward 01",
            name="Goalchamot",
            city_corporation="Faridpur Pourashava",
            councillor_name="Md. Shamsul Alam",
        )
        self.ward2 = Ward.objects.create(
            ward_number="Ward 02",
            name="Alipur",
            city_corporation="Faridpur Pourashava",
            councillor_name="Kazi Tariqul Islam",
        )
        self.dept1 = Department.objects.create(name="Roads", code="ROADS")
        self.dept2 = Department.objects.create(name="Water", code="WATER")

        self.citizen = CustomUser.objects.create_user(
            username='regular_citizen',
            password='Password123!',
            role='CITIZEN',
            credit_score=100,
        )
        self.unapproved_official = CustomUser.objects.create_user(
            username='unapproved_off',
            password='Password123!',
            role='OFFICIAL',
            assigned_ward=self.ward1,
            is_official_approved=False,
        )
        self.ward1_official = CustomUser.objects.create_user(
            username='ward1_off',
            password='Password123!',
            role='OFFICIAL',
            assigned_ward=self.ward1,
            assigned_department=self.dept1,
            is_official_approved=True,
        )
        self.ward2_official = CustomUser.objects.create_user(
            username='ward2_off',
            password='Password123!',
            role='OFFICIAL',
            assigned_ward=self.ward2,
            assigned_department=self.dept2,
            is_official_approved=True,
        )
        self.issue = Issue.objects.create(
            title="Broken Culvert on Mujib Sarak",
            description="Collapsed slab near main crossing.",
            category="Bridge",
            severity="High",
            ward=self.ward1,
            department=self.dept1,
            reporter=self.citizen,
            upvotes_count=1,
            status="Pending Verification",
        )

    def test_1_update_status_requires_approved_official_in_ward_or_department(self):
        url = reverse('update_issue_status', args=[self.issue.id])
        payload = {'status': 'In Progress', 'resolution_notes': 'Crew dispatched'}

        # GET rejected by @require_POST
        self.assertEqual(self.client.get(url).status_code, 405)

        # 1. Anonymous -> 403
        res_anon = self.client.post(url, payload)
        self.assertEqual(res_anon.status_code, 403)

        # 2. Citizen -> 403
        self.client.force_login(self.citizen)
        self.assertEqual(self.client.post(url, payload).status_code, 403)

        # 3. Unapproved official -> 403
        self.client.force_login(self.unapproved_official)
        self.assertEqual(self.client.post(url, payload).status_code, 403)

        # 4. Approved official from different ward & different department -> 403
        self.client.force_login(self.ward2_official)
        self.assertEqual(self.client.post(url, payload).status_code, 403)
        self.issue.refresh_from_db()
        self.assertEqual(self.issue.status, "Pending Verification")

        # 5. Approved official in matching ward -> allowed
        self.client.force_login(self.ward1_official)
        res_ok = self.client.post(url, payload)
        self.assertEqual(res_ok.status_code, 302)
        self.issue.refresh_from_db()
        self.assertEqual(self.issue.status, "In Progress")

    def test_2_quick_demo_role_switch_gated_by_debug_and_enable_demo_login(self):
        url = reverse('quick_demo_role', args=['official'])

        with override_settings(DEBUG=False, ENABLE_DEMO_LOGIN=False):
            self.assertEqual(self.client.get(url).status_code, 404)

        with override_settings(DEBUG=True, ENABLE_DEMO_LOGIN=False):
            self.assertEqual(self.client.get(url).status_code, 404)

        with override_settings(DEBUG=False, ENABLE_DEMO_LOGIN=True):
            self.assertEqual(self.client.get(url).status_code, 404)

        with override_settings(DEBUG=True, ENABLE_DEMO_LOGIN=True):
            res = self.client.get(url)
            self.assertEqual(res.status_code, 302)
            self.assertEqual(res.url, reverse('authority_dashboard'))

    def test_5_update_status_prevents_open_redirect(self):
        url = reverse('update_issue_status', args=[self.issue.id])
        self.client.force_login(self.ward1_official)

        # External URL in POST 'next' must be rejected and fallback to issue_detail
        res_ext = self.client.post(url, {
            'status': 'Under Review',
            'next': 'https://evil.example.com/phishing',
        })
        self.assertEqual(res_ext.status_code, 302)
        self.assertEqual(res_ext.url, reverse('issue_detail', args=[self.issue.id]))

        # Protocol-relative external URL in HTTP_REFERER must also be rejected
        res_ref = self.client.post(
            url,
            {'status': 'In Progress'},
            HTTP_REFERER='//evil.example.com/steal',
        )
        self.assertEqual(res_ref.status_code, 302)
        self.assertEqual(res_ref.url, reverse('issue_detail', args=[self.issue.id]))

        # Internal relative URL is allowed
        res_int = self.client.post(url, {
            'status': 'Resolved',
            'next': reverse('authority_dashboard'),
        })
        self.assertEqual(res_int.status_code, 302)
        self.assertEqual(res_int.url, reverse('authority_dashboard'))

    def test_7_upvote_user_uniqueness_ip_rate_limit_and_credit_cap(self):
        from django.db import IntegrityError, transaction

        voter1 = CustomUser.objects.create_user(username='voter1', password='Password123!', role='CITIZEN')
        voter2 = CustomUser.objects.create_user(username='voter2', password='Password123!', role='CITIZEN')
        voter3 = CustomUser.objects.create_user(username='voter3', password='Password123!', role='CITIZEN')
        voter4 = CustomUser.objects.create_user(username='voter4', password='Password123!', role='CITIZEN')

        url = reverse('api_upvote', args=[self.issue.id])

        # GET rejected by @require_POST
        self.assertEqual(self.client.get(url).status_code, 405)

        # (a) Logged-in user cannot vote twice even across a brand-new session
        self.client.force_login(voter1)
        r1 = self.client.post(url, REMOTE_ADDR='10.0.0.1')
        self.assertEqual(r1.status_code, 200)
        self.assertEqual(r1.json()['status'], 'success')

        other_client = Client()
        other_client.force_login(voter1)
        r_dup = other_client.post(url, REMOTE_ADDR='10.0.0.2')
        self.assertEqual(r_dup.status_code, 200)
        self.assertEqual(r_dup.json()['status'], 'already_voted')

        # DB-level UniqueConstraint(issue, user) blocks direct ORM duplicates too
        with self.assertRaises(IntegrityError), transaction.atomic():
            Upvote.objects.create(issue=self.issue, user=voter1, session_key='brand_new_session_key')

        # (b) Per-issue reporter credit cap (cap = 10 -> max +10 credit across unlimited upvotes)
        with override_settings(MAX_UPVOTE_CREDIT_PER_ISSUE=10, UPVOTE_IP_RATE_LIMIT=50):
            # voter1 already gave +5 (100 -> 105). voter2 gives +5 (105 -> 110, hitting cap=10).
            c2 = Client()
            c2.force_login(voter2)
            self.assertEqual(c2.post(url, REMOTE_ADDR='10.0.0.3').json()['status'], 'success')

            # voter3 & voter4 upvote -> issue count rises, but reporter credit stays capped at 110
            c3 = Client()
            c3.force_login(voter3)
            self.assertEqual(c3.post(url, REMOTE_ADDR='10.0.0.4').json()['status'], 'success')

            c4 = Client()
            c4.force_login(voter4)
            self.assertEqual(c4.post(url, REMOTE_ADDR='10.0.0.5').json()['status'], 'success')

            self.citizen.refresh_from_db()
            self.assertEqual(self.citizen.credit_score, 110)

        # (c) IP rate limiting returns 429 when exceeded
        issue2 = Issue.objects.create(title="I2", description="D2", ward=self.ward1)
        issue3 = Issue.objects.create(title="I3", description="D3", ward=self.ward1)
        issue4 = Issue.objects.create(title="I4", description="D4", ward=self.ward1)

        with override_settings(UPVOTE_IP_RATE_LIMIT=2, UPVOTE_IP_RATE_WINDOW_SECONDS=60):
            ip = '203.0.113.77'
            self.assertEqual(Client().post(reverse('api_upvote', args=[issue2.id]), REMOTE_ADDR=ip).status_code, 200)
            self.assertEqual(Client().post(reverse('api_upvote', args=[issue3.id]), REMOTE_ADDR=ip).status_code, 200)
            res_limited = Client().post(reverse('api_upvote', args=[issue4.id]), REMOTE_ADDR=ip)
            self.assertEqual(res_limited.status_code, 429)
            self.assertEqual(res_limited.json()['status'], 'rate_limited')


class PersistenceAndSeedCommandTests(TestCase):
    def test_seed_demo_management_command(self):
        from django.core.management import call_command
        out = io.StringIO()
        call_command('seed_demo', count=8, stdout=out)
        self.assertEqual(Issue.objects.count(), 8)
        self.assertGreaterEqual(Ward.objects.count(), 9)
        self.assertGreaterEqual(Department.objects.count(), 5)
        self.assertTrue(CustomUser.objects.filter(username='admin', is_superuser=True).exists())
        self.assertTrue(CustomUser.objects.filter(role='OFFICIAL', is_official_approved=True).exists())

    def test_whitenoise_and_database_url_support(self):
        from django.conf import settings
        import dj_database_url
        self.assertIn('whitenoise.middleware.WhiteNoiseMiddleware', settings.MIDDLEWARE)
        self.assertEqual(
            settings.STORAGES['staticfiles']['BACKEND'],
            'whitenoise.storage.CompressedStaticFilesStorage',
        )
        parsed = dj_database_url.parse('postgresql://civic:secret@db.example.com:5432/fixmycity', ssl_require=True)
        self.assertEqual(parsed['ENGINE'], 'django.db.backends.postgresql')
        self.assertEqual(parsed['NAME'], 'fixmycity')


class Phase3MobileBanglaAndPwaTests(TestCase):
    def setUp(self):
        self.ward = Ward.objects.create(
            ward_number="Ward 01",
            name="Goalchamot & Mujib Sarak",
            city_corporation="Faridpur Pourashava",
            councillor_name="Md. Shamsul Alam",
            center_latitude=23.6070,
            center_longitude=89.8429,
        )

    def test_bangla_is_default_language_and_set_language_toggles_en(self):
        fresh_client = Client()
        res_bn = fresh_client.get(reverse('index'))
        self.assertEqual(res_bn.status_code, 200)
        self.assertContains(res_bn, 'lang="bn"')
        self.assertContains(res_bn, "নাগরিক পোর্টাল")
        self.assertContains(res_bn, "সমস্যা জানান (+৩৫ ক্রেডিট)")
        self.assertContains(res_bn, 'capture="environment"')
        self.assertContains(res_bn, 'noto-sans-bengali-var.woff2')

        # Switch to English via Django i18n endpoint
        toggle_res = fresh_client.post(reverse('set_language'), {
            'language': 'en',
            'next': reverse('index'),
        }, follow=True)
        self.assertEqual(toggle_res.status_code, 200)
        self.assertContains(toggle_res, 'lang="en"')
        self.assertContains(toggle_res, "Civic Portal")
        self.assertContains(toggle_res, "Post Problem (35+ Credit)")

    def test_bangla_pdf_generation_with_local_unicode_font(self):
        issue = Issue.objects.create(
            title="মুজিব সড়কে বড় গর্ত",
            description="রাস্তায় গভীর গর্তের কারণে রিকশা ও অ্যাম্বুলেন্স চলাচল ব্যাহত হচ্ছে।",
            category="Pothole",
            ward=self.ward,
            upvotes_count=22,
        )
        with translation.override('bn'):
            pdf_bytes = generate_petition_pdf(issue)
        self.assertTrue(pdf_bytes.startswith(b"%PDF"))
        self.assertGreater(len(pdf_bytes), 1500)

    def test_citizen_signup_allows_optional_nid_for_multiple_users(self):
        c1 = Client()
        r1 = c1.post(reverse('register_citizen'), {
            'full_name': 'Rahim Uddin',
            'username': 'rahim_no_nid',
            'phone_number': '01712345001',
            'email': '',
            'nid_number': '',
            'password': 'StrongPassword123!',
            'confirm_password': 'StrongPassword123!',
        })
        self.assertEqual(r1.status_code, 302)
        u1 = CustomUser.objects.get(username='rahim_no_nid')
        self.assertIsNone(u1.nid_hash)

        c2 = Client()
        r2 = c2.post(reverse('register_citizen'), {
            'full_name': 'Karim Mia',
            'username': 'karim_no_nid',
            'phone_number': '01812345002',
            'email': '',
            'nid_number': '',
            'password': 'StrongPassword123!',
            'confirm_password': 'StrongPassword123!',
        })
        self.assertEqual(r2.status_code, 302)
        u2 = CustomUser.objects.get(username='karim_no_nid')
        self.assertIsNone(u2.nid_hash)

    def test_phone_otp_only_reporting_without_account(self):
        guest = Client()

        # 1. Anonymous report without phone OTP is rejected with 403
        unauth_res = guest.post(
            reverse('create_issue'),
            {'category': 'Pothole', 'description': 'Broken road near Goalchamot'},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(unauth_res.status_code, 403)

        # 2. Request OTP for phone number
        with override_settings(DEBUG=True):
            otp_send = guest.post(reverse('api_send_report_otp'), {'phone_number': '01755667788'})
        self.assertEqual(otp_send.status_code, 200)
        otp_code = otp_send.json()['dev_code']

        # 3. Verify OTP in session
        otp_verify = guest.post(reverse('api_verify_report_otp'), {
            'phone_number': '01755667788',
            'otp_code': otp_code,
        })
        self.assertEqual(otp_verify.status_code, 200)
        self.assertEqual(otp_verify.json()['status'], 'success')

        # 4. Submit 3-step minimal report (only photo + category + short note; title & ward auto-filled)
        bio = io.BytesIO()
        Image.new('RGB', (180, 180), color=(90, 100, 110)).save(bio, format='JPEG')
        photo = SimpleUploadedFile('road.jpg', bio.getvalue(), content_type='image/jpeg')

        create_res = guest.post(
            reverse('create_issue'),
            {
                'category': 'Pothole',
                'description': 'Deep pothole in front of Goalchamot bus stand.',
                'latitude': '23.6072',
                'longitude': '89.8431',
                'photo': photo,
            },
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(create_res.status_code, 200)
        payload = create_res.json()
        self.assertEqual(payload['status'], 'success')

        created = Issue.objects.get(id=payload['issue_id'])
        self.assertEqual(created.reporter_phone, '01755667788')
        self.assertEqual(created.ward, self.ward)
        self.assertTrue(len(created.title) > 5)

    def test_pwa_service_worker_endpoint(self):
        res = self.client.get(reverse('service_worker'))
        self.assertEqual(res.status_code, 200)
        self.assertIn('application/javascript', res['Content-Type'])
        self.assertEqual(res['Service-Worker-Allowed'], '/')
        self.assertContains(res, 'fix-my-city-v3')



