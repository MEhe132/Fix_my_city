import os
import shutil
from pathlib import Path
from django.core.exceptions import ImproperlyConfigured
import dj_database_url
from django.utils.translation import gettext_lazy as _

try:
    from dotenv import load_dotenv
except ImportError:
    load_dotenv = None

BASE_DIR = Path(__file__).resolve().parent.parent

if load_dotenv is not None:
    load_dotenv(BASE_DIR / '.env')

IS_VERCEL = os.environ.get('VERCEL') == '1' or os.environ.get('VERCEL_ENV') is not None
STRICT_PRODUCTION_ENV = os.environ.get('STRICT_PRODUCTION_ENV', 'False').strip().lower() in ('1', 'true', 'yes', 'on')

_default_debug = 'False' if IS_VERCEL else 'True'
DEBUG = os.environ.get('DEBUG', _default_debug).strip().lower() in ('1', 'true', 'yes', 'on')

_env_secret_key = os.environ.get('SECRET_KEY', '').strip()
if not _env_secret_key:
    if not DEBUG and STRICT_PRODUCTION_ENV:
        raise ImproperlyConfigured("SECRET_KEY environment variable must be set when STRICT_PRODUCTION_ENV is True.")
    SECRET_KEY = 'django-insecure-fix-my-city-civic-issue-tracker-key-dev-only'
else:
    SECRET_KEY = _env_secret_key

_raw_allowed_hosts = os.environ.get('ALLOWED_HOSTS', '').strip()
if _raw_allowed_hosts:
    ALLOWED_HOSTS = [h.strip() for h in _raw_allowed_hosts.split(',') if h.strip()]
elif DEBUG:
    ALLOWED_HOSTS = ['127.0.0.1', 'localhost', 'testserver']
elif IS_VERCEL:
    ALLOWED_HOSTS = ['.vercel.app', '.now.sh', '127.0.0.1', 'localhost']
else:
    ALLOWED_HOSTS = ['127.0.0.1', 'localhost']

ENABLE_DEMO_LOGIN = os.environ.get('ENABLE_DEMO_LOGIN', 'False').strip().lower() in ('1', 'true', 'yes', 'on')

UPVOTE_IP_RATE_LIMIT = int(os.environ.get('UPVOTE_IP_RATE_LIMIT', '10'))
UPVOTE_IP_RATE_WINDOW_SECONDS = int(os.environ.get('UPVOTE_IP_RATE_WINDOW_SECONDS', '60'))
MAX_UPVOTE_CREDIT_PER_ISSUE = int(os.environ.get('MAX_UPVOTE_CREDIT_PER_ISSUE', '50'))

CSRF_TRUSTED_ORIGINS = [
    'https://*.vercel.app',
    'https://*.now.sh',
    'https://*.pythonanywhere.com',
    'https://*.onrender.com',
]

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'storages',
    'issues',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.locale.LocaleMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'fix_my_city.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.template.context_processors.i18n',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'issues.context_processors.civic_notifications',
            ],
        },
    },
]

WSGI_APPLICATION = 'fix_my_city.wsgi.application'

# Database: PostgreSQL via DATABASE_URL in production; writable /tmp SQLite fallback on Vercel if unset
_database_url = os.environ.get('DATABASE_URL', '').strip()
USE_VERCEL_EPHEMERAL_SQLITE = False
if _database_url:
    DATABASES = {
        'default': dj_database_url.parse(
            _database_url,
            conn_max_age=int(os.environ.get('DB_CONN_MAX_AGE', '60')),
            conn_health_checks=True,
            ssl_require=(not DEBUG and not _database_url.startswith('sqlite')),
        )
    }
elif IS_VERCEL and not DEBUG and STRICT_PRODUCTION_ENV:
    raise ImproperlyConfigured(
        "DATABASE_URL environment variable (PostgreSQL) is required when STRICT_PRODUCTION_ENV is True."
    )
