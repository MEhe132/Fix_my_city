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
    "ফারজানা", "নুসরাত", "তানিয়া", "সাদিয়া", "নাদিয়া", "মিতু", "রিমা",
    "সুমাইয়া", "জান্নাত", "তাসলিমা", "সুলতানা", "ফাতেমা", "আয়েশা", "সাবিনা",
}

_BN_DIGIT_TABLE = str.maketrans("0123456789", "০১২৩৪৫৬৭৮৯")


def _to_bn_digits(value) -> str:
    return str(value).translate(_BN_DIGIT_TABLE)


def is_bangla_sample_index(idx: int) -> bool:
    """Return True for ~60% of sample posts so feeds show a natural Bangla + English mix."""
    return (idx % 5) in (1, 2, 4)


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

WARD_BN_MAP = {
    "Ward 01": ("ওয়ার্ড ০১", "গোয়ালচামট ও মুজিব সড়ক, ফরিদপুর সদর"),
    "Ward 02": ("ওয়ার্ড ০২", "আলীপুর ও অম্বিকাপুর, ফরিদপুর সদর"),
    "Ward 03": ("ওয়ার্ড ০৩", "টেপাখোলা ও স্টেশন রোড, ফরিদপুর সদর"),
    "Bhanga": ("ভাঙ্গা", "ভাঙ্গা বাজার ও মহাসড়ক মোড়"),
    "Boalmari": ("বোয়ালমারী", "বোয়ালমারী পৌরসভা ও চিত্রা সেতু"),
    "Madhukhali": ("মধুখালী", "মধুখালী বাজার ও সুগার মিল রোড"),
    "Nagarkanda": ("নগরকান্দা", "নগরকান্দা সদর ও কুমার নদী সড়ক"),
    "Sadarpur": ("সদরপুর", "সদরপুর ও পদ্মা চর সড়ক"),
    "Saltha": ("সালথা", "সালথা বাজার ও বল্লভদী"),
}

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

LANDMARK_BN_MAP = {
    "Main Bazar Road": "মেইন বাজার রোড",
    "College Mor": "কলেজ মোড়",
    "Bus Stand": "বাসস্ট্যান্ড",
    "Hospital Gate": "হাসপাতাল গেট",
    "School Road": "স্কুল রোড",
    "Station Road": "স্টেশন রোড",
    "Bridge Approach": "সেতু সংযোগ সড়ক",
    "Union Parishad Road": "ইউনিয়ন পরিষদ সড়ক",
    "Central Mosque Lane": "কেন্দ্রীয় জামে মসজিদ লেন",
    "River Ghat Road": "নদীর ঘাট সড়ক",
    "Market Square": "মার্কেট চত্বর",
    "Post Office More": "পোস্ট অফিস মোড়",
}

FIRST_NAMES = [
    "Arif", "Farzana", "Tanvir", "Sabbir", "Nusrat", "Mehedi", "Rashed",
    "Tania", "Imran", "Sadia", "Kamal", "Nadia", "Hasan", "Mitu", "Shakil",
    "Rima", "Zahid", "Sumaiya", "Rafiq", "Jannat",
]
LAST_NAMES = [
    "Ahmed", "Kabir", "Hassan", "Rahman", "Islam", "Hossain",
    "Chowdhury", "Sarkar", "Mollah", "Sheikh", "Biswas", "Talukder",
]

FIRST_NAME_BN_MAP = {
    "Arif": "আরিফ", "Farzana": "ফারজানা", "Tanvir": "তানভীর", "Sabbir": "সাব্বির",
    "Nusrat": "নুসরাত", "Mehedi": "মেহেদী", "Rashed": "রাশেদ", "Tania": "তানিয়া",
    "Imran": "ইমরান", "Sadia": "সাদিয়া", "Kamal": "কামাল", "Nadia": "নাদিয়া",
    "Hasan": "হাসান", "Mitu": "মিতু", "Shakil": "শাকিল", "Rima": "রিমা",
    "Zahid": "জাহিদ", "Sumaiya": "সুমাইয়া", "Rafiq": "রফিক", "Jannat": "জান্নাত",
}
LAST_NAME_BN_MAP = {
    "Ahmed": "আহমেদ", "Kabir": "কবির", "Hassan": "হাসান", "Rahman": "রহমান",
    "Islam": "ইসলাম", "Hossain": "হোসেন", "Chowdhury": "চৌধুরী", "Sarkar": "সরকার",
    "Mollah": "মোল্লা", "Sheikh": "শেখ", "Biswas": "বিশ্বাস", "Talukder": "তালুকদার",
}
BN_TO_EN_NAME_MAP = {
    **{v: k for k, v in FIRST_NAME_BN_MAP.items()},
    **{v: k for k, v in LAST_NAME_BN_MAP.items()},
}

