"""可信身份解析：登录态、真实租户、测试名单与业务角色。

身份只来自服务端会话或蓝鲸登录中间件，不接受前端传入的 tenant / user。
"""

import re
from dataclasses import dataclass
from typing import Any

from django.conf import settings
from django.http import HttpRequest

from lab.mock_data import MOCK_ALLOWLIST, MOCK_DIRECTORY

VALID_ROLES = frozenset({"viewer", "editor", "space_admin"})
TENANT_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,31}$")
MOCK_SESSION_KEY = "lab_mock_user"


class IdentityError(Exception):
    """身份或授权不满足时的可归类错误，不携带任何登录材料。"""

    def __init__(self, category: str, status: int = 401) -> None:
        super().__init__(category)
        self.category = category
        self.status = status


@dataclass(frozen=True)
class Identity:
    """服务端已确认的当前用户身份。"""

    username: str
    stable_id: str
    display_name: str
    tenant_id: str
    roles: tuple[str, ...]
    is_mock: bool

    @property
    def masked_name(self) -> str:
        return mask_identity(self.display_name or self.username)

    @property
    def masked_id(self) -> str:
        return mask_identity(self.stable_id)


def mask_identity(value: str) -> str:
    """将用户名/显示名脱敏为仅可辨认的前缀。"""
    text = (value or "").strip()
    if not text:
        return "***"
    if len(text) <= 2:
        return text[0] + "***"
    return text[:2] + "***"


def _validate_tenant(tenant_id: Any) -> str:
    if not isinstance(tenant_id, str) or not tenant_id:
        raise IdentityError("tenant_missing", 403)
    if tenant_id != tenant_id.strip() or not TENANT_PATTERN.match(tenant_id):
        raise IdentityError("tenant_invalid", 403)
    return tenant_id


def _authorize_against_allowlist(
    *,
    username: str,
    tenant_id: str,
    allowlist: Any,
) -> tuple[str, ...]:
    """按测试名单校验用户名、可信租户与业务角色，返回已确认角色。"""
    if not isinstance(allowlist, dict) or not allowlist:
        raise IdentityError("allowlist_missing", 503)
    entry = allowlist.get(username)
    if not isinstance(entry, dict):
        raise IdentityError("user_not_allowed", 403)
    expected_tenant = entry.get("tenant_id")
    if expected_tenant != tenant_id:
        raise IdentityError("tenant_mismatch", 403)
    raw_roles = entry.get("roles") or []
    if not isinstance(raw_roles, list):
        raise IdentityError("role_config_invalid", 503)
    roles = tuple(sorted({role for role in raw_roles if role in VALID_ROLES}))
    if not roles:
        raise IdentityError("user_not_allowed", 403)
    return roles


def _resolve_mock_identity(request: HttpRequest) -> Identity:
    if not settings.LAB_MOCK_ALLOWED:
        raise IdentityError("mock_mode_forbidden", 503)
    key = request.session.get(MOCK_SESSION_KEY)
    if not isinstance(key, str) or key not in MOCK_DIRECTORY:
        raise IdentityError("not_authenticated", 401)
    user = MOCK_DIRECTORY[key]
    if not user.get("is_active"):
        raise IdentityError("user_disabled", 403)
    tenant_id = _validate_tenant(user.get("tenant_id"))
    roles = _authorize_against_allowlist(
        username=user["username"],
        tenant_id=tenant_id,
        allowlist=MOCK_ALLOWLIST,
    )
    return Identity(
        username=user["username"],
        stable_id=user["stable_id"],
        display_name=user["display_name"],
        tenant_id=tenant_id,
        roles=roles,
        is_mock=True,
    )


def _resolve_pmc_identity(request: HttpRequest) -> Identity:
    user = getattr(request, "user", None)
    if user is None or not getattr(user, "is_authenticated", False):
        raise IdentityError("not_authenticated", 401)
    if not getattr(user, "is_active", True):
        raise IdentityError("user_disabled", 403)
    username = getattr(user, "username", "")
    if not isinstance(username, str) or not username.strip() or username != username.strip():
        raise IdentityError("user_invalid", 403)
    tenant_id = _validate_tenant(getattr(user, "tenant_id", ""))
    roles = _authorize_against_allowlist(
        username=username,
        tenant_id=tenant_id,
        allowlist=getattr(settings, "LAB_USERS", None),
    )
    display_name = (
        getattr(user, "display_name", None)
        or getattr(user, "nickname", None)
        or username
    )
    return Identity(
        username=username,
        stable_id=f"{tenant_id}:{username}",
        display_name=str(display_name),
        tenant_id=tenant_id,
        roles=roles,
        is_mock=False,
    )


