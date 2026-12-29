"""
Management command `seed_demo` — populates Faridpur Zilla wards/upazilas,
municipal departments, admin/official accounts, and realistic citizen issue reports.
Replaces the standalone populate_bd_sample_data.py script.
"""

import os
import random
import re
from datetime import timedelta
from pathlib import Path
from django.conf import settings
from django.contrib.auth.hashers import make_password
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone
from issues.models import CustomUser, Department, Issue, IssueImage, StatusHistory, Upvote, Ward

FEMALE_NAMES = {
    "farzana", "nusrat", "tania", "sadia", "nadia", "mitu", "rima",
    "sumaiya", "jannat", "taslima", "sultana", "fatema", "ayesha", "sabina",
}


def attach_demo_media(rng=None):
    """Attach bundled real photos from static/demo_media/ to seeded issues and users."""
    demo_root = Path(settings.BASE_DIR) / 'static' / 'demo_media'
    issue_dir = demo_root / 'issue_photos'
    avatar_dir = demo_root / 'profile_pictures'
    if not issue_dir.is_dir():
        return 0, 0

    if rng is None:
        rng = random.Random(42)

    cat_pools = {}
    for cat_key, _, _ in CATEGORIES:
        slug = re.sub(r'[^a-z0-9]+', '_', cat_key.lower()).strip('_')
        files = sorted(f"issue_photos/{p.name}" for p in issue_dir.glob(f"real_{slug}_*.jpg"))
        if files:
            cat_pools[cat_key] = files

    male_avatars = sorted(f"profile_pictures/{p.name}" for p in avatar_dir.glob("avatar_m_*.jpg")) if avatar_dir.is_dir() else []
    female_avatars = sorted(f"profile_pictures/{p.name}" for p in avatar_dir.glob("avatar_f_*.jpg")) if avatar_dir.is_dir() else []

    existing_img_issue_ids = set(IssueImage.objects.values_list('issue_id', flat=True))
    issues_to_update = []
    images_to_create = []
    for issue in Issue.objects.all().order_by('id'):
        pool = cat_pools.get(issue.category)
        if not pool:
            continue
        primary = pool[(issue.id - 1) % len(pool)]
        if not issue.photo:
            issue.photo.name = primary
            issues_to_update.append(issue)
        if issue.id not in existing_img_issue_ids:
            if issue.upvotes_count >= 35 and len(pool) >= 3:
                k = 3
            elif issue.upvotes_count >= 20 and len(pool) >= 2:
                k = 2
            else:
                k = 1
            chosen = [primary]
            others = [p for p in pool if p != primary]
            rng.shuffle(others)
            chosen.extend(others[: max(0, k - 1)])
            for order, rel_path in enumerate(chosen):
                images_to_create.append(IssueImage(issue=issue, image=rel_path, order=order))

    if issues_to_update:
        Issue.objects.bulk_update(issues_to_update, ['photo'])
    if images_to_create:
        IssueImage.objects.bulk_create(images_to_create)

    users_to_update = []
    m_idx = 0
    f_idx = 0
    for user in CustomUser.objects.all().order_by('role', 'id'):
        if user.profile_picture:
            continue
        first = (user.first_name or '').strip().lower()
        if first in FEMALE_NAMES and female_avatars:
            user.profile_picture.name = female_avatars[f_idx % len(female_avatars)]
            f_idx += 1
            users_to_update.append(user)
        elif male_avatars:
            user.profile_picture.name = male_avatars[m_idx % len(male_avatars)]
            m_idx += 1
            users_to_update.append(user)
        elif female_avatars:
            user.profile_picture.name = female_avatars[f_idx % len(female_avatars)]
            f_idx += 1
            users_to_update.append(user)

    if users_to_update:
        CustomUser.objects.bulk_update(users_to_update, ['profile_picture'])

    return len(issues_to_update), len(users_to_update)

FARIDPUR_WARDS = [
    ("Ward 01", "Goalchamot & Mujib Sarak, Faridpur Sadar", "Faridpur Pourashava", "Md. Shamsul Alam", 23.6070, 89.8429),
    ("Ward 02", "Alipur & Ambikapur, Faridpur Sadar", "Faridpur Pourashava", "Kazi Tariqul Islam", 23.6145, 89.8350),
    ("Ward 03", "Tepakhola & Station Road, Faridpur Sadar", "Faridpur Pourashava", "Md. Nurul Islam", 23.5980, 89.8520),
    ("Bhanga", "Bhanga Bazar & Highway Junction", "Bhanga Upazila", "Md. Shahjahan Mia", 23.3850, 89.9850),
    ("Boalmari", "Boalmari Pourashava & Chitra Bridge", "Boalmari Upazila", "Md. Selimuzzaman", 23.5320, 89.6850),
    ("Madhukhali", "Madhukhali Bazar & Sugar Mill Road", "Madhukhali Upazila", "Md. Kamrul Hasan", 23.5390, 89.6310),
    ("Nagarkanda", "Nagarkanda Sadar & Kumar River Road", "Nagarkanda Upazila", "Md. Rezaul Karim", 23.4130, 89.8880),
    ("Sadarpur", "Sadarpur & Padma Char Road", "Sadarpur Upazila", "Md. Abdur Rahim", 23.4760, 90.0320),
    ("Saltha", "Saltha Bazar & Ballavdi", "Saltha Upazila", "Md. Wahiduzzaman", 23.4550, 89.7650),
]

