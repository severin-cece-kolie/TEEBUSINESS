"""Security headers. Throttling lives in accounts.ratelimit."""

from django.conf import settings


class SecurityHeadersMiddleware:
    """
    Middleware to add security headers to all responses.
    """
    
    def __init__(self, get_response):
        self.get_response = get_response
    
    def __call__(self, request):
        response = self.get_response(request)
        
        # Add security headers
        response['X-Content-Type-Options'] = 'nosniff'
        response['X-Frame-Options'] = 'DENY'
        response['Referrer-Policy'] = 'strict-origin-when-cross-origin'
        response['Permissions-Policy'] = 'geolocation=(), microphone=(), camera=()'

        # Content-Security-Policy (Django 5.2 has no native setting).
        csp = getattr(settings, 'CONTENT_SECURITY_POLICY', '')
        if csp and 'Content-Security-Policy' not in response:
            response['Content-Security-Policy'] = csp
        
        # Some hosts terminate TLS without telling Django, in which case
        # SecurityMiddleware stays silent: emit HSTS here from the same settings.
        if settings.SECURE_HSTS_SECONDS and 'Strict-Transport-Security' not in response:
            value = f'max-age={settings.SECURE_HSTS_SECONDS}'
            if settings.SECURE_HSTS_INCLUDE_SUBDOMAINS:
                value += '; includeSubDomains'
            if settings.SECURE_HSTS_PRELOAD:
                value += '; preload'
            response['Strict-Transport-Security'] = value

        return response
