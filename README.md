# Fix My City

Civic infrastructure issue tracker for Faridpur Zilla, built with Django. Citizens can report local problems (potholes, broken streetlights, water leaks, drainage, sanitation, and bridge issues), upvote or downvote reports, download RTI PDF petitions, and track resolution progress. Verified municipal officials can triage reports for their ward or department and upload proof photos when work is completed.

## Features

- **Citizen & Official Roles**: Citizens submit reports, vote, generate shareable civic notices, and download RTI PDF petitions. Approved municipal officials triage ward/department issues at `/authority/dashboard/` and log updates to `StatusHistory`.
- **Photo & EXIF Verification**: Checks uploaded photos for camera EXIF metadata and GPS coordinates, and flags synthetic or AI-generated images.
- **Interactive Map**: Leaflet map bounded to Faridpur Zilla (`23.6070°N, 89.8429°E`) with street/satellite layers, nearby issue search, and reverse geocoding.
- **Accountability & Petitions**: ReportLab PDF generation (Local Government Act 2009 & RTI Act 2009), ward scorecard (`/accountability/`), and citizen/authority leaderboards.

## Local Setup

1. Clone the repository and create a virtual environment:

```bash
git clone https://github.com/MEhe132/Fix_my_city.git
cd Fix_my_city
python3 -m venv .venv
source .venv/bin/activate
```

2. Install dependencies:

```bash
pip install -r requirements.txt
```

3. Run migrations and seed sample data (uses `db.sqlite3` and local `media/` when `DEBUG=True`):

```bash
python manage.py migrate
python manage.py seed_demo
```

Optional flags for seeding: `python manage.py seed_demo --count 50` or `--no-clear`.

4. Start the development server:

```bash
python manage.py runserver
```

Visit `http://127.0.0.1:8000/`.

## Deployment (Vercel)

Because serverless functions have an ephemeral filesystem, production uses PostgreSQL (`DATABASE_URL`), external object storage (Cloudinary or S3-compatible storage), and WhiteNoise (`collectstatic` via `build_files.sh`).

### Environment Variables

| Variable | Example | Description |
| :--- | :--- | :--- |
| `DEBUG` | `False` | Disables debug mode and enables production security settings |
| `SECRET_KEY` | `<random-50+-char-string>` | Required in production |
| `ALLOWED_HOSTS` | `your-app.vercel.app,.vercel.app` | Comma-separated allowed hostnames |
| `DATABASE_URL` | `postgresql://user:pass@host:5432/dbname?sslmode=require` | Managed PostgreSQL connection URL |

### Media Storage (pick one)

**Cloudinary:**
```env
CLOUDINARY_URL=cloudinary://<api_key>:<api_secret>@<cloud_name>
```
(Or set `CLOUDINARY_CLOUD_NAME`, `CLOUDINARY_API_KEY`, and `CLOUDINARY_API_SECRET` separately.)

**S3-Compatible Storage (AWS S3, Cloudflare R2, Supabase):**
```env
AWS_STORAGE_BUCKET_NAME=fix-my-city-media
AWS_ACCESS_KEY_ID=<your-access-key>
AWS_SECRET_ACCESS_KEY=<your-secret-key>
AWS_S3_REGION_NAME=auto
AWS_S3_ENDPOINT_URL=https://<account-id>.r2.cloudflarestorage.com
AWS_S3_CUSTOM_DOMAIN=media.yourdomain.com
```
Omit `AWS_S3_ENDPOINT_URL` and `AWS_S3_CUSTOM_DOMAIN` when using standard AWS S3.

### Build & Migrations

Vercel runs `build_files.sh` during builds and routes `/static/*` and WSGI traffic via `vercel.json`. You can also run migrations or seed data against your production database manually:

```bash
DATABASE_URL="postgresql://user:pass@host:5432/dbname?sslmode=require" python manage.py migrate
DATABASE_URL="postgresql://user:pass@host:5432/dbname?sslmode=require" python manage.py seed_demo
```

## Running Tests

```bash
python manage.py check
python manage.py test issues
```

## Demo Accounts

Created by `python manage.py seed_demo`:

| Role | Username | Default Password | Notes |
| :--- | :--- | :--- | :--- |
| Super Admin | `admin` | `adminpassword123` (or `SEED_ADMIN_PASSWORD`) | Django Admin (`/admin/`) and full triage access |
| Municipal Official | `faridpur_official_1` | `password123` (or `SEED_USER_PASSWORD`) | Assigned to Ward 01, Road Engineering |
| Citizen | `faridpur_citizen_001` | `password123` (or `SEED_USER_PASSWORD`) | Verified citizen account |