elif IS_VERCEL:
    USE_VERCEL_EPHEMERAL_SQLITE = True
    _tmp_db_path = Path('/tmp/fix_my_city.sqlite3')
    _bundled_db_path = BASE_DIR / 'db.sqlite3'
    if not _tmp_db_path.exists() and _bundled_db_path.exists():
        try:
            shutil.copyfile(_bundled_db_path, _tmp_db_path)
        except OSError:
            pass
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.sqlite3',
            'NAME': _tmp_db_path,
        }
    }
else:
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.sqlite3',
            'NAME': BASE_DIR / 'db.sqlite3',
        }
    }

AUTH_USER_MODEL = 'issues.CustomUser'

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

LANGUAGE_CODE = 'bn'
LANGUAGES = [
    ('bn', _('Bangla')),
    ('en', _('English')),
]
LOCALE_PATHS = [BASE_DIR / 'locale']
TIME_ZONE = 'Asia/Dhaka'
USE_I18N = True
USE_TZ = True

# Static Files (WhiteNoise) & Media Object Storage (Cloudinary or S3-compatible; local in DEBUG)
STATIC_URL = '/static/'
STATICFILES_DIRS = [BASE_DIR / 'static']
STATIC_ROOT = BASE_DIR / 'staticfiles'

MEDIA_URL = '/media/'
if IS_VERCEL and not (os.environ.get('AWS_STORAGE_BUCKET_NAME', '').strip() or os.environ.get('CLOUDINARY_URL', '').strip() or os.environ.get('CLOUDINARY_CLOUD_NAME', '').strip()):
    MEDIA_ROOT = Path('/tmp/fix_my_city_media')
    try:
        MEDIA_ROOT.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
else:
    MEDIA_ROOT = BASE_DIR / 'media'

_s3_bucket = os.environ.get('AWS_STORAGE_BUCKET_NAME', '').strip()
_cloudinary_url = os.environ.get('CLOUDINARY_URL', '').strip()
_cloudinary_cloud = os.environ.get('CLOUDINARY_CLOUD_NAME', '').strip()

USE_LOCAL_MEDIA_STORAGE = False
if not DEBUG and _s3_bucket:
    AWS_ACCESS_KEY_ID = os.environ.get('AWS_ACCESS_KEY_ID', '').strip()
    AWS_SECRET_ACCESS_KEY = os.environ.get('AWS_SECRET_ACCESS_KEY', '').strip()
    AWS_STORAGE_BUCKET_NAME = _s3_bucket
    AWS_S3_REGION_NAME = os.environ.get('AWS_S3_REGION_NAME', 'auto').strip()
    AWS_S3_ENDPOINT_URL = os.environ.get('AWS_S3_ENDPOINT_URL', '').strip() or None
    AWS_S3_CUSTOM_DOMAIN = os.environ.get('AWS_S3_CUSTOM_DOMAIN', '').strip() or None
    AWS_S3_FILE_OVERWRITE = False
    AWS_QUERYSTRING_AUTH = os.environ.get('AWS_QUERYSTRING_AUTH', 'False').strip().lower() in ('1', 'true', 'yes')
    _default_media_storage = {'BACKEND': 'storages.backends.s3.S3Storage'}
elif not DEBUG and (_cloudinary_url or _cloudinary_cloud):
    INSTALLED_APPS += ['cloudinary_storage', 'cloudinary']
    if _cloudinary_cloud:
        CLOUDINARY_STORAGE = {
            'CLOUD_NAME': _cloudinary_cloud,
            'API_KEY': os.environ.get('CLOUDINARY_API_KEY', '').strip(),
            'API_SECRET': os.environ.get('CLOUDINARY_API_SECRET', '').strip(),
        }
    _default_media_storage = {'BACKEND': 'cloudinary_storage.storage.MediaCloudinaryStorage'}
