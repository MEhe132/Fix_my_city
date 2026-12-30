"""Unit and integration tests for the issues app."""

import io
from PIL import Image
from django.test import TestCase, Client, override_settings
from django.urls import reverse
from django.utils import translation
from django.core.files.uploadedfile import SimpleUploadedFile
from issues.models import CustomUser, Ward, Department, Issue, IssueImage, IssueFollow, IssueNotification, Upvote, StatusHistory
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
        other_ward = Ward.objects.create(
            ward_number="Ward 20",
            name="Mohakhali",
            city_corporation="Dhaka North City Corporation (DNCC)",
            councillor_name="Md. Nasir",
        )
        Issue.objects.create(
            title="Broken Drain in Ward 20",
            description="Open manhole on main road.",
            category="Waterlogging",
            severity="Medium",
            ward=other_ward,
            status="Pending Verification",
        )

        self.client.login(username='ward_officer', password='password123')
        response = self.client.get(reverse('authority_dashboard'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Municipal Authority & Ward Console")
        self.assertContains(response, "board-laurel-banner")
        self.assertContains(response, "board-podium-grid")
        self.assertContains(response, "board-standings-panel")
        self.assertContains(response, "Sewer Leak on Road 4")
        self.assertNotContains(response, "Broken Drain in Ward 20")

        # Official can explicitly switch to All Wards (?ward=all) without being forced back to assigned ward
        all_res = self.client.get(reverse('authority_dashboard'), {'ward': 'all'})
        self.assertEqual(all_res.status_code, 200)
        self.assertContains(all_res, "Sewer Leak on Road 4")
        self.assertContains(all_res, "Broken Drain in Ward 20")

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

        # Attempting to mark Resolved without proof photo must be rejected
        res_no_proof = self.client.post(
            reverse('update_issue_status', args=[self.issue.id]),
            data={'status': 'Resolved', 'resolution_notes': 'Missing photo attempt.'},
            follow=True,
        )
        self.assertEqual(res_no_proof.status_code, 200)
        self.issue.refresh_from_db()
        self.assertNotEqual(self.issue.status, 'Resolved')

        buf = io.BytesIO()
        Image.new('RGB', (120, 90), color=(40, 140, 90)).save(buf, format='JPEG')
        proof_upload = SimpleUploadedFile('after.jpg', buf.getvalue(), content_type='image/jpeg')

        post_data = {
            'status': 'Resolved',
            'resolution_notes': 'Repairs finished by DNCC squad.',
            'resolution_proof_photo': proof_upload,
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
        self.assertTrue(bool(self.issue.resolution_proof_photo))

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
        buf = io.BytesIO()
        Image.new('RGB', (80, 60), color=(30, 120, 80)).save(buf, format='JPEG')
        res_int = self.client.post(url, {
            'status': 'Resolved',
            'resolution_proof_photo': SimpleUploadedFile('after.jpg', buf.getvalue(), content_type='image/jpeg'),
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
        issues = list(Issue.objects.all())
        bn_posts = [iss for iss in issues if any('\u0980' <= ch <= '\u09FF' for ch in iss.description)]
        en_posts = [iss for iss in issues if not any('\u0980' <= ch <= '\u09FF' for ch in iss.description)]
        self.assertGreater(len(bn_posts), 0)
        self.assertGreater(len(en_posts), 0)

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
        self.assertContains(res, 'fix-my-city-v4')





class ClickableLeaderboardMemberProfilesTest(TestCase):
    def setUp(self):
        self.client = Client()
        self.client.cookies['django_language'] = 'en'

        self.ward1 = Ward.objects.create(
            ward_number="Ward 01",
            name="Goalchamot & Mujib Sarak",
            city_corporation="Faridpur Pourashava",
            councillor_name="Md. Shamsul Alam",
            contact_email="ward01@faridpur.gov.bd",
            contact_phone="01711000001",
        )
        self.ward2 = Ward.objects.create(
            ward_number="Bhanga",
            name="Bhanga Bazar & Highway Junction",
            city_corporation="Bhanga Upazila",
            councillor_name="Md. Shahjahan Mia",
            contact_email="bhanga@faridpur.gov.bd",
            contact_phone="01711000004",
        )
        self.dept = Department.objects.create(
            name="Civil Infrastructure & Road Engineering",
            code="ENG-ROADS",
        )

        self.official = CustomUser.objects.create_user(
            username='official_shamsul',
            first_name='Md. Shamsul',
            last_name='Alam',
            email='shamsul@faridpur.gov.bd',
            phone_number='01711223301',
            password='Password123!',
            role='OFFICIAL',
            assigned_ward=self.ward1,
            assigned_department=self.dept,
            designation='Municipal Engineer (Ward 01)',
            gov_employee_id='FDP-ENG-01',
            is_official_approved=True,
            is_verified=True,
            credit_score=880,
            authority_prize_title='Faridpur Rapid Response Award',
        )

        self.citizen_a = CustomUser.objects.create_user(
            username='citizen_farzana',
            first_name='Farzana',
            last_name='Kabir',
            email='farzana@faridpur.bd',
            phone_number='01755112233',
            password='Password123!',
            role='CITIZEN',
            is_verified=True,
            credit_score=540,
            authority_prize_title='Faridpur Civic Vigilance Award',
        )
        self.citizen_b = CustomUser.objects.create_user(
            username='citizen_viewer',
            first_name='Tanvir',
            last_name='Hassan',
            email='tanvir@faridpur.bd',
            phone_number='01855112244',
            password='Password123!',
            role='CITIZEN',
            is_verified=True,
            credit_score=200,
        )

        self.solved_issue = Issue.objects.create(
            title="Collapsed Road Culvert at Mujib Sarak",
            description="Major road hazard resolved by municipal engineering team.",
            category="Bridge",
            severity="Critical",
            ward=self.ward1,
            department=self.dept,
            reporter=self.citizen_a,
            reporter_name="Farzana Kabir",
            upvotes_count=24,
            status="Resolved",
            resolved_by=self.official,
            resolution_notes="Rebuilt concrete culvert deck.",
        )
        self.guest_issue = Issue.objects.create(
            title="Broken Streetlight at Bhanga Junction",
            description="Dark highway crossing reported via phone OTP.",
            category="Streetlight",
            severity="High",
            ward=self.ward2,
            department=self.dept,
            reporter=None,
            reporter_name="Rafiq Talukder",
            reporter_phone="01911223344",
            upvotes_count=18,
            status="Resolved",
        )

    def test_authority_and_citizen_boards_have_clickable_podiums_and_rows(self):
        auth_res = self.client.get(reverse('authority_leaderboard'))
        self.assertEqual(auth_res.status_code, 200)
        off_url = f"{reverse('member_profile', args=[self.official.id])}?from=authority"
        ward_url = f"{reverse('member_profile', args=[f'ward-{self.ward2.id}'])}?from=authority"
        self.assertContains(auth_res, off_url)
        self.assertContains(auth_res, ward_url)
        self.assertContains(auth_res, 'board-podium-card--clickable')
        self.assertContains(auth_res, 'board-clickable-row')
        self.assertContains(auth_res, 'board-member-link')

        cit_res = self.client.get(reverse('citizen_leaderboard'))
        self.assertEqual(cit_res.status_code, 200)
        cit_url = f"{reverse('member_profile', args=[self.citizen_a.id])}?from=citizens"
        guest_url = f"{reverse('member_profile', args=[f'guest-{self.guest_issue.id}'])}?from=citizens"
        self.assertContains(cit_res, cit_url)
        self.assertContains(cit_res, guest_url)
        self.assertContains(cit_res, 'board-podium-card--clickable')
        self.assertContains(cit_res, 'board-clickable-row')

    def test_clicking_authority_member_displays_actual_data_read_only_and_back_button(self):
        self.client.force_login(self.citizen_b)
        url = f"{reverse('member_profile', args=[self.official.id])}?from=authority"
        res = self.client.get(url)
        self.assertEqual(res.status_code, 200)
        self.assertFalse(res.context['is_owner'])

        # Actual official information, rank, solved cases, upvotes, score, awards, activity, back button
        self.assertContains(res, "Md. Shamsul Alam")
        self.assertContains(res, "Municipal Authority")
        self.assertContains(res, "Municipal Engineer")
        self.assertContains(res, "Ward 01")
        self.assertContains(res, "Approved &amp; OTP Verified")
        self.assertContains(res, "Rank #01")
        self.assertContains(res, "880")
        self.assertContains(res, "Faridpur Rapid Response Award")
        self.assertContains(res, "Collapsed Road Culvert at Mujib Sarak")
        self.assertContains(res, "Back to Leaderboard")
        self.assertContains(res, f'href="{reverse("authority_leaderboard")}"')

        # Strictly read-only for non-owners (no Edit Profile modal/button, POST forbidden)
        self.assertNotContains(res, "Edit Profile")
        self.assertNotContains(res, "Read-Only Profile")
        self.assertNotContains(res, "edit-profile-modal")
        self.assertNotContains(res, "Update Profile Details")
        post_res = self.client.post(url, {'first_name': 'Tampered'})
        self.assertEqual(post_res.status_code, 403)

    def test_unlinked_ward_councillor_and_guest_citizen_profiles_load_by_unique_id(self):
        # Unlinked Ward Councillor profile (works even for anonymous visitors)
        ward_url = f"{reverse('member_profile', args=[f'ward-{self.ward2.id}'])}?from=authority"
        w_res = self.client.get(ward_url)
        self.assertEqual(w_res.status_code, 200)
        self.assertContains(w_res, "Md. Shahjahan Mia")
        self.assertContains(w_res, "Ward Councillor")
        self.assertContains(w_res, "Bhanga")
        self.assertContains(w_res, "Broken Streetlight at Bhanga Junction")
        self.assertContains(w_res, f'href="{reverse("authority_leaderboard")}"')
        self.assertNotContains(w_res, "edit-profile-modal")

        # Guest phone-verified citizen reporter profile
        guest_url = f"{reverse('member_profile', args=[f'guest-{self.guest_issue.id}'])}?from=citizens"
        g_res = self.client.get(guest_url)
        self.assertEqual(g_res.status_code, 200)
        self.assertContains(g_res, "Rafiq Talukder")
        self.assertContains(g_res, "Phone-Verified Reporter")
        self.assertContains(g_res, "Phone OTP Verified")
        self.assertContains(g_res, "Broken Streetlight at Bhanga Junction")
        self.assertContains(g_res, f'href="{reverse("citizen_leaderboard")}"')
        self.assertNotContains(g_res, "edit-profile-modal")

    def test_own_profile_remains_editable_from_leaderboard_and_navbar(self):
        self.client.force_login(self.citizen_a)
        own_board_url = f"{reverse('member_profile', args=[self.citizen_a.id])}?from=citizens"
        res = self.client.get(own_board_url)
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.context['is_owner'])
        self.assertContains(res, "Edit Profile")
        self.assertContains(res, "edit-profile-modal")
        self.assertContains(res, "Back to Leaderboard")
        self.assertContains(res, f'href="{reverse("citizen_leaderboard")}"')

        # Updating own profile succeeds and preserves leaderboard return context
        update_res = self.client.post(
            reverse('member_profile', args=[self.citizen_a.id]),
            {
                'first_name': 'Farzana',
                'last_name': 'Rahman',
                'phone_number': '01755112299',
                'from_board': 'citizens',
            },
            follow=True,
        )
        self.assertEqual(update_res.status_code, 200)
        self.citizen_a.refresh_from_db()
        self.assertEqual(self.citizen_a.last_name, 'Rahman')
        self.assertContains(update_res, "Farzana Rahman")
        self.assertContains(update_res, f'href="{reverse("citizen_leaderboard")}"')


class ReportCardsVotingMultiImageAndCarouselTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.client.cookies['django_language'] = 'en'

        self.ward = Ward.objects.create(
            ward_number="Ward 01",
            name="Goalchamot & Mujib Sarak",
            city_corporation="Faridpur Pourashava",
            councillor_name="Md. Shamsul Alam",
            center_latitude=23.6070,
            center_longitude=89.8429,
        )
        self.reporter = CustomUser.objects.create_user(
            username='reporter_citizen',
            first_name='Mehedi',
            last_name='Hasan',
            email='reporter@faridpur.bd',
            phone_number='01712345678',
            password='Password123!',
            role='CITIZEN',
            is_verified=True,
        )
        self.voter = CustomUser.objects.create_user(
            username='voter_citizen',
            first_name='Nusrat',
            last_name='Jahan',
            email='voter@faridpur.bd',
            phone_number='01812345678',
            password='Password123!',
            role='CITIZEN',
            is_verified=True,
        )

    def _make_jpeg(self, name='photo.jpg', color=(110, 125, 135)):
        bio = io.BytesIO()
        Image.new('RGB', (160, 120), color=color).save(bio, format='JPEG')
        return SimpleUploadedFile(name, bio.getvalue(), content_type='image/jpeg')

    def test_card_section_order_and_preserved_actions(self):
        """
        Verifies exact card section order:
        1. image gallery -> 2. status & location -> 3. report ID & priority -> 4. title
        -> 5. description (+ View details) -> 6. reporter -> 7. address -> 8. voting -> 9. action buttons.
        """
        long_desc = (
            "Severe asphalt collapse along Mujib Sarak near the main hospital gate "
            "causing daily ambulance delays, water stagnation, and nighttime traffic accidents."
        )
        issue = Issue.objects.create(
            title="Deep Crater Near Hospital Gate",
            description=long_desc,
            category="Pothole",
            severity="Critical",
            status="In Progress",
            ward=self.ward,
            address="Mujib Sarak, Goalchamot, Faridpur",
            reporter=self.reporter,
            reporter_name="Mehedi Hasan",
            upvotes_count=7,
            downvotes_count=2,
        )

        res = self.client.get(reverse('category_issues', args=['Pothole']))
        self.assertEqual(res.status_code, 200)
        html = res.content.decode('utf-8')

        ordered_markers = [
            'class="report-card__gallery"',
            'class="report-card__status-row"',
            'class="report-card__id-row"',
            'class="report-card__title"',
            'class="report-card__desc-block"',
            'report-card__reporter',
            'report-card__address',
            'class="report-card__voting"',
            'class="report-card__actions"',
        ]
        positions = [html.index(marker) for marker in ordered_markers]
        self.assertEqual(positions, sorted(positions))

        # Verify View details option and preserved Alert, PDF, Map actions
        self.assertIn('View details', html)
        self.assertIn('openCampaignModal', html)
        self.assertIn(reverse('download_petition_pdf', args=[issue.id]), html)
        self.assertIn('openIssueMapModal', html)

    def test_upvote_downvote_switch_undo_and_cross_page_consistency(self):
        """
        Verifies ▲ Upvote and ▼ Downvote toggling, vote switching, undo on repeat click,
        duplicate prevention across sessions, and consistency between cards and detail pages.
        """
        from issues.models import Upvote

        issue = Issue.objects.create(
            title="Broken Culvert Railing",
            description="Railing collapsed into canal.",
            category="Bridge",
            severity="High",
            ward=self.ward,
            reporter=self.reporter,
            upvotes_count=5,
            downvotes_count=1,
        )
        vote_url = reverse('api_vote_issue', args=[issue.id])

        # Invalid vote_type rejected with 400
        bad_res = self.client.post(vote_url, {'vote_type': 'sideways'})
        self.assertEqual(bad_res.status_code, 400)

        self.client.force_login(self.voter)

        # 1. Click ▲ Upvote -> upvotes 5 -> 6, downvotes stays 1
        r1 = self.client.post(vote_url, {'vote_type': 'up'})
        self.assertEqual(r1.status_code, 200)
        d1 = r1.json()
        self.assertEqual(d1['action'], 'added')
        self.assertEqual(d1['user_vote'], 'up')
        self.assertEqual(d1['upvotes'], 6)
        self.assertEqual(d1['downvotes'], 1)
        self.assertEqual(Upvote.objects.filter(issue=issue, user=self.voter).count(), 1)

        # Consistent active upvote state across category card and detail page
        cat_html = self.client.get(reverse('category_issues', args=['Bridge'])).content.decode('utf-8')
        detail_html = self.client.get(reverse('issue_detail', args=[issue.id])).content.decode('utf-8')
        self.assertIn('data-user-vote="up"', cat_html)
        self.assertIn('data-user-vote="up"', detail_html)

        # 2. Switch vote to ▼ Downvote -> removes previous upvote (6 -> 5) and adds downvote (1 -> 2)
        r2 = self.client.post(vote_url, {'vote_type': 'down'})
        self.assertEqual(r2.status_code, 200)
        d2 = r2.json()
        self.assertEqual(d2['action'], 'switched')
        self.assertEqual(d2['user_vote'], 'down')
        self.assertEqual(d2['upvotes'], 5)
        self.assertEqual(d2['downvotes'], 2)
        self.assertEqual(Upvote.objects.filter(issue=issue, user=self.voter).count(), 1)

        # Consistent active downvote state on another browser session for the same logged-in user
        second_browser = Client()
        second_browser.cookies['django_language'] = 'en'
        second_browser.force_login(self.voter)
        detail_2 = second_browser.get(reverse('issue_detail', args=[issue.id])).content.decode('utf-8')
        self.assertIn('data-user-vote="down"', detail_2)

        # 3. Clicking ▼ Downvote again undoes it -> downvotes 2 -> 1, user_vote -> None
        r3 = second_browser.post(vote_url, {'vote_type': 'down'})
        self.assertEqual(r3.status_code, 200)
        d3 = r3.json()
        self.assertEqual(d3['action'], 'removed')
        self.assertIsNone(d3['user_vote'])
        self.assertEqual(d3['upvotes'], 5)
        self.assertEqual(d3['downvotes'], 1)
        self.assertEqual(Upvote.objects.filter(issue=issue, user=self.voter).count(), 0)

    def test_five_image_upload_limit_on_create_and_edit(self):
        """
        Enforces max 5 images per report on create and edit (including existing kept images),
        while allowing image removal and replacement within the 5-image cap.
        """
        from issues.models import IssueImage

        self.client.force_login(self.reporter)

        # 1. Attempting to create a report with 6 images must fail with 400
        six_photos = [self._make_jpeg(f'p{i}.jpg', (100 + i * 5, 110, 120)) for i in range(6)]
        over_res = self.client.post(
            reverse('create_issue'),
            {
                'category': 'Pothole',
                'description': 'Six images should be rejected.',
                'photos': six_photos,
            },
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(over_res.status_code, 400)
        self.assertTrue(over_res.json().get('max_images_exceeded'))
        self.assertEqual(Issue.objects.count(), 0)

        # 2. Creating a report with 4 images succeeds
        four_photos = [self._make_jpeg(f'ok{i}.jpg', (90 + i * 8, 115, 125)) for i in range(4)]
        ok_res = self.client.post(
            reverse('create_issue'),
            {
                'category': 'Pothole',
                'description': 'Road broken in four spots along Station Road.',
                'photos': four_photos,
            },
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(ok_res.status_code, 200)
        issue_id = ok_res.json()['issue_id']
        issue = Issue.objects.get(id=issue_id)
        self.assertEqual(IssueImage.objects.filter(issue=issue).count(), 4)
        self.assertTrue(bool(issue.photo))

        # 3. Editing: 4 existing + 2 new = 6 (> 5) must be rejected without modifying images
        edit_url = reverse('edit_issue', args=[issue.id])
        two_more = [self._make_jpeg('extra1.jpg'), self._make_jpeg('extra2.jpg')]
        edit_over = self.client.post(
            edit_url,
            {
                'description': issue.description,
                'photos': two_more,
            },
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(edit_over.status_code, 400)
        self.assertTrue(edit_over.json().get('max_images_exceeded'))
        self.assertEqual(IssueImage.objects.filter(issue=issue).count(), 4)

        # 4. Editing: remove 1 existing image + upload 2 new images -> 3 + 2 = 5/5 succeeds!
        first_img_id = IssueImage.objects.filter(issue=issue).first().id
        two_valid = [self._make_jpeg('rep1.jpg'), self._make_jpeg('rep2.jpg')]
        edit_ok = self.client.post(
            edit_url,
            {
                'description': 'Updated description with 5 verified photos.',
                'remove_image_ids': str(first_img_id),
                'photos': two_valid,
            },
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(edit_ok.status_code, 200)
        self.assertEqual(edit_ok.json()['image_count'], 5)
        self.assertEqual(IssueImage.objects.filter(issue=issue).count(), 5)

        # 5. Another user cannot edit this report (403)
        other_client = Client()
        other_client.force_login(self.voter)
        forbidden = other_client.post(
            edit_url,
            {'description': 'Unauthorized edit'},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(forbidden.status_code, 403)

    def test_slideshow_modes_placeholder_single_and_multi_image_carousel(self):
        """
        Verifies:
        - 0 images: clean placeholder (no broken img, no carousel arrows)
        - 1 image: normal single image display (no prev/next arrows, no 1/1 counter)
        - Multiple images (4): carousel with prev/next arrows, indicators, and '1/4' counter
        """
        from issues.models import IssueImage

        # Case 0: No images
        no_img_issue = Issue.objects.create(
            title="No Image Drainage Issue",
            description="Blocked storm drain reported via GPS.",
            category="Waterlogging",
            ward=self.ward,
        )
        res_empty = self.client.get(reverse('category_issues', args=['Waterlogging']))
        self.assertContains(res_empty, 'report-media-placeholder')
        self.assertContains(res_empty, 'No photo attached')
        self.assertNotContains(res_empty, 'data-carousel-prev')

        # Case 1: Single image
        one_img_issue = Issue.objects.create(
            title="Single Photo Streetlight",
            description="One streetlight pole leaning.",
            category="Streetlight",
            ward=self.ward,
        )
        IssueImage.objects.create(issue=one_img_issue, image=self._make_jpeg('single.jpg'), order=0)
        res_single = self.client.get(reverse('category_issues', args=['Streetlight']))
        self.assertContains(res_single, 'report-single-media')
        self.assertNotContains(res_single, 'data-carousel-prev')
        self.assertNotContains(res_single, '1/1')

        # Case 2: Multiple images (4 photos -> '1/4' counter + arrows + 4 dots on card AND detail page)
        multi_issue = Issue.objects.create(
            title="Four Photo Footpath Obstruction",
            description="Broken slabs across four consecutive blocks.",
            category="Footpath",
            ward=self.ward,
        )
        for idx in range(4):
            IssueImage.objects.create(
                issue=multi_issue,
                image=self._make_jpeg(f'multi_{idx}.jpg', (80 + idx * 15, 100, 120)),
                order=idx,
            )

        res_multi_card = self.client.get(reverse('category_issues', args=['Footpath']))
        self.assertContains(res_multi_card, 'data-carousel')
        self.assertContains(res_multi_card, 'data-carousel-prev')
        self.assertContains(res_multi_card, 'data-carousel-next')
        self.assertContains(res_multi_card, '1/4')
        self.assertContains(res_multi_card, 'data-carousel-dot="3"')

        res_multi_detail = self.client.get(reverse('issue_detail', args=[multi_issue.id]))
        self.assertContains(res_multi_detail, 'data-carousel')
        self.assertContains(res_multi_detail, '1/4')
        self.assertContains(res_multi_detail, 'image-lightbox-modal')

    def test_mandatory_proof_side_by_side_and_connected_notifications(self):
        with translation.override('en'):
            reporter = CustomUser.objects.create_user(username='rep_cit', password='Password123!', role='CITIZEN')
            voter = CustomUser.objects.create_user(username='vot_cit', password='Password123!', role='CITIZEN')
            follower = CustomUser.objects.create_user(username='fol_cit', password='Password123!', role='CITIZEN')
            official = CustomUser.objects.create_user(
                username='res_off',
                password='Password123!',
                role='OFFICIAL',
                assigned_ward=self.ward,
                is_official_approved=True,
                is_verified=True,
            )

            before_img = self._make_jpeg('before.jpg', (140, 80, 70))
            issue = Issue.objects.create(
                title="Broken Bridge Railing at Goalchamot",
                description="Dangerous exposed edge on main bridge.",
                category="Bridge",
                ward=self.ward,
                reporter=reporter,
                photo=before_img,
                status="In Progress",
            )
            IssueImage.objects.create(issue=issue, image=issue.photo.name, order=0)
            IssueFollow.objects.create(issue=issue, user=follower)

            # Registered voter upvotes
            voter_client = Client(HTTP_ACCEPT_LANGUAGE='en')
            voter_client.force_login(voter)
            voter_client.post(reverse('api_vote_issue', args=[issue.id]), {'vote_type': 'up'})

            # Guest voter upvotes
            guest_client = Client(HTTP_ACCEPT_LANGUAGE='en')
            guest_client.post(reverse('api_vote_issue', args=[issue.id]), {'vote_type': 'up'})

            # 1. Official attempts Resolved WITHOUT proof photo -> blocked & 0 notifications
            off_client = Client(HTTP_ACCEPT_LANGUAGE='en')
            off_client.force_login(official)
            res_missing = off_client.post(
                reverse('update_issue_status', args=[issue.id]),
                {'status': 'Resolved', 'resolution_notes': 'Attempt without photo'},
                follow=True,
            )
            self.assertContains(res_missing, 'mandatory when marking an issue as Resolved')
            issue.refresh_from_db()
            self.assertEqual(issue.status, 'In Progress')
            self.assertEqual(IssueNotification.objects.filter(issue=issue).count(), 0)

            # 2. Official marks Resolved WITH proof photo -> succeeds & notifies connected users
            after_img = self._make_jpeg('after.jpg', (40, 150, 95))
            res_ok = off_client.post(
                reverse('update_issue_status', args=[issue.id]),
                {
                    'status': 'Resolved',
                    'resolution_notes': 'Steel railing welded and repainted.',
                    'resolution_proof_photo': after_img,
                },
                follow=True,
            )
            self.assertEqual(res_ok.status_code, 200)
            issue.refresh_from_db()
            self.assertEqual(issue.status, 'Resolved')
            self.assertTrue(bool(issue.resolution_proof_photo))

            # 3. Side-by-side problem + solved proof rendered on both detail page and category card
            self.assertContains(res_ok, 'issue-evidence-grid--dual')
            self.assertContains(res_ok, 'Municipal Resolution Proof')
            en_client = Client(HTTP_ACCEPT_LANGUAGE='en')
            res_cat = en_client.get(reverse('category_issues', args=['Bridge']))
            self.assertContains(res_cat, 'report-dual-proof')
            self.assertContains(res_cat, 'Solved Proof')

            # 4. Connected users (reporter, voter, follower, guest voter) all received an alert
            for connected_user in (reporter, voter, follower):
                self.assertTrue(
                    IssueNotification.objects.filter(
                        issue=issue, recipient_user=connected_user, new_status='Resolved', is_read=False
                    ).exists()
                )
            guest_sess = guest_client.session.session_key
            self.assertTrue(
                IssueNotification.objects.filter(
                    issue=issue, recipient_contact=f"session:{guest_sess}", new_status='Resolved', is_read=False
                ).exists()
            )

            # 5. Reporter sees the alert banner on next page view and can dismiss it
            rep_client = Client(HTTP_ACCEPT_LANGUAGE='en')
            rep_client.force_login(reporter)
            rep_home = rep_client.get(reverse('index'))
            self.assertContains(rep_home, 'solved-alerts-banner')
            self.assertContains(rep_home, '1 problem you are connected to has been solved!')

            rep_notif = IssueNotification.objects.get(issue=issue, recipient_user=reporter)
            res_dismiss = rep_client.post(
                reverse('api_mark_notification_read', args=[rep_notif.id]),
                HTTP_X_REQUESTED_WITH='XMLHttpRequest',
            )
            self.assertEqual(res_dismiss.status_code, 200)
            self.assertEqual(res_dismiss.json()['unread_count'], 0)
            rep_notif.refresh_from_db()
            self.assertTrue(rep_notif.is_read)

