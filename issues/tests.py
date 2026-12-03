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
from django.test import TestCase, Client
from django.urls import reverse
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
        from django.db import IntegrityError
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
        self.assertContains(response, "Access Your Account")

        # POST login with credentials
        login_res = self.client.post(reverse('login'), {
            'role': 'CITIZEN',
            'auth_type': 'password',
            'identifier': 'citizen@test.com',
            'password': 'Password123!'
        }, follow=True)
        self.assertEqual(login_res.status_code, 200)

        # Logout
        logout_res = self.client.get(reverse('logout'), follow=True)
        self.assertEqual(logout_res.status_code, 200)
        self.assertContains(logout_res, "You have been logged out.")


class AIImageVerificationTest(TestCase):
    def test_synthetic_ai_marker_rejection(self):
        """Images containing AI prompt / generative markers must be flagged and rejected."""
        bio = io.BytesIO()
        img = Image.new('RGB', (100, 100), color=(100, 100, 100))
        img.save(bio, format='PNG')
        # Inject AI synthetic marker into binary payload
        fake_ai_bytes = bio.getvalue() + b"\x00prompt: a photorealistic road crater generated by midjourney v6"
        uploaded = SimpleUploadedFile("ai_pothole.png", fake_ai_bytes, content_type="image/png")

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
            assigned_ward=self.ward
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
        self.assertContains(response, "Browse by Problem Type")
        self.assertContains(response, "Pinned Permission Certificate")
        self.assertContains(response, "Pinned Authority Authentication")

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

