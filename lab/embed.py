"""固定 BKFlow 画布路由拼接与来源校验。"""

import re
from urllib.parse import quote, urlparse, urlunparse

from django.conf import settings
from django.http import HttpRequest

from lab.policy import ResolvedScenario

TOKEN_PATTERN = re.compile(r"^[A-Za-z0-9_-]{16,128}$")


class EmbedError(Exception):
    """嵌入地址配置或票据格式异常。"""

    def __init__(self, category: str, status: int = 500) -> None:
        super().__init__(category)
        self.category = category
        self.status = status


def validate_site_url(url: str, *, require_https: bool = True) -> str:
    """校验站点根地址并规范化为带结尾斜杠的形式。"""
    if not isinstance(url, str) or not url.strip():
        raise EmbedError("bkflow_site_url_missing", 503)
    parsed = urlparse(url.strip())
    if require_https and parsed.scheme != "https":
        raise EmbedError("bkflow_site_url_not_https", 503)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise EmbedError("bkflow_site_url_invalid", 503)
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise EmbedError("bkflow_site_url_invalid", 503)
    path = parsed.path or "/"
    if not path.endswith("/"):
        path += "/"
    return urlunparse((parsed.scheme, parsed.netloc, path, "", "", ""))


def site_origin(url: str) -> str:
    """返回用于 CSP frame-src / form-action 的来源。"""
    try:
        normalized = validate_site_url(url, require_https=settings.LAB_MODE == "pmc")
    except EmbedError:
        return ""
    parsed = urlparse(normalized)
    return f"{parsed.scheme}://{parsed.netloc}"


def build_embed_url(request: HttpRequest, scenario: ResolvedScenario, token: str) -> str:
    """按固定模板拼接 iframe 目标地址，保留站点部署前缀与路径尾斜杠。"""
    if not isinstance(token, str) or not TOKEN_PATTERN.match(token):
        raise EmbedError("token_format_invalid", 502)
    local_url = getattr(settings, "LAB_LOCAL_BKFLOW_URL", "") if settings.LAB_MOCK_ALLOWED else ""
    if local_url:
        base = validate_site_url(local_url, require_https=False)
    elif settings.LAB_MOCK_ALLOWED:
        base = request.build_absolute_uri("/mock/")
    else:
        base = validate_site_url(getattr(settings, "BKFLOW_SITE_URL", ""), require_https=True)

    relative = scenario.path_template.format(
        resource_id=quote(scenario.resource_id, safe=""),
        space_id=quote(scenario.space_id, safe=""),
        token=quote(token, safe=""),
    )
    url = base + relative

    parsed = urlparse(url)
    base_parsed = urlparse(base)
    if parsed.scheme != base_parsed.scheme or parsed.netloc != base_parsed.netloc:
        raise EmbedError("embed_origin_mismatch", 500)
    if not parsed.path.startswith(base_parsed.path):
        raise EmbedError("embed_prefix_mismatch", 500)
    return url
