from pathlib import Path
from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path, re_path
from django.utils._os import safe_join
from django.views.generic.base import RedirectView
from django.views.static import serve


def serve_media_with_demo_fallback(request, path):
    """Serve uploaded media from MEDIA_ROOT, falling back to bundled static/demo_media/."""
    try:
        candidate = Path(safe_join(str(settings.MEDIA_ROOT), path))
        if candidate.is_file():
            return serve(request, path, document_root=settings.MEDIA_ROOT)
    except ValueError:
        pass
    demo_root = settings.BASE_DIR / 'static' / 'demo_media'
    return serve(request, path, document_root=demo_root)


urlpatterns = [
    path('favicon.ico', RedirectView.as_view(url=settings.STATIC_URL + 'img/favicon.ico', permanent=True)),
    path('i18n/', include('django.conf.urls.i18n')),
    path('admin/', admin.site.urls),
    path('', include('issues.urls')),
]

if settings.DEBUG:
    urlpatterns += [
        re_path(r'^media/(?P<path>.*)$', serve_media_with_demo_fallback),
    ]
    urlpatterns += static(settings.STATIC_URL, document_root=settings.STATICFILES_DIRS[0])
elif getattr(settings, 'USE_LOCAL_MEDIA_STORAGE', False):
    urlpatterns += [
        re_path(r'^media/(?P<path>.*)$', serve_media_with_demo_fallback),
    ]

