"""Per-IP / per-account throttling for sensitive endpoints."""

import hashlib
from functools import wraps

from django.conf import settings
from django.core.cache import cache
from django.http import JsonResponse
from django.shortcuts import render

from .utils import check_rate_limit

MESSAGE = 'Trop de tentatives. Patientez quelques minutes avant de réessayer.'


def hit(scope, value, limit, window_seconds):
    """Count one event for ``value``; return False once ``limit`` is exceeded."""
    if not settings.RATELIMIT_ENABLE:
        return True
    digest = hashlib.sha256(str(value).strip().lower().encode()).hexdigest()
    key = f'hit:{scope}:{digest}'
    if cache.add(key, 1, window_seconds):
        return True
    try:
        return cache.incr(key) <= limit
    except ValueError:  # expired between add() and incr()
        cache.set(key, 1, window_seconds)
        return True


def too_many(request):
    wants_json = (
        request.content_type == 'application/json'
        or request.headers.get('X-Requested-With') == 'XMLHttpRequest'
    )
    if wants_json:
        return JsonResponse({'status': 'error', 'ok': False, 'message': MESSAGE}, status=429)
    return render(request, '429.html', {'message': MESSAGE}, status=429)


def rate_limit(key, max_attempts, window_minutes, identifier=None):
    """Throttle POSTs per client IP and, optionally, per submitted field.

    ``identifier`` names a POST field (e.g. ``username``) counted across all
    IPs, so a distributed attack on a single account is slowed down too.
    """
    def decorator(view):
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            if request.method == 'POST' and settings.RATELIMIT_ENABLE:
                allowed, _, _ = check_rate_limit(request, key, max_attempts, window_minutes)
                if allowed and identifier and request.POST.get(identifier):
                    allowed = hit(key, request.POST[identifier], max_attempts, window_minutes * 60)
                if not allowed:
                    return too_many(request)
            return view(request, *args, **kwargs)
        return wrapped
    return decorator
