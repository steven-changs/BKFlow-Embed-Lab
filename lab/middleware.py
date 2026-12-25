"""安全响应头与禁止缓存中间件。"""

from django.conf import settings

from lab.embed import site_origin

STATIC_PREFIXES = ("/static/", "/favicon.ico")


class LabSecurityHeadersMiddleware:
    """为应用响应补充 CSP（限制 iframe 来源）与 no-referrer。"""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if "Content-Security-Policy" not in response:
            origins = {"'self'"}
            if settings.LAB_MODE == "pmc":
                origin = site_origin(getattr(settings, "BKFLOW_SITE_URL", ""))
                if origin:
                    origins.add(origin)
            elif settings.LAB_MOCK_ALLOWED:
                local_origin = site_origin(getattr(settings, "LAB_LOCAL_BKFLOW_URL", ""))
                if local_origin:
                    origins.add(local_origin)
            for origin in getattr(settings, "LAB_FRAME_SRC_ORIGINS", []):
                if isinstance(origin, str) and origin.startswith(("https://", "http://localhost")):
                    origins.add(origin)
            allowed = " ".join(sorted(origins))
            response["Content-Security-Policy"] = (
                "default-src 'self'; "
                "script-src 'self'; "
                "style-src 'self' 'unsafe-inline'; "
                "img-src 'self' data:; "
                "font-src 'self'; "
                "connect-src 'self'; "
                f"frame-src {allowed}; "
                f"form-action {allowed}; "
                "base-uri 'self'; "
                "object-src 'none'"
            )
        response["Referrer-Policy"] = "no-referrer"
        return response


class LabCacheControlMiddleware:
    """含身份、票据或诊断结果的响应一律禁止缓存。"""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        path = request.path or "/"
        if not path.startswith(STATIC_PREFIXES):
            response["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
            response["Pragma"] = "no-cache"
            response["Expires"] = "0"
        return response
