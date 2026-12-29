import os
from django.core.wsgi import get_wsgi_application

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'fix_my_city.settings')

application = get_wsgi_application()


def _bootstrap_vercel_ephemeral_db():
    """
    When running on Vercel without an external DATABASE_URL, initialize and seed
    the writable /tmp SQLite database once per cold start so all pages load cleanly.
    """
    from django.conf import settings
    if not getattr(settings, 'USE_VERCEL_EPHEMERAL_SQLITE', False):
        return
    try:
        from django.core.management import call_command
        from issues.management.commands.seed_demo import attach_demo_media
        from issues.models import IssueImage, Ward

        call_command('migrate', '--noinput', verbosity=0)
        if not Ward.objects.exists():
            call_command('seed_demo', count=24, no_clear=True, verbosity=0)
        elif not IssueImage.objects.exists():
            attach_demo_media()
    except Exception:
        pass


_bootstrap_vercel_ephemeral_db()

app = application
