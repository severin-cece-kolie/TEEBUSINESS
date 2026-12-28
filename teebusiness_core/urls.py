from django.conf import settings
from django.contrib import admin
from django.http import HttpResponse
from django.urls import include, path, re_path
from django.views.decorators.cache import cache_control
from django.views.static import serve

from accounts.ratelimit import rate_limit

# The admin login does not go through accounts.views.login_view: throttle it here.
admin.site.login = rate_limit(
    'admin_login', max_attempts=10, window_minutes=15, identifier='username',
)(admin.site.login)

urlpatterns = [
    path('healthz', lambda request: HttpResponse('ok', content_type='text/plain'), name='healthz'),
    path('admin/', admin.site.urls),
    # Language switcher endpoint (sets language in session/cookie; no content URL change).
    path('i18n/', include('django.conf.urls.i18n')),
    path('', include('pages.urls')),
    path('shop/', include('shop.urls')),
    path('cart/', include('cart.urls')),
    path('account/', include('accounts.urls')),
    path('communication/', include('communication.urls')),
]

if settings.SERVE_MEDIA:
    urlpatterns.append(re_path(
        r'^media/(?P<path>.*)$',
        cache_control(public=True, max_age=604800)(serve),
        {'document_root': settings.MEDIA_ROOT},
    ))