CATEGORIES = [
    ("Pothole", "Deep crater and broken asphalt on", "ENG-ROADS"),
    ("Bridge", "Cracked deck and damaged railing on", "ENG-ROADS"),
    ("Streetlight", "Non-operational leaning streetlight pole at", "ELEC-LIGHT"),
    ("Water Leak", "Burst municipal water pipeline leaking at", "WASA"),
    ("Sanitation", "Overflowing garbage dump beside", "WASTE-CLEAN"),
    ("Waterlogging", "Blocked storm drain causing waterlogging at", "DRAINAGE"),
    ("Footpath", "Broken sidewalk tiles and open manhole near", "ENG-ROADS"),
    ("Other", "Damaged public boundary wall and hazard at", "ENG-ROADS"),
]

LANDMARKS = [
    "Main Bazar Road", "College Mor", "Bus Stand", "Hospital Gate",
    "School Road", "Station Road", "Bridge Approach", "Union Parishad Road",
    "Central Mosque Lane", "River Ghat Road", "Market Square", "Post Office More",
]

FIRST_NAMES = [
    "Arif", "Farzana", "Tanvir", "Sabbir", "Nusrat", "Mehedi", "Rashed",
    "Tania", "Imran", "Sadia", "Kamal", "Nadia", "Hasan", "Mitu", "Shakil",
    "Rima", "Zahid", "Sumaiya", "Rafiq", "Jannat",
]
LAST_NAMES = [
    "Ahmed", "Kabir", "Hassan", "Rahman", "Islam", "Hossain",
    "Chowdhury", "Sarkar", "Mollah", "Sheikh", "Biswas", "Talukder",
]


