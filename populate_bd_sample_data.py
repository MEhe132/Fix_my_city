"""
Seed script for Fix My City — Faridpur Zilla, Bangladesh.
Populates Faridpur Upazilas/Wards, municipal departments, admin/official accounts,
and 100 realistic citizen issue reports across Faridpur Zilla.
"""

import os
import random
import django
from datetime import timedelta
from django.utils import timezone

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'fix_my_city.settings')
django.setup()

from issues.models import CustomUser, Ward, Department, Issue, Upvote, StatusHistory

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
    "Central Mosque Lane", "River Ghat Road", "Market Square", "Post Office More"
]

FIRST_NAMES = ["Arif", "Farzana", "Tanvir", "Sabbir", "Nusrat", "Mehedi", "Rashed", "Tania", "Imran", "Sadia", "Kamal", "Nadia", "Hasan", "Mitu", "Shakil", "Rima", "Zahid", "Sumaiya", "rafiq", "Jannat"]
LAST_NAMES = ["Ahmed", "Kabir", "Hassan", "Rahman", "Islam", "Hossain", "Chowdhury", "Sarkar", "Mollah", "Sheikh", "Biswas", "Talukder"]


def run_seed():
    random.seed(42)
    print("Clearing old seed data...")
    Upvote.objects.all().delete()
    StatusHistory.objects.all().delete()
    Issue.objects.all().delete()
    CustomUser.objects.all().delete()
    Ward.objects.all().delete()
    Department.objects.all().delete()

    print("Creating Faridpur municipal departments...")
    depts = {
        "ENG-ROADS": Department.objects.create(name="Civil Infrastructure & Road Engineering", code="ENG-ROADS", emergency_hotline="333", contact_email="roads@faridpur.gov.bd"),
        "WASA": Department.objects.create(name="Faridpur Water Supply & Sewerage", code="WASA", emergency_hotline="16162", contact_email="water@faridpur.gov.bd"),
        "WASTE-CLEAN": Department.objects.create(name="Waste Management & Sanitation", code="WASTE-CLEAN", emergency_hotline="16123", contact_email="clean@faridpur.gov.bd"),
        "ELEC-LIGHT": Department.objects.create(name="Public Electrical & Streetlighting", code="ELEC-LIGHT", emergency_hotline="333", contact_email="lights@faridpur.gov.bd"),
        "DRAINAGE": Department.objects.create(name="Stormwater Drainage & Flood Control", code="DRAINAGE", emergency_hotline="333", contact_email="drainage@faridpur.gov.bd"),
    }

    print("Creating Faridpur Zilla Wards & Upazilas...")
    wards = []
    for w_num, w_name, corp, councillor, lat, lng in FARIDPUR_WARDS:
        wards.append(Ward.objects.create(
            ward_number=w_num, name=w_name, city_corporation=corp,
            councillor_name=councillor, center_latitude=lat, center_longitude=lng,
            contact_email=f"{w_num.lower().replace(' ', '')}@faridpur.gov.bd",
            contact_phone="+880 1711-000000"
        ))

    print("Creating Admin & Official accounts...")
    CustomUser.objects.create_superuser(
        username='admin',
        email='admin@fixmycity.bd',
        password='adminpassword123',
        role='ADMIN',
        designation='Faridpur Zilla Super Administrator',
        credit_score=990
    )

    officials = []
    for idx, w in enumerate(wards[:3]):
        off = CustomUser.objects.create_user(
            username=f'faridpur_official_{idx+1}',
            first_name=w.councillor_name.split()[0],
            last_name=' '.join(w.councillor_name.split()[1:]),
            email=f'official{idx+1}@faridpur.gov.bd',
            password='password123',
            role='OFFICIAL',
            assigned_ward=w,
            assigned_department=depts["ENG-ROADS"],
            designation=f'Municipal Engineer ({w.ward_number})',
            gov_employee_id=f'FDP-ENG-2026-0{idx+1}',
            credit_score=850 + idx * 35,
            authority_prize_title='Faridpur Rapid Response Award'
        )
        officials.append(off)

    print("Creating 100 Faridpur citizen reporters & 100 issue reports...")
    statuses = ['Pending Verification', 'Under Review', 'In Progress', 'Resolved']
    severities = ['Low', 'Medium', 'High', 'Critical']
    now = timezone.now()

    for i in range(1, 101):
        fname = random.choice(FIRST_NAMES).capitalize()
        lname = random.choice(LAST_NAMES)
        full_name = f"{fname} {lname}"
        citizen = CustomUser.objects.create_user(
            username=f'faridpur_citizen_{i:03d}',
            first_name=fname,
            last_name=lname,
            email=f'citizen{i}@faridpur.bd',
            password='password123',
            role='CITIZEN',
            phone_number=f'017{random.randint(10000000, 99999999)}',
            credit_score=random.randint(120, 750),
            authority_prize_title='Faridpur Civic Vigilance Award' if i <= 10 else ''
        )

        ward = random.choice(wards)
        cat_key, cat_prefix, dept_code = random.choice(CATEGORIES)
        landmark = random.choice(LANDMARKS)
        status = random.choice(statuses)
        severity = random.choice(severities)
        upvotes = random.randint(1, 55)
        lat = round(ward.center_latitude + random.uniform(-0.018, 0.018), 6)
        lng = round(ward.center_longitude + random.uniform(-0.018, 0.018), 6)

        issue = Issue.objects.create(
            title=f"{cat_prefix} {landmark} ({ward.ward_number})",
            description=f"Reported by {full_name} near {landmark} in {ward.name}, Faridpur Zilla. Immediate municipal inspection and repair requested.",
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
            resolved_by=random.choice(officials) if status == 'Resolved' else None,
            resolved_at=(now - timedelta(days=random.randint(1, 6))) if status == 'Resolved' else None,
            reporter=citizen,
            reporter_name=full_name,
            reporter_phone=citizen.phone_number,
        )

        StatusHistory.objects.create(
            issue=issue,
            changed_by=citizen,
            old_status='Created',
            new_status=status,
            comment=f"Citizen report #{i} logged in {ward.ward_number}, Faridpur."
        )

    print("Done! Seeded 100 Faridpur Zilla reports across 9 Faridpur Wards/Upazilas.")


if __name__ == '__main__':
    run_seed()