BN_ISSUE_TEMPLATES = {
    "Pothole": {
        "titles": [
            "{landmark} সংলগ্ন মূল সড়কে গভীর গর্ত ও ভাঙা পিচ ({ward_num})",
            "{landmark} এলাকার রাস্তায় বিপজ্জনক খানাখন্দ ও যান চলাচল ব্যাহত ({ward_num})",
        ],
        "descriptions": [
            "ফরিদপুরের {ward_name} অঞ্চলের {landmark} সংলগ্ন ব্যস্ত সড়কে বড় গর্তের সৃষ্টি হয়েছে। প্রতিদিন রিকশা, ইজিবাইক ও অ্যাম্বুলেন্স চলাচলে মারাত্মক ঝুঁকি তৈরি হচ্ছে এবং বৃষ্টি হলে গর্তে পানি জমে প্রায়ই দুর্ঘটনা ঘটছে। দ্রুত সড়কটি সংস্কারের জন্য পৌর কর্তৃপক্ষের জরুরি হস্তক্ষেপ কামনা করছি।",
            "{ward_name} এলাকার {landmark} সংলগ্ন সামনের রাস্তার পিচ ও খোওয়া উঠে গিয়ে গভীর খানাখন্দে পরিণত হয়েছে। স্কুল-কলেজগামী শিক্ষার্থী ও সাধারণ পথচারীদের যাতায়াতে চরম ভোগান্তি পোহাতে হচ্ছে। অবিলম্বে সড়ক মেরামতের ব্যবস্থা নেওয়ার অনুরোধ জানাচ্ছি।",
        ],
    },
    "Bridge": {
        "titles": [
            "{landmark} সংলগ্ন সেতুর পাটাতনে ফাটল ও ক্ষতিগ্রস্ত রেলিং ({ward_num})",
            "{landmark} এলাকার কালভার্টের ভাঙা স্ল্যাব ও ঝুঁকিপূর্ণ রেলিং ({ward_num})",
        ],
        "descriptions": [
            "{ward_name} অঞ্চলের {landmark} সংলগ্ন সেতুর কংক্রিটের পাটাতনে বড় ফাটল দেখা দিয়েছে এবং একপাশের লোহার রেলিং ভেঙে গেছে। ভারী যানবাহন ও রাতের বেলা পথচারী পারাপারে বড় ধরনের দুর্ঘটনার আশঙ্কা রয়েছে। দ্রুত প্রকৌশল পরিদর্শন ও সংস্কারের দাবি জানাচ্ছি।",
            "ফরিদপুর জেলার {ward_name} অংশে {landmark} সংলগ্ন কালভার্টের স্ল্যাব দেবে গিয়ে ঝুঁকিপূর্ণ অবস্থার সৃষ্টি হয়েছে। স্থানীয় বাসিন্দা ও যানবাহনের নিরাপত্তার স্বার্থে জরুরি ভিত্তিতে রেলিং ও স্ল্যাব মেরামত করা প্রয়োজন।",
        ],
    },
    "Streetlight": {
        "titles": [
            "{landmark} এলাকায় অচল ও হেলে পড়া রাস্তার ল্যাম্পপোস্ট ({ward_num})",
            "{landmark} সংলগ্ন সড়কে দীর্ঘদিন ধরে সড়কবাতি নষ্ট ({ward_num})",
        ],
        "descriptions": [
            "{ward_name} অঞ্চলের {landmark} এলাকায় বেশ কয়েকটি সড়কবাতি গত দুই সপ্তাহ ধরে সম্পূর্ণ অচল অবস্থায় রয়েছে এবং একটি খুঁটি বিপজ্জনকভাবে হেলে পড়েছে। সন্ধ্যার পর পুরো রাস্তা অন্ধকার হয়ে থাকায় ছিনতাই ও সড়ক দুর্ঘটনার ঝুঁকি বাড়ছে। দ্রুত ল্যাম্পপোস্ট মেরামত ও নতুন বাতি স্থাপনের অনুরোধ করছি।",
            "ফরিদপুরের {ward_name} অন্তর্গত {landmark} সংলগ্ন রাস্তায় রাতে কোনো আলো থাকে না। নারী, বয়স্ক মানুষ ও দোকানদারদের রাতে বাড়ি ফিরতে চরম নিরাপত্তাহীনতায় ভুগতে হচ্ছে। পৌর বিদ্যুৎ বিভাগের জরুরি পদক্ষেপ কামনা করছি।",
        ],
    },
    "Water Leak": {
        "titles": [
            "{landmark} সংলগ্ন পৌর পানির পাইপ ফেটে তীব্র পানির অপচয় ({ward_num})",
            "{landmark} এলাকার রাস্তায় ফাটা পাইপলাইন থেকে অনবরত পানি লিকেজ ({ward_num})",
        ],
        "descriptions": [
            "{ward_name} অঞ্চলের {landmark} সংলগ্ন মূল পানির সরবরাহ লাইন ফেটে গিয়ে প্রতিদিন হাজার হাজার লিটার বিশুদ্ধ পানি রাস্তায় গড়িয়ে নষ্ট হচ্ছে। এর ফলে আশপাশের বাসাবাড়িতে পানির চাপ কমে গেছে এবং রাস্তা কর্দমাক্ত হয়ে পড়েছে। পৌর পানি শাখার দ্রুত মেরামত প্রয়োজন।",
            "ফরিদপুরের {ward_name} অংশে {landmark} এলাকার পানির পাইপলাইনে বড় ছিদ্র হওয়ায় সড়কের ওপর পানি জমে পিচ নষ্ট হয়ে যাচ্ছে এবং আবাসিক লাইনে নোংরা পানি ঢোকার আশঙ্কা দেখা দিয়েছে। জরুরি ভিত্তিতে পাইপলাইন সংস্কারের অনুরোধ জানাচ্ছি।",
        ],
    },
    "Sanitation": {
        "titles": [
            "{landmark} সংলগ্ন স্থানে উপচে পড়া ময়লার স্তূপ ও তীব্র দুর্গন্ধ ({ward_num})",
            "{landmark} এলাকার রাস্তায় জমে থাকা আবর্জনা ও অস্বাস্থ্যকর পরিবেশ ({ward_num})",
        ],
        "descriptions": [
            "{ward_name} অঞ্চলের {landmark} সংলগ্ন খোলা জায়গায় কয়েক দিন ধরে ময়লা-আবর্জনা জমে মূল রাস্তার ওপর ছড়িয়ে পড়েছে। তীব্র দুর্গন্ধ ও মশা-মাছির উপদ্রবে পথচারী, দোকানদার এবং আশপাশের বাসিন্দাদের চলাচল অসম্ভব হয়ে পড়েছে। দ্রুত বর্জ্য অপসারণ ও নিয়মিত পরিচ্ছন্নতা কার্যক্রম নিশ্চিত করার অনুরোধ করছি।",
            "ফরিদপুরের {ward_name} এলাকার {landmark} সংলগ্ন ডাস্টবিন উপচে রাস্তায় পচনশীল বর্জ্য জমে আছে। এর ফলে ডেঙ্গু ও পানিবাহিত রোগের ঝুঁকি মারাত্মকভাবে বাড়ছে। অবিলম্বে পৌর পরিচ্ছন্নতা কর্মীদের পাঠিয়ে স্থানটি পরিষ্কার করার দাবি জানাচ্ছি।",
        ],
    },
    "Waterlogging": {
        "titles": [
            "{landmark} এলাকায় ড্রেন বন্ধ হয়ে রাস্তায় তীব্র জলাবদ্ধতা ({ward_num})",
            "{landmark} সংলগ্ন নিষ্কাশন নালা ভরাট হয়ে নোংরা পানি জমে আছে ({ward_num})",
        ],
        "descriptions": [
            "{ward_name} অঞ্চলের {landmark} সংলগ্ন পয়ঃনিষ্কাশন ড্রেন পলিথিন ও আবর্জনায় সম্পূর্ণ বন্ধ হয়ে গেছে। সামান্য বৃষ্টিতেই হাঁটুসমান নোংরা পানি রাস্তায় জমে দোকানপাট ও পথচারীদের চরম দুর্ভোগের সৃষ্টি করছে। দ্রুত ড্রেন পরিষ্কার ও পানি নিষ্কাশনের ব্যবস্থা নেওয়ার অনুরোধ জানাচ্ছি।",
            "ফরিদপুর জেলার {ward_name} এলাকার {landmark} সংলগ্ন মূল রাস্তায় ড্রেনের পানি উপচে স্থায়ী জলাবদ্ধতা তৈরি হয়েছে। নোংরা পানির কারণে যানবাহন বিকল হচ্ছে এবং পথচারীরা চর্মরোগের ঝুঁকিতে পড়ছেন। জরুরি ভিত্তিতে ড্রেনেজ লাইন সংস্কার করা প্রয়োজন।",
        ],
    },
    "Footpath": {
        "titles": [
            "{landmark} সংলগ্ন ভাঙা ফুটপাত ও ঢাকনাবিহীন খোলা ম্যানহোল ({ward_num})",
            "{landmark} এলাকার পথচারী হাঁটার রাস্তা ক্ষতিগ্রস্ত ও ঝুঁকিপূর্ণ ড্রেন ({ward_num})",
        ],
        "descriptions": [
            "{ward_name} অঞ্চলের {landmark} সংলগ্ন ফুটপাতের টাইলস ভেঙে গেছে এবং মাঝখানে একটি ম্যানহোলের ঢাকনা খোলা অবস্থায় রয়েছে। রাতে বা ভিড়ের সময় শিশু ও বয়স্ক পথচারীদের পড়ে গিয়ে গুরুতর আহত হওয়ার আশঙ্কা রয়েছে। অবিলম্বে ম্যানহোলের ঢাকনা স্থাপন ও ফুটপাত সংস্কারের অনুরোধ করছি।",
            "ফরিদপুরের {ward_name} অন্তর্গত {landmark} সংলগ্ন ফুটপাত ভেঙে হাঁটার অনুপযোগী হয়ে পড়ায় পথচারীরা বাধ্য হয়ে মূল সড়কে নেমে হাঁটছেন, ফলে যানজট ও দুর্ঘটনার ঝুঁকি বাড়ছে। দ্রুত ফুটপাতটি মেরামত করার দাবি জানাচ্ছি।",
        ],
    },
    "Other": {
        "titles": [
            "{landmark} এলাকায় ক্ষতিগ্রস্ত সরকারি সীমানা প্রাচীর ও নিরাপত্তা ঝুঁকি ({ward_num})",
            "{landmark} সংলগ্ন ঝুঁকিপূর্ণ ভাঙা দেয়াল ও জনদুর্ভোগ ({ward_num})",
        ],
        "descriptions": [
            "{ward_name} অঞ্চলের {landmark} সংলগ্ন পুরোনো সীমানা প্রাচীরের একটি বড় অংশ হেলে পড়েছে এবং যেকোনো সময় ধসে পড়ে বড় দুর্ঘটনা ঘটতে পারে। পাশ দিয়ে প্রতিদিন অসংখ্য মানুষ ও যানবাহন চলাচল করে। জননিরাপত্তার স্বার্থে দ্রুত ঝুঁকিপূর্ণ দেয়ালটি অপসারণ বা পুনর্নির্মাণের অনুরোধ জানাচ্ছি।",
            "ফরিদপুরের {ward_name} এলাকার {landmark} সংলগ্ন রাস্তার পাশের জনগুরুত্বপূর্ণ অবকাঠামো ক্ষতিগ্রস্ত হয়ে চলাচলে প্রতিবন্ধকতা সৃষ্টি করছে। বড় কোনো দুর্ঘটনা ঘটার আগেই পৌর প্রকৌশল বিভাগের জরুরি পরিদর্শন ও সংস্কার কামনা করছি।",
        ],
    },
}

