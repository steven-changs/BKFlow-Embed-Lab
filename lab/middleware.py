"""安全响应头与禁止缓存中间件。"""

from django.conf import settings

from lab.embed import site_origin

STATIC_PREFIXES = ("/static/", "/favicon.ico")
# 承载同源表单提交的页面需要让浏览器发送真实 Origin；no-referrer 会使 Chrome 将
# 表单 POST 的 Origin 置为 "null"，导致 Django CSRF 来源校验失败。same-origin
# 仍不会向跨站泄露 Referer，满足不向 BKFlow 等外部来源泄露页面地址的要求。
FORM_PAGE_PATHS = frozenset({"/", "/template-list/", "/mock/login/", "/mock/login/submit/"})


class LabSecurityHeadersMiddleware:
    """为应用响应补充 CSP（限制 iframe 来源）与 Referrer-Policy。"""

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
        if (request.path_info or "/") in FORM_PAGE_PATHS:
            response["Referrer-Policy"] = "same-origin"
        else:
            response["Referrer-Policy"] = "no-referrer"
        return response


class LabCacheControlMiddleware:
    """含身份、票据或诊断结果的响应一律禁止缓存。"""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        path = request.path_info or "/"
        if not path.startswith(STATIC_PREFIXES):
            response["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
            response["Pragma"] = "no-cache"
            response["Expires"] = "0"
        return response
