# Fix My City — Bangladesh Civic Infrastructure Issue Tracker 🇧🇩

A Django civic-infrastructure reporting, verification, and municipal triage platform focused on Faridpur Zilla, Bangladesh. Citizens report broken roads, bridges, streetlights, water leaks, drainage, and sanitation hazards; municipal officials triage work orders and upload photographic proof of resolution.

---

## Core Features

1. **Two-Tier Roles & Audit Trail**:
   * **Citizen**: Reports infrastructure defects, upvotes issues, downloads statutory RTI PDF petitions, and generates social mobilization notices.
   * **Municipal Official (`/authority/dashboard/`)**: Verified officials triage issues within their assigned ward or department, update statuses, and upload resolution proof photos logged to `StatusHistory`.
2. **EXIF + Heuristic Photo Verification**:
   * Fast-approves genuine smartphone camera EXIF hardware metadata and extracts GPS coordinates while blocking AI-generated or synthetic digital art uploads.
3. **Interactive Leaflet GIS Mapping**:
   * Centered and bounded on Faridpur Zilla (`23.6070°N, 89.8429°E`) with Street/Satellite layers, "Problems Near Me" proximity search, and Nominatim reversVe geocoding.
4. **Statutory PDF Petitions & Accountability**:
   * ReportLab PDF generator under the Local Government Act 2009 & RTI Act 2009, Ward Accountability Scorecard (`/accountability/`), and Citizen/Authority Credit Score Leaderboards.

---

## Local Development Setup (SQLite + Local Media)

### 1. Clone & Create Virtual Environment
```bash
git clone https://github.com/MEhe132/Fix_my_city.git
cd Fix_my_city
python3 -m venv .venv
source .venv/bin/activate
```

### 2. Install Dependencies
```bash
pip install -r requirements.txt
```

### 3. Run Migrations & Seed Demo Data
In local development (`DEBUG=True`), the app uses local `db.sqlite3` and stores uploaded photos in `media/`:
```bash
python manage.py migrate
python manage.py seed_demo
```
*(Optional flags: `python manage.py seed_demo --count 50` or `--no-clear`.)*

### 4. Start the Development Server
```bash
python manage.py runserver
```
Open **http://127.0.0.1:8000/** in your browser.

---

## Production Deployment on Vercel (PostgreSQL + Object Storage + WhiteNoise)

Serverless functions have an ephemeral filesystem, so production deployments use **PostgreSQL** (`DATABASE_URL`), **Object Storage** (Cloudinary or S3-compatible storage such as Cloudflare R2 / AWS S3 / Supabase S3), and **WhiteNoise** (`collectstatic` via `build_files.sh`).

### 1. Required Environment Variables in Vercel Project Settings

| Variable | Example / Value | Purpose |
| :--- | :--- | :--- |
| `DEBUG` | `False` | Disables debug mode and enables production security headers/cookies |
| `SECRET_KEY` | `<long-random-50+-char-string>` | Required in production (`ImproperlyConfigured` raised if missing) |
| `ALLOWED_HOSTS` | `your-app.vercel.app,.vercel.app` | Comma-separated allowed hostnames |
| `DATABASE_URL` | `postgresql://user:pass@host:5432/dbname?sslmode=require` | Managed PostgreSQL URL (Neon, Supabase, Railway, RDS) |

### 2. Object Storage Environment Variables (Choose Option A or Option B)

#### Option A — Cloudinary (`django-cloudinary-storage`)
```env
CLOUDINARY_URL=cloudinary://<api_key>:<api_secret>@<cloud_name>
```
*(Or set `CLOUDINARY_CLOUD_NAME`, `CLOUDINARY_API_KEY`, and `CLOUDINARY_API_SECRET` individually.)*

#### Option B — S3-Compatible Storage (`django-storages[s3]`: AWS S3, Cloudflare R2, Supabase)
```env
AWS_STORAGE_BUCKET_NAME=fix-my-city-media
AWS_ACCESS_KEY_ID=<your-access-key>
AWS_SECRET_ACCESS_KEY=<your-secret-key>
AWS_S3_REGION_NAME=auto
AWS_S3_ENDPOINT_URL=https://<account-id>.r2.cloudflarestorage.com
AWS_S3_CUSTOM_DOMAIN=media.yourdomain.com
```
*(Omit `AWS_S3_ENDPOINT_URL` and `AWS_S3_CUSTOM_DOMAIN` if using standard AWS S3.)*

### 3. Build & Migrate Production Database
Vercel automatically executes `build_files.sh` (`pip install -r requirements.txt && python3 manage.py collectstatic --noinput --clear`) and routes `/static/*` + WSGI traffic via `vercel.json`.

Run migrations (and optional initial demo seed) against your production PostgreSQL database from your terminal:
```bash
DATABASE_URL="postgresql://user:pass@host:5432/dbname?sslmode=require" python manage.py migrate
DATABASE_URL="postgresql://user:pass@host:5432/dbname?sslmode=require" python manage.py seed_demo
```

---

## Automated Checks & Test Suite

```bash
python manage.py check
python manage.py test issues
```

---

## Default Demo Accounts (Created by `seed_demo`)

| Role | Username | Default Password | Notes |
| :--- | :--- | :--- | :--- |
| **Super Admin** | `admin` | `adminpassword123` (or `SEED_ADMIN_PASSWORD`) | Full Django Admin (`/admin/`) & triage access |
| **Municipal Official** | `faridpur_official_1` | `password123` (or `SEED_USER_PASSWORD`) | Approved official assigned to `Ward 01` & Road Engineering |
| **Citizen** | `faridpur_citizen_001` | `password123` (or `SEED_USER_PASSWORD`) | Verified citizen reporter |