elif IS_VERCEL and not DEBUG and STRICT_PRODUCTION_ENV:
    raise ImproperlyConfigured(
        "Object storage must be configured on Vercel when STRICT_PRODUCTION_ENV is True "
        "(set CLOUDINARY_URL or AWS_STORAGE_BUCKET_NAME + S3 credentials)."
    )
else:
    USE_LOCAL_MEDIA_STORAGE = True
    _default_media_storage = {'BACKEND': 'django.core.files.storage.FileSystemStorage'}

STORAGES = {
    'default': _default_media_storage,
    'staticfiles': {
        # Hashed filenames in production let browsers cache static files for a year
        'BACKEND': (
            'whitenoise.storage.CompressedStaticFilesStorage' if DEBUG
            else 'whitenoise.storage.CompressedManifestStaticFilesStorage'
        ),
    },
}
WHITENOISE_MANIFEST_STRICT = False

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# Authentication redirects
LOGIN_URL = 'login'
LOGIN_REDIRECT_URL = 'index'
LOGOUT_REDIRECT_URL = 'index'

# SMTP Email Configuration (Real Gmail / Custom SMTP via .env with Console Fallback)
EMAIL_HOST = os.environ.get('EMAIL_HOST', 'smtp.gmail.com').strip() or 'smtp.gmail.com'
EMAIL_PORT = int(os.environ.get('EMAIL_PORT', '587'))
EMAIL_USE_TLS = os.environ.get('EMAIL_USE_TLS', 'True').strip().lower() in ('1', 'true', 'yes', 'on')
EMAIL_HOST_USER = os.environ.get('EMAIL_HOST_USER', '').strip()
# Strip spaces from 16-char Google App Passwords (e.g. "abcd efgh ijkl mnop" -> "abcdefghijklmnop")
EMAIL_HOST_PASSWORD = os.environ.get('EMAIL_HOST_PASSWORD', '').replace(' ', '').strip()
EMAIL_SMTP_CONFIGURED = bool(EMAIL_HOST_USER and EMAIL_HOST_PASSWORD)

if EMAIL_SMTP_CONFIGURED:
    EMAIL_BACKEND = os.environ.get(
        'EMAIL_BACKEND',
        'django.core.mail.backends.smtp.EmailBackend'
    ).strip()
else:
    EMAIL_BACKEND = os.environ.get(
        'EMAIL_BACKEND',
        'django.core.mail.backends.console.EmailBackend'
    ).strip()

DEFAULT_FROM_EMAIL = os.environ.get(
    'DEFAULT_FROM_EMAIL',
    f'Fix My City Faridpur <{EMAIL_HOST_USER}>' if EMAIL_HOST_USER else 'Fix My City Faridpur <notifications@fixmycity.bd>'
).strip()
EMAIL_VERIFICATION_LINK_MAX_AGE = int(os.environ.get('EMAIL_VERIFICATION_LINK_MAX_AGE', '3600'))
COUNCIL_CONTACT_EMAIL = os.environ.get('COUNCIL_CONTACT_EMAIL', 'authority@faridpur.gov.bd').strip()

# Cookie & Production Transport Security
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = 'Lax'
CSRF_COOKIE_SAMESITE = 'Lax'
SESSION_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SECURE = not DEBUG
SECURE_CONTENT_TYPE_NOSNIFF = True

if not DEBUG:
    SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
    # Vercel's edge proxy already enforces HTTPS; default False on Vercel avoids proxy redirect loops
    _default_ssl_redirect = 'False' if IS_VERCEL else 'True'
    SECURE_SSL_REDIRECT = os.environ.get('SECURE_SSL_REDIRECT', _default_ssl_redirect).strip().lower() in ('1', 'true', 'yes', 'on')
    SECURE_HSTS_SECONDS = int(os.environ.get('SECURE_HSTS_SECONDS', '31536000'))
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SECURE_HSTS_PRELOAD = True