BN_RESOLUTION_NOTES = [
    "পৌর প্রকৌশল ও সংস্কার দল সরেজমিনে পরিদর্শন করে জরুরি মেরামত কাজ সম্পন্ন করেছে এবং এলাকাটি জনসাধারণের নিরাপদ চলাচলের জন্য উন্মুক্ত করা হয়েছে।",
    "জরুরি কর্মীদল পাঠিয়ে সমস্যাটি স্থায়ীভাবে সমাধান করা হয়েছে এবং ওয়ার্ড কাউন্সিলর কার্যালয় থেকে কাজের মান যাচাই করা হয়েছে।",
]

EN_RESOLUTION_NOTES = [
    "Municipal engineering crew completed on-site repair and restored safe public access.",
    "Emergency field maintenance team resolved the reported defect and verified site safety.",
]


def _to_bangla_full_name(first_name: str, last_name: str, fallback: str = "সচেতন নাগরিক") -> str:
    fn = FIRST_NAME_BN_MAP.get(first_name, first_name).strip()
    ln = LAST_NAME_BN_MAP.get(last_name, last_name).strip()
    full = f"{fn} {ln}".strip()
    return full or fallback


def _to_english_full_name(first_name: str, last_name: str, fallback: str = "Verified Citizen") -> str:
    fn = BN_TO_EN_NAME_MAP.get(first_name, first_name).strip()
    ln = BN_TO_EN_NAME_MAP.get(last_name, last_name).strip()
    full = f"{fn} {ln}".strip()
    return full or fallback