def resolve_identity(request: HttpRequest) -> Identity:
    """解析当前请求的可信身份；任何异常配置都拒绝继续。"""
    if settings.LAB_MODE == "invalid":
        raise IdentityError("mode_invalid", 503)
    if settings.LAB_MODE == "mock":
        return _resolve_mock_identity(request)
    if settings.LAB_MODE != "pmc":
        raise IdentityError("mode_invalid", 503)
    return _resolve_pmc_identity(request)


def list_directory_users() -> list[dict]:
    """返回当前模式下可信名单内的有效用户（含租户与角色）。

    只读取验收名单与本地模拟目录；不查询蓝鲸用户目录，不返回邮箱或显示名。
    """
    users: list[dict] = []

    def append_user(username: Any, tenant_id: Any, raw_roles: Any) -> None:
        if not isinstance(username, str) or not username.strip():
            return
        try:
            tenant = _validate_tenant(tenant_id)
        except IdentityError:
            return
        roles = sorted({role for role in raw_roles if role in VALID_ROLES}) if isinstance(raw_roles, list) else []
        if not roles:
            return
        users.append({"username": username, "tenant_id": tenant, "roles": roles})

    if settings.LAB_MODE == "mock":
        if not settings.LAB_MOCK_ALLOWED:
            return []
        for user in MOCK_DIRECTORY.values():
            username = user.get("username", "")
            tenant = user.get("tenant_id", "")
            if not user.get("is_active") or not tenant:
                continue
            entry = MOCK_ALLOWLIST.get(username)
            if not isinstance(entry, dict) or entry.get("tenant_id") != tenant:
                continue
            append_user(username, tenant, entry.get("roles"))
    else:
        allowlist = getattr(settings, "LAB_USERS", None)
        if isinstance(allowlist, dict):
            for username, entry in allowlist.items():
                if not isinstance(entry, dict):
                    continue
                append_user(username, entry.get("tenant_id"), entry.get("roles"))

    users.sort(key=lambda item: (item["tenant_id"], item["username"]))
    return users


def list_tenant_users(identity: Identity) -> list[dict]:
    """列出当前身份租户内可用的其他用户，供流程授权选择。"""
    return [
        {"username": user["username"], "roles": user["roles"]}
        for user in list_directory_users()
        if user["tenant_id"] == identity.tenant_id and user["username"] != identity.username
    ]


def list_all_tenant_users(identity: Identity) -> list[dict]:
    """列出所有租户内可用的其他用户，供平台管理员授权选择。"""
    return [dict(user) for user in list_directory_users() if user["username"] != identity.username]


def find_directory_user(username: Any) -> dict | None:
    """按用户名查找可信名单中的有效用户（含所属租户）。"""
    if not isinstance(username, str) or not username.strip() or username != username.strip():
        return None
    for user in list_directory_users():
        if user["username"] == username:
            return user
    return None


def is_tenant_user(identity: Identity, username: str) -> bool:
    """校验目标用户名是否为当前租户的有效用户。"""
    target = find_directory_user(username)
    return bool(target and target["tenant_id"] == identity.tenant_id)


def get_user_credential(request: HttpRequest, identity: Identity) -> str:
    """取得调用网关所需的当前用户登录凭据，仅在服务端内存中使用。

    优先使用登录中间件验证过的 bk_token Cookie；模拟模式使用固定假凭据。
    凭据不写入日志、响应或会话。
    """
    if identity.is_mock:
        return f"mock-{identity.username}-token"
    token = request.COOKIES.get("bk_token", "")
    if not isinstance(token, str) or not token.strip():
        raise IdentityError("user_credential_missing", 401)
    return token.strip()
