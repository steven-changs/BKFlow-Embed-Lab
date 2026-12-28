"""默认 Django 配置。

模式约定：
- LAB_MODE=mock：本地模拟模式，仅在非平台环境中允许使用模拟身份与模拟网关；
- LAB_MODE=pmc：真实 PMC 实测模式，必须接入平台统一登录与真实网关配置。
"""

import json
import os
from urllib.parse import urlparse

from config import APP_CODE, APP_ID, APP_TOKEN, BASE_DIR, BK_URL, RUN_VER, SECRET_KEY

# ---------- 基础 ----------
DEBUG = os.getenv("DJANGO_DEBUG", "false").lower() == "true"

ALLOWED_HOSTS = [host.strip() for host in os.getenv("DJANGO_ALLOWED_HOSTS", "*").split(",") if host.strip()]

IN_PLATFORM = bool(os.getenv("BKPAAS_ENVIRONMENT") or os.getenv("BKPAAS_APP_ID"))
IS_LOCAL = not IN_PLATFORM
APP_CODE = APP_CODE
APP_ID = APP_ID
APP_TOKEN = APP_TOKEN
BK_APP_CODE = APP_CODE
BK_APP_SECRET = APP_TOKEN
BK_URL = BK_URL
RUN_VER = RUN_VER
LAB_MODE = (os.getenv("LAB_MODE", "").strip().lower() or ("pmc" if IN_PLATFORM else "mock"))
if LAB_MODE not in ("mock", "pmc"):
    LAB_MODE = "invalid"

# 模拟模式与平台严格隔离：平台环境中声明的 mock 模式会被视为不安全配置。
LAB_MOCK_ALLOWED = LAB_MODE == "mock" and not IN_PLATFORM

# ---------- 应用 ----------
INSTALLED_APPS = [
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "lab.apps.LabConfig",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "lab.middleware.LabSecurityHeadersMiddleware",
    "lab.middleware.LabCacheControlMiddleware",
]

ROOT_URLCONF = "urls"
CSRF_FAILURE_VIEW = "lab.views.csrf_failure_view"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "wsgi.application"