def _build_sample_post_fields(idx: int, cat_key: str, cat_prefix: str, landmark_en: str, ward, first_name_en: str, last_name_en: str, status: str):
    """Build localized (Bangla or English) post text fields for a sample report."""
    if is_bangla_sample_index(idx):
        ward_num_bn, ward_name_bn = WARD_BN_MAP.get(
            ward.ward_number,
            (ward.ward_number, ward.name),
        )
        landmark_bn = LANDMARK_BN_MAP.get(landmark_en, landmark_en)
        reporter_name = _to_bangla_full_name(first_name_en, last_name_en)
        tpl = BN_ISSUE_TEMPLATES.get(cat_key, BN_ISSUE_TEMPLATES["Other"])
        variant = idx % len(tpl["titles"])
        title = tpl["titles"][variant].format(landmark=landmark_bn, ward_num=ward_num_bn)
        description = tpl["descriptions"][variant % len(tpl["descriptions"])].format(
            landmark=landmark_bn,
            ward_name=ward_name_bn,
            ward_num=ward_num_bn,
            reporter=reporter_name,
        )
        address = f"{landmark_bn}, {ward_name_bn}, ফরিদপুর"
        resolution_notes = BN_RESOLUTION_NOTES[idx % len(BN_RESOLUTION_NOTES)] if status == 'Resolved' else ''
        history_comment = f"ফরিদপুরের {ward_num_bn} এলাকা থেকে নাগরিক অভিযোগ #{_to_bn_digits(idx)} নথিভুক্ত করা হয়েছে।"
    else:
        reporter_name = _to_english_full_name(first_name_en, last_name_en)
        title = f"{cat_prefix} {landmark_en} ({ward.ward_number})"
        description = (
            f"Reported by {reporter_name} near {landmark_en} in {ward.name}, Faridpur Zilla. "
            f"Immediate municipal inspection and repair requested."
        )
        address = f"{landmark_en}, {ward.name}, Faridpur"
        resolution_notes = EN_RESOLUTION_NOTES[idx % len(EN_RESOLUTION_NOTES)] if status == 'Resolved' else ''
        history_comment = f"Citizen report #{idx} logged in {ward.ward_number}, Faridpur."

    return {
        "title": title,
        "description": description,
        "address": address,
        "reporter_name": reporter_name,
        "resolution_notes": resolution_notes,
        "history_comment": history_comment,
    }