class Command(BaseCommand):
    help = "Seed Faridpur Zilla wards, municipal departments, accounts, and demo civic issues."

    def add_arguments(self, parser):
        parser.add_argument(
            '--count',
            type=int,
            default=100,
            help='Number of citizen issue reports to generate (default: 100).',
        )
        parser.add_argument(
            '--no-clear',
            action='store_true',
            help='Keep existing records instead of clearing old demo data first.',
        )

    @transaction.atomic
    def handle(self, *args, **options):
        count = max(1, options['count'])
        clear_existing = not options['no_clear']
        rng = random.Random(42)

        if clear_existing:
            self.stdout.write("Clearing existing demo records...")
            Upvote.objects.all().delete()
            StatusHistory.objects.all().delete()
            Issue.objects.all().delete()
            CustomUser.objects.all().delete()
            Ward.objects.all().delete()
            Department.objects.all().delete()

        self.stdout.write("Creating Faridpur municipal departments...")
        dept_specs = [
            ("ENG-ROADS", "Civil Infrastructure & Road Engineering", "333", "roads@faridpur.gov.bd"),
            ("WASA", "Faridpur Water Supply & Sewerage", "16162", "water@faridpur.gov.bd"),
            ("WASTE-CLEAN", "Waste Management & Sanitation", "16123", "clean@faridpur.gov.bd"),
            ("ELEC-LIGHT", "Public Electrical & Streetlighting", "333", "lights@faridpur.gov.bd"),
            ("DRAINAGE", "Stormwater Drainage & Flood Control", "333", "drainage@faridpur.gov.bd"),
        ]
        depts = {}
        for code, name, hotline, email in dept_specs:
            dept, _ = Department.objects.update_or_create(
                code=code,
                defaults={'name': name, 'emergency_hotline': hotline, 'contact_email': email},
            )
            depts[code] = dept

        self.stdout.write("Creating Faridpur Zilla Wards & Upazilas...")
        wards = []
        for w_num, w_name, corp, councillor, lat, lng in FARIDPUR_WARDS:
            ward, _ = Ward.objects.update_or_create(
                ward_number=w_num,
                defaults={
                    'name': w_name,
                    'city_corporation': corp,
                    'councillor_name': councillor,
                    'center_latitude': lat,
                    'center_longitude': lng,
                    'contact_email': f"{w_num.lower().replace(' ', '')}@faridpur.gov.bd",
                    'contact_phone': "+880 1711-000000",
                },
            )
            wards.append(ward)

        admin_pwd = os.environ.get('SEED_ADMIN_PASSWORD', 'adminpassword123')
        user_pwd_hash = make_password(os.environ.get('SEED_USER_PASSWORD', 'password123'))

        self.stdout.write("Creating Admin & Official accounts...")
        if not CustomUser.objects.filter(username='admin').exists():
            CustomUser.objects.create_superuser(
                username='admin',
                email='admin@fixmycity.bd',
                password=admin_pwd,
                role='ADMIN',
                designation='Faridpur Zilla Super Administrator',
                is_official_approved=True,
                is_verified=True,
                credit_score=990,
            )

        officials = []
        for idx, w in enumerate(wards[:3]):
            username = f'faridpur_official_{idx + 1}'
            parts = w.councillor_name.split()
            off, _ = CustomUser.objects.update_or_create(
                username=username,
                defaults={
                    'first_name': parts[0],
                    'last_name': ' '.join(parts[1:]),
                    'email': f'official{idx + 1}@faridpur.gov.bd',
                    'password': user_pwd_hash,
                    'role': 'OFFICIAL',
                    'assigned_ward': w,
                    'assigned_department': depts["ENG-ROADS"],
                    'designation': f'Municipal Engineer ({w.ward_number})',
                    'gov_employee_id': f'FDP-ENG-2026-0{idx + 1}',
                    'is_official_approved': True,
                    'is_verified': True,
                    'credit_score': 850 + idx * 35,
                    'authority_prize_title': 'Faridpur Rapid Response Award',
                },
            )
            officials.append(off)

        self.stdout.write(f"Seeding {count} citizen reporters and civic issue reports...")
        statuses = ['Pending Verification', 'Under Review', 'In Progress', 'Resolved']
        severities = ['Low', 'Medium', 'High', 'Critical']
        now = timezone.now()

        existing_usernames = set(CustomUser.objects.values_list('username', flat=True))
        citizens_to_create = []
        for i in range(1, count + 1):
            uname = f'faridpur_citizen_{i:03d}'
            if uname in existing_usernames:
                continue
            fname = rng.choice(FIRST_NAMES)
            lname = rng.choice(LAST_NAMES)
            citizens_to_create.append(CustomUser(
                username=uname,
                first_name=fname,
                last_name=lname,
                email=f'citizen{i}@faridpur.bd',
                password=user_pwd_hash,
                role='CITIZEN',
                phone_number=f'017{rng.randint(10000000, 99999999)}',
                is_verified=True,
                credit_score=rng.randint(120, 750),
                authority_prize_title='Faridpur Civic Vigilance Award' if i <= 10 else '',
            ))

        if citizens_to_create:
            CustomUser.objects.bulk_create(citizens_to_create)

        citizens = list(
            CustomUser.objects.filter(username__startswith='faridpur_citizen_').order_by('username')[:count]
        )

        issues_to_create = []
        for i, citizen in enumerate(citizens, start=1):
            full_name = f"{citizen.first_name} {citizen.last_name}".strip() or citizen.username
            ward = rng.choice(wards)
            cat_key, cat_prefix, dept_code = rng.choice(CATEGORIES)
            landmark = rng.choice(LANDMARKS)
            status = rng.choice(statuses)
            severity = rng.choice(severities)
            upvotes = rng.randint(1, 55)
            lat = round(ward.center_latitude + rng.uniform(-0.018, 0.018), 6)
            lng = round(ward.center_longitude + rng.uniform(-0.018, 0.018), 6)

            issues_to_create.append(Issue(
                title=f"{cat_prefix} {landmark} ({ward.ward_number})",
                description=(
                    f"Reported by {full_name} near {landmark} in {ward.name}, Faridpur Zilla. "
                    f"Immediate municipal inspection and repair requested."
                ),
                category=cat_key,
                severity=severity,
                ward=ward,
                department=depts[dept_code],
                latitude=lat,
                longitude=lng,
                address=f"{landmark}, {ward.name}, Faridpur",
                verification_status='Auto-Verified (Camera EXIF)',
                ai_confidence_score=0.98,
                upvotes_count=upvotes,
                status=status,
                threshold_notified=(upvotes >= 10),
                resolved_by=rng.choice(officials) if status == 'Resolved' else None,
                resolved_at=(now - timedelta(days=rng.randint(1, 6))) if status == 'Resolved' else None,
                reporter=citizen,
                reporter_name=full_name,
                reporter_phone=citizen.phone_number,
            ))

        created_issues = Issue.objects.bulk_create(issues_to_create)

        histories = [
            StatusHistory(
                issue=iss,
                changed_by=iss.reporter,
                old_status='Created',
                new_status=iss.status,
                comment=f"Citizen report #{idx} logged in {iss.ward.ward_number}, Faridpur.",
            )
            for idx, iss in enumerate(created_issues, start=1)
        ]
        StatusHistory.objects.bulk_create(histories)

        attached_issues, attached_users = attach_demo_media(rng)

        self.stdout.write(
            self.style.SUCCESS(
                f"Seeded {len(created_issues)} Faridpur Zilla reports across {len(wards)} wards/upazilas "
                f"(attached photos to {attached_issues} issues and {attached_users} users)."
            )
        )