# ---------- 蓝鲸统一登录（PMC 模式接入 BlueApps） ----------
if LAB_MODE == "pmc":
    INSTALLED_APPS = [
        "django.contrib.admin",
        "django.contrib.auth",
        "django.contrib.contenttypes",
        "django.contrib.sites",
        "django.contrib.sessions",
        "django.contrib.messages",
        "django.contrib.staticfiles",
        "blueapps.account",
        "lab.apps.LabConfig",
    ]
    SITE_ID = 1
    AUTH_USER_MODEL = "account.User"
    AUTHENTICATION_BACKENDS = [
        "blueapps.account.components.bk_token.backends.TokenBackend",
    ]
    MIDDLEWARE = [
        "blueapps.middleware.request_provider.RequestProvider",
        "django.contrib.sessions.middleware.SessionMiddleware",
        "django.middleware.common.CommonMiddleware",
        "django.middleware.csrf.CsrfViewMiddleware",
        "django.contrib.auth.middleware.AuthenticationMiddleware",
        "django.contrib.messages.middleware.MessageMiddleware",
        "django.middleware.security.SecurityMiddleware",
        "whitenoise.middleware.WhiteNoiseMiddleware",
        "blueapps.account.middlewares.LoginRequiredMiddleware",
        "lab.middleware.LabSecurityHeadersMiddleware",
        "lab.middleware.LabCacheControlMiddleware",
    ]
    TEMPLATES[0]["OPTIONS"]["context_processors"] += [
        "django.contrib.auth.context_processors.auth",
        "blueapps.template.context_processors.blue_settings",
    ]

    SITE_URL = os.getenv("BKPAAS_SUB_PATH", "/") or "/"
    if not SITE_URL.startswith("/"):
        SITE_URL = f"/{SITE_URL}"
    if not SITE_URL.endswith("/"):
        SITE_URL = f"{SITE_URL}/"
    STATIC_ROOT = BASE_DIR / "staticfiles"
    FORCE_SCRIPT_NAME = SITE_URL
    STATIC_URL = f"{SITE_URL.rstrip('/')}/static/"
    WHITENOISE_STATIC_PREFIX = "/static/"
    _bk_paas_host = (os.getenv("BK_PAAS2_URL") or BK_URL).rstrip("/")
    _bk_paas_inner_host = (os.getenv("BK_PAAS2_INNER_URL") or _bk_paas_host).rstrip("/")
    BK_PAAS_HOST = _bk_paas_host
    BK_PAAS_INNER_HOST = _bk_paas_inner_host
    BK_LOGIN_URL = (
        os.getenv("BKPAAS_LOGIN_URL") or os.getenv("BK_LOGIN_URL") or f"{_bk_paas_host}/login"
    ).rstrip("/")
    BK_LOGIN_INNER_URL = (
        os.getenv("BKPAAS_LOGIN_INNER_URL")
        or os.getenv("BK_LOGIN_INNER_URL")
        or f"{_bk_paas_inner_host}/login"
    ).rstrip("/")
    REMOTE_STATIC_URL = (
        os.getenv("BKPAAS_REMOTE_STATIC_URL") or f"{BK_URL.rstrip('/')}/static_api/"
    ).rstrip("/") + "/"
    RUN_MODE = os.getenv("RUN_MODE", "PRODUCT")
    STATIC_VERSION = os.getenv("STATIC_VERSION", "0.1.0")
    BK_DEV_URL = f"{_bk_paas_host}/app/list/"
    WEIXIN_SITE_URL = f"{SITE_URL}weixin/"
    WEIXIN_STATIC_URL = f"{SITE_URL}static/weixin/"
    WEIXIN_REMOTE_STATIC_URL = (
        os.getenv("BKPAAS_WEIXIN_REMOTE_STATIC_URL") or "https://mt.bk.tencent.com/static_api/"
    ).rstrip("/") + "/"
    IS_DISPLAY_LANGUAGE_CHANGE = "none"
    # blueapps.account 多租户登录策略通过网关访问 bk-login，需要网关 URL 模板。
    BK_COMPONENT_API_URL = os.getenv("BK_COMPONENT_API_URL", "").rstrip("/")
    BK_API_URL_TMPL = (
        os.getenv("BK_API_URL_TMPL")
        or (f"{BK_COMPONENT_API_URL}/{{api_name}}" if BK_COMPONENT_API_URL else "")
    ).rstrip("/")
    CACHES = {
        "default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"},
        "login_db": {"BACKEND": "django.core.cache.backends.db.DatabaseCache", "LOCATION": "account_cache"},
    }
    SESSION_COOKIE_NAME = f"{APP_CODE}_sessionid"
    # blueapps.account 迁移及登录框架依赖的设置项
    BLUEAPPS_ENABLE_DB_ENCRYPTION = False
    INIT_SUPERUSER = [
        name.strip() for name in os.getenv("INIT_SUPERUSER", "").split(",") if name.strip()
    ]
    CSRF_COOKIE_NAME = f"{APP_CODE}_csrftoken"
    LOGIN_CACHE_EXPIRED = int(os.getenv("LOGIN_CACHE_EXPIRED", "60"))
else:
    STATIC_URL = "/static/"

STATIC_ROOT = BASE_DIR / "staticfiles"

# ---------- 数据库 ----------
_database_config = None
if LAB_MODE == "pmc":
    try:
        from blueapps.conf.database import get_default_database_config_dict

        _database_config = get_default_database_config_dict(globals())
    except Exception:  # pragma: no cover - 平台外自检时回退 SQLite
        _database_config = None

DATABASES = {
    "default": _database_config
    or {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / "db.sqlite3",
    }
}

# ---------- 会话与安全 ----------
CSRF_COOKIE_HTTPONLY = False
CSRF_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_HTTPONLY = True
X_FRAME_OPTIONS = None
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "no-referrer"