def localize_existing_sample_posts() -> tuple[int, int]:
    """
    Convert ~60% of existing seeded sample posts (`faridpur_citizen_*`) in-place to Bangla
    while preserving IDs, photos, upvotes, and any real user-submitted posts.
    """
    cat_prefix_map = {k: p for k, p, _ in CATEGORIES}
    seeded_issues = list(
        Issue.objects.select_related('ward', 'reporter')
        .filter(reporter__username__startswith='faridpur_citizen_')
        .order_by('id')
    )
    bn_count = 0
    en_count = 0
    users_to_update = []
    histories_to_update = []

    for idx, iss in enumerate(seeded_issues, start=1):
        ward = iss.ward
        if not ward:
            continue
        # Extract original English landmark from existing address if possible, else deterministic fallback
        landmark_en = None
        if iss.address:
            first_seg = iss.address.split(',')[0].strip()
            if first_seg in LANDMARKS:
                landmark_en = first_seg
            else:
                for en_lm, bn_lm in LANDMARK_BN_MAP.items():
                    if first_seg == bn_lm:
                        landmark_en = en_lm
                        break
        if not landmark_en:
            landmark_en = LANDMARKS[(idx - 1) % len(LANDMARKS)]

        citizen = iss.reporter
        raw_fn = (citizen.first_name if citizen else '') or 'Arif'
        raw_ln = (citizen.last_name if citizen else '') or 'Ahmed'
        fn_en = BN_TO_EN_NAME_MAP.get(raw_fn, raw_fn)
        ln_en = BN_TO_EN_NAME_MAP.get(raw_ln, raw_ln)

        fields = _build_sample_post_fields(
            idx=idx,
            cat_key=iss.category,
            cat_prefix=cat_prefix_map.get(iss.category, "Civic infrastructure issue at"),
            landmark_en=landmark_en,
            ward=ward,
            first_name_en=fn_en,
            last_name_en=ln_en,
            status=iss.status,
        )

        iss.title = fields["title"]
        iss.description = fields["description"]
        iss.address = fields["address"]
        iss.reporter_name = fields["reporter_name"]
        if iss.status == 'Resolved' and not iss.resolution_notes:
            iss.resolution_notes = fields["resolution_notes"]
        elif iss.status == 'Resolved' and iss.resolution_notes in (BN_RESOLUTION_NOTES + EN_RESOLUTION_NOTES):
            iss.resolution_notes = fields["resolution_notes"]

        if citizen:
            if is_bangla_sample_index(idx):
                new_fn = FIRST_NAME_BN_MAP.get(fn_en, fn_en)
                new_ln = LAST_NAME_BN_MAP.get(ln_en, ln_en)
                new_prize = 'ফরিদপুর নাগরিক সচেতনতা সম্মাননা' if citizen.authority_prize_title else ''
            else:
                new_fn = fn_en
                new_ln = ln_en
                new_prize = 'Faridpur Civic Vigilance Award' if citizen.authority_prize_title else ''
            if (citizen.first_name, citizen.last_name, citizen.authority_prize_title) != (new_fn, new_ln, new_prize):
                citizen.first_name = new_fn
                citizen.last_name = new_ln
                citizen.authority_prize_title = new_prize
                users_to_update.append(citizen)

        for log in iss.status_logs.filter(old_status='Created'):
            log.comment = fields["history_comment"]
            histories_to_update.append(log)

        if is_bangla_sample_index(idx):
            bn_count += 1
        else:
            en_count += 1

    if seeded_issues:
        Issue.objects.bulk_update(
            seeded_issues,
            ['title', 'description', 'address', 'reporter_name', 'resolution_notes'],
        )
    if users_to_update:
        CustomUser.objects.bulk_update(
            users_to_update,
            ['first_name', 'last_name', 'authority_prize_title'],
        )
    if histories_to_update:
        StatusHistory.objects.bulk_update(histories_to_update, ['comment'])

    return bn_count, en_count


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
        parser.add_argument(
            '--localize-existing',
            action='store_true',
            help='Update existing seeded sample posts in-place with a Bangla + English mix without clearing data.',
        )

    @transaction.atomic
    def handle(self, *args, **options):
        if options.get('localize_existing'):
            bn_count, en_count = localize_existing_sample_posts()
            self.stdout.write(
                self.style.SUCCESS(
                    f"Updated existing sample posts in-place: {bn_count} in Bangla, {en_count} in English."
                )
            )
            return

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
            fname_en = rng.choice(FIRST_NAMES)
            lname_en = rng.choice(LAST_NAMES)
            use_bn = is_bangla_sample_index(i)
            fname = FIRST_NAME_BN_MAP.get(fname_en, fname_en) if use_bn else fname_en
            lname = LAST_NAME_BN_MAP.get(lname_en, lname_en) if use_bn else lname_en
            if i <= 10:
                prize = 'ফরিদপুর নাগরিক সচেতনতা সম্মাননা' if use_bn else 'Faridpur Civic Vigilance Award'
            else:
                prize = ''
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
                authority_prize_title=prize,
            ))

        if citizens_to_create:
            CustomUser.objects.bulk_create(citizens_to_create)

        citizens = list(
            CustomUser.objects.filter(username__startswith='faridpur_citizen_').order_by('username')[:count]
        )

        issues_to_create = []
        history_comments = []
        for i, citizen in enumerate(citizens, start=1):
            fn_en = BN_TO_EN_NAME_MAP.get(citizen.first_name, citizen.first_name)
            ln_en = BN_TO_EN_NAME_MAP.get(citizen.last_name, citizen.last_name)
            ward = rng.choice(wards)
            cat_key, cat_prefix, dept_code = rng.choice(CATEGORIES)
            landmark = rng.choice(LANDMARKS)
            status = rng.choice(statuses)
            severity = rng.choice(severities)
            upvotes = rng.randint(1, 55)
            lat = round(ward.center_latitude + rng.uniform(-0.018, 0.018), 6)
            lng = round(ward.center_longitude + rng.uniform(-0.018, 0.018), 6)

            fields = _build_sample_post_fields(
                idx=i,
                cat_key=cat_key,
                cat_prefix=cat_prefix,
                landmark_en=landmark,
                ward=ward,
                first_name_en=fn_en,
                last_name_en=ln_en,
                status=status,
            )
            history_comments.append(fields["history_comment"])

            issues_to_create.append(Issue(
                title=fields["title"],
                description=fields["description"],
                category=cat_key,
                severity=severity,
                ward=ward,
                department=depts[dept_code],
                latitude=lat,
                longitude=lng,
                address=fields["address"],
                verification_status='Auto-Verified (Camera EXIF)',
                ai_confidence_score=0.98,
                upvotes_count=upvotes,
                status=status,
                threshold_notified=(upvotes >= 10),
                resolved_by=rng.choice(officials) if status == 'Resolved' else None,
                resolved_at=(now - timedelta(days=rng.randint(1, 6))) if status == 'Resolved' else None,
                resolution_notes=fields["resolution_notes"],
                reporter=citizen,
                reporter_name=fields["reporter_name"],
                reporter_phone=citizen.phone_number,
            ))

        created_issues = Issue.objects.bulk_create(issues_to_create)

        histories = [
            StatusHistory(
                issue=iss,
                changed_by=iss.reporter,
                old_status='Created',
                new_status=iss.status,
                comment=history_comments[idx - 1],
            )
            for idx, iss in enumerate(created_issues, start=1)
        ]
        StatusHistory.objects.bulk_create(histories)

        attached_issues, attached_users = attach_demo_media(rng)
        bn_seeded = sum(1 for idx in range(1, len(created_issues) + 1) if is_bangla_sample_index(idx))

        self.stdout.write(
            self.style.SUCCESS(
                f"Seeded {len(created_issues)} Faridpur Zilla reports ({bn_seeded} Bangla, "
                f"{len(created_issues) - bn_seeded} English) across {len(wards)} wards/upazilas "
                f"(attached photos to {attached_issues} issues and {attached_users} users)."
            )
        )