if LAB_MODE == "pmc":
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    # 平台容器位于 HTTPS 入口代理之后，依据代理头识别原始 HTTPS 请求。
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    _csrf_origins = [
        origin.strip() for origin in os.getenv("LAB_CSRF_TRUSTED_ORIGINS", "").split(",") if origin.strip()
    ]
    _bk_url_origin = urlparse(BK_URL)
    if _bk_url_origin.scheme in ("http", "https") and _bk_url_origin.netloc:
        _csrf_origins.append(f"{_bk_url_origin.scheme}://{_bk_url_origin.netloc}")
    if _bk_url_origin.netloc:
        # 平台入口代理可能不向 Django 传递原始 https 协议，同时信任同主机两种协议。
        _csrf_origins.extend(
            [
                f"http://{_bk_url_origin.netloc}",
                f"https://{_bk_url_origin.netloc}",
            ]
        )
    CSRF_TRUSTED_ORIGINS = sorted(set(_csrf_origins))

LANGUAGE_CODE = "zh-hans"
TIME_ZONE = "Asia/Shanghai"
USE_I18N = False
USE_TZ = True

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# ---------- 日志 ----------
LOG_LEVEL = os.getenv("LAB_LOG_LEVEL", "INFO").upper()
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "standard": {"format": "%(asctime)s %(levelname)s %(name)s %(message)s"},
    },
    "handlers": {
        "console": {"class": "logging.StreamHandler", "formatter": "standard"},
    },
    "loggers": {
        "lab": {"handlers": ["console"], "level": LOG_LEVEL, "propagate": False},
        "django": {"handlers": ["console"], "level": "WARNING", "propagate": False},
    },
}


def _load_json_env(name: str, default):
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return default


# ---------- 验收台业务配置 ----------
# 真实 BKFlow 地址全部来自环境变量；不在代码中写死环境地址。
BKFLOW_SITE_URL = os.getenv("BKFLOW_SITE_URL", "").strip()
BKFLOW_GATEWAY_BASE = os.getenv("BKFLOW_GATEWAY_BASE", "").strip()
LAB_SPACE_ID = os.getenv("LAB_SPACE_ID", "").strip()
LAB_SCENARIOS = _load_json_env("LAB_SCENARIOS", None)
LAB_USERS = _load_json_env("LAB_USERS", None)
LAB_ENABLE_EDIT = os.getenv("LAB_ENABLE_EDIT", "true" if LAB_MODE == "mock" else "false").lower() == "true"
LAB_ENABLE_TASK = os.getenv("LAB_ENABLE_TASK", "true" if LAB_MODE == "mock" else "false").lower() == "true"
LAB_ENABLE_OPERATE = os.getenv("LAB_ENABLE_OPERATE", "false").lower() == "true"
LAB_ENABLE_TEMPLATE_LIST = os.getenv("LAB_ENABLE_TEMPLATE_LIST", "true").lower() == "true"
# 流程列表操作：默认关闭；仅允许指定租户的编辑角色通过流程列表页创建/复制流程、创建任务。
LAB_ENABLE_PROVISION = os.getenv("LAB_ENABLE_PROVISION", "false").lower() == "true"
LAB_PROVISION_TENANTS = [
    item.strip() for item in os.getenv("LAB_PROVISION_TENANTS", "canway,zhongjin").split(",") if item.strip()
]
LAB_PROVISION_ROLES = [
    item.strip() for item in os.getenv("LAB_PROVISION_ROLES", "editor,space_admin").split(",") if item.strip()
]
LAB_GATEWAY_TIMEOUT = float(os.getenv("LAB_GATEWAY_TIMEOUT", "10"))
# 仅本地 mock 模式可选的本地 BKFlow 页面根地址（例如 http://localhost:8000/）；
# PMC 模式忽略该变量，真实地址始终来自 HTTPS 的 BKFLOW_SITE_URL。
LAB_LOCAL_BKFLOW_URL = os.getenv("LAB_LOCAL_BKFLOW_URL", "").strip()
LAB_USER_INFO_MIN_LEN = 1
LAB_REPORT_MAX_ITEMS = int(os.getenv("LAB_REPORT_MAX_ITEMS", "100"))
LAB_FRAME_SRC_ORIGINS = [
    origin.strip() for origin in os.getenv("LAB_FRAME_SRC_ORIGINS", "").split(",") if origin.strip()
]
