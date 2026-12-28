"""BKFlow 网关客户端：真实网关调用、响应校验与本地模拟实现。

只访问配置的固定网关根地址，不跟随重定向，不记录请求头、票据或原始响应。
"""

import hashlib
import json
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlparse

import requests
from django.conf import settings
from django.utils.dateparse import parse_datetime

from lab.diagnostics import redact_text
from lab.mock_data import MOCK_TASKS, MOCK_TEMPLATES
from lab.policy import ResolvedScenario

logger = logging.getLogger("lab")

TOKEN_MIN_LEN = 16
TOKEN_MAX_LEN = 128


class GatewayError(Exception):
    """网关或响应校验失败的可归类错误，不携带票据与原始响应。"""

    def __init__(self, category: str, status: int = 502, http_status: int | None = None) -> None:
        super().__init__(category)
        self.category = category
        self.status = status
        self.http_status = http_status


@dataclass(frozen=True)
class TokenGrant:
    """校验通过后的资源票据；token 仅在服务端内存中传递。"""

    token: str
    expires_at: datetime
    resource_type: str
    resource_id: str
    permission_type: str
    space_id: str
    username: str


@dataclass(frozen=True)
class ProvisionResult:
    """通过固定网关接口创建的模板或任务的最小标识。"""

    resource_type: str
    resource_id: str
    space_id: str
    name: str
    tenant_id: str


def _is_valid_token(token: Any) -> bool:
    if not isinstance(token, str):
        return False
    if not (TOKEN_MIN_LEN <= len(token) <= TOKEN_MAX_LEN):
        return False
    return all(char.isalnum() or char in "-_" for char in token)


def _parse_expired_time(value: Any) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise GatewayError("gateway_expired_time_invalid", 502, 200)
    parsed = parse_datetime(value.strip())
    if parsed is None:
        raise GatewayError("gateway_expired_time_invalid", 502, 200)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def check_business_payload(payload: Any, *, target: str = "gateway") -> dict:
    """校验网关通用业务包装：HTTP 200 且 result=true、code 为 0 或 "0"。"""
    if not isinstance(payload, dict):
        raise GatewayError(f"{target}_malformed", 502, 200)
    if payload.get("result") is not True:
        raise GatewayError(f"{target}_business", 502, 200)
    code = payload.get("code")
    if code not in (0, "0"):
        raise GatewayError(f"{target}_business", 502, 200)
    data = payload.get("data")
    if not isinstance(data, dict):
        raise GatewayError(f"{target}_malformed", 502, 200)
    return data


def parse_apply_response(
    payload: Any,
    *,
    space_id: str,
    username: str,
    resource_type: str,
    resource_id: str,
    permission_type: str,
    now: datetime | None = None,
) -> TokenGrant:
    """校验 apply_token 响应并核对本人、空间、资源与有效期。

    签发响应可能不回显租户和权限，不能虚构字段；用户、空间、资源字段
    缺失或与本次请求不一致时一律拒绝，绝不拼接空票据继续导航。
    """
    data = check_business_payload(payload, target="gateway")

    token = data.get("token")
    if not isinstance(token, str) or not token:
        raise GatewayError("gateway_empty_token", 502, 200)
    if not _is_valid_token(token):
        raise GatewayError("gateway_token_invalid", 502, 200)

    returned_user = data.get("user")
    if returned_user != username:
        raise GatewayError("gateway_identity_mismatch", 502, 200)

    returned_space = data.get("space_id")
    if returned_space is None or str(returned_space) != str(space_id):
        raise GatewayError("gateway_space_mismatch", 502, 200)

    if "resource_type" in data and data.get("resource_type") != resource_type:
        raise GatewayError("gateway_resource_mismatch", 502, 200)
    if "resource_id" in data and str(data.get("resource_id")) != str(resource_id):
        raise GatewayError("gateway_resource_mismatch", 502, 200)

    expires_at = _parse_expired_time(data.get("expired_time"))
    current = now or datetime.now(timezone.utc)
    if expires_at <= current:
        raise GatewayError("gateway_token_expired", 502, 200)

    return TokenGrant(
        token=token,
        expires_at=expires_at,
        resource_type=resource_type,
        resource_id=str(resource_id),
        permission_type=permission_type,
        space_id=str(space_id),
        username=username,
    )


def parse_created_resource(
    payload: Any,
    *,
    resource_type: str,
    space_id: str,
    tenant_id: str,
    username: str,
    expected_template_id: str | None = None,
) -> ProvisionResult:
    """校验资源创建响应，只返回资源编号等最小字段。"""
    data = check_business_payload(payload, target="gateway")
    raw_id = data.get("id")
    if not isinstance(raw_id, int) or raw_id <= 0:
        raise GatewayError("gateway_resource_invalid", 502, 200)
    returned_space = data.get("space_id")
    if returned_space is not None and str(returned_space) != str(space_id):
        raise GatewayError("gateway_space_mismatch", 502, 200)
    returned_creator = data.get("creator")
    if isinstance(returned_creator, str) and returned_creator != username:
        raise GatewayError("gateway_identity_mismatch", 502, 200)
    returned_tenant = data.get("tenant_id")
    if isinstance(returned_tenant, str) and returned_tenant != tenant_id:
        raise GatewayError("gateway_tenant_mismatch", 502, 200)
    returned_template = data.get("template_id")
    if (
        expected_template_id is not None
        and returned_template is not None
        and str(returned_template) != str(expected_template_id)
    ):
        raise GatewayError("gateway_resource_mismatch", 502, 200)
    name = data.get("name") if isinstance(data.get("name"), str) else ""
    return ProvisionResult(
        resource_type=resource_type,
        resource_id=str(raw_id),
        space_id=str(space_id),
        name=name,
        tenant_id=tenant_id,
    )


def parse_updated_template(
    payload: Any,
    *,
    template_id: str,
    space_id: str,
    tenant_id: str,
) -> ProvisionResult:
    """校验更新流程响应，只返回资源编号与名称等最小字段。"""
    data = check_business_payload(payload, target="gateway")
    raw_id = data.get("id")
    if not isinstance(raw_id, int) or raw_id <= 0:
        raise GatewayError("gateway_resource_invalid", 502, 200)
    if str(raw_id) != str(template_id):
        raise GatewayError("gateway_resource_mismatch", 502, 200)
    returned_space = data.get("space_id")
    if returned_space is not None and str(returned_space) != str(space_id):
        raise GatewayError("gateway_space_mismatch", 502, 200)
    returned_tenant = data.get("tenant_id")
    if isinstance(returned_tenant, str) and returned_tenant != tenant_id:
        raise GatewayError("gateway_tenant_mismatch", 502, 200)
    name = data.get("name") if isinstance(data.get("name"), str) else ""
    return ProvisionResult(
        resource_type="TEMPLATE",
        resource_id=str(raw_id),
        space_id=str(space_id),
        name=name,
        tenant_id=tenant_id,
    )


def sanitize_template_list(data: Any, *, request_tenant: str) -> list[dict]:
    """只返回流程列表页面所需的脱敏字段，不返回流程树、配置或原始响应。"""
    if not isinstance(data, list):
        raise GatewayError("gateway_malformed", 502, 200)
    items: list[dict] = []
    for raw in data:
        if not isinstance(raw, dict):
            continue
        raw_id = raw.get("id")
        if not isinstance(raw_id, int) or raw_id <= 0:
            continue
        name = raw.get("name") if isinstance(raw.get("name"), str) else ""
        tenant = raw.get("tenant_id") if isinstance(raw.get("tenant_id"), str) else ""
        version = raw.get("version") if isinstance(raw.get("version"), str) else ""
        items.append(
            {
                "id": str(raw_id),
                "name": redact_text(name)[:128],
                "tenant": tenant[:64],
                "version": version[:64],
                "is_enabled": bool(raw.get("is_enabled")),
                "shared": bool(tenant and tenant == "system" and request_tenant != "system"),
            }
        )
    return items[:200]


def sanitize_sdk_data(
    *,
    kind: str,
    data: dict,
    resource_id: str,
    space_id: str,
    tenant_id: str,
    permission_type: str,
) -> dict:
    """仅抽取 SDK 对照允许展示的字段，不返回流程树或原始响应。"""
    resource_type = "TASK" if kind == "task_view" else "TEMPLATE"
    returned_id = data.get("id")
    returned_space = data.get("space_id")
    auth_raw = data.get("auth")
    auth = []
    if isinstance(auth_raw, list):
        auth = [item for item in auth_raw if isinstance(item, str) and len(item) <= 32][:20]

    version = ""
    task_state = ""
    template_id = None
    belonging_tenant = data.get("tenant_id") if isinstance(data.get("tenant_id"), str) else None
    explicit_draft = data.get("is_draft") if isinstance(data.get("is_draft"), bool) else None

    if kind == "task_view":
        extra = data.get("extra_info") if isinstance(data.get("extra_info"), dict) else {}
        raw_version = extra.get("template_version")
        version = raw_version if isinstance(raw_version, str) else ""
        raw_state = data.get("state")
        task_state = raw_state if isinstance(raw_state, str) else ""
        raw_template_id = extra.get("template_id")
        template_id = str(raw_template_id) if raw_template_id is not None else None
        if belonging_tenant is None and isinstance(extra.get("tenant_id"), str):
            belonging_tenant = extra["tenant_id"]
        if explicit_draft is None and isinstance(extra.get("is_draft"), bool):
            explicit_draft = extra["is_draft"]
    else:
        raw_version = data.get("version")
        version = raw_version if isinstance(raw_version, str) else ""

    published_marker = bool(version.strip())
    draft_marker = explicit_draft if explicit_draft is not None else (not published_marker)

    return {
        "ok": True,
        "resource_type": resource_type,
        "resource_id": str(returned_id) if returned_id is not None else "",
        "resource_id_matched": str(returned_id) == str(resource_id),
        "space_id_returned": str(returned_space) if returned_space is not None else None,
        "space_matched": str(returned_space) == str(space_id) if returned_space is not None else None,
        "version": version,
        "published_marker": published_marker,
        "draft_marker": draft_marker,
        "auth": auth,
        "task_state": task_state,
        "template_id": template_id,
        "belonging_tenant": belonging_tenant,
        "request_tenant": tenant_id,
        "scope": permission_type,
    }


class RealGateway:
    """真实 BKFlow 网关客户端。"""

    def __init__(self, *, app_code: str, app_secret: str, base_url: str, timeout: float) -> None:
        if not app_code or not app_secret:
            raise GatewayError("gateway_config_missing", 503)
        normalized = validate_gateway_base(base_url)
        self.app_code = app_code
        self._app_secret = app_secret
        self.base_url = normalized
        self.timeout = timeout
        self._session = requests.Session()
        self._session.trust_env = False
        self._session.max_redirects = 0

    def _headers(self, *, tenant_id: str, user_token: str, extra: dict | None = None) -> dict[str, str]:
        auth_payload = {
            "bk_app_code": self.app_code,
            "bk_app_secret": self._app_secret,
            "bk_token": user_token,
        }
        headers = {
            "X-Bkapi-Authorization": json.dumps(auth_payload, ensure_ascii=False),
            "X-Bk-Tenant-Id": tenant_id,
            "Accept": "application/json",
        }
        if extra:
            headers.update(extra)
        return headers

    @staticmethod
    def _safe_error_detail(response: Any) -> str:
        """只提取网关错误的短错误码与脱敏消息，不记录响应正文或请求头。"""
        try:
            payload = response.json()
        except Exception:  # pylint: disable=broad-except
            return ""
        if not isinstance(payload, dict):
            return ""
        error = payload.get("error") if isinstance(payload.get("error"), dict) else {}
        code = payload.get("code", error.get("code", ""))
        message = payload.get("message") or payload.get("msg") or error.get("message") or ""
        parts: list[str] = []
        if isinstance(code, (int, str)) and str(code):
            parts.append(f"code={str(code)[:32]}")
        if isinstance(message, str) and message.strip():
            parts.append(f"message={redact_text(message)}")
        return " ".join(parts)

    def _request(
        self,
        method: str,
        path: str,
        *,
        tenant_id: str,
        user_token: str,
        body: dict | None = None,
        extra_headers: dict | None = None,
    ) -> tuple[int, Any]:
        url = self.base_url + path.lstrip("/")
        if not url.startswith(self.base_url):
            raise GatewayError("gateway_path_invalid", 500)
        headers = self._headers(tenant_id=tenant_id, user_token=user_token, extra=extra_headers)
        try:
            response = self._session.request(
                method,
                url,
                headers=headers,
                json=body,
                timeout=self.timeout,
                allow_redirects=False,
            )
        except requests.Timeout as exc:
            raise GatewayError("gateway_timeout", 504) from exc
        except requests.RequestException as exc:
            logger.warning("gateway_request_failed category=gateway_unreachable error=%s", redact_text(exc))
            raise GatewayError("gateway_unreachable", 502) from exc

        status = response.status_code
        if 300 <= status < 400:
            raise GatewayError("gateway_unexpected_redirect", 502, status)
        if status in (401, 403):
            logger.warning("gateway_forbidden status=%s %s", status, self._safe_error_detail(response))
            raise GatewayError("gateway_forbidden", 403, status)
        if status != 200:
            logger.warning("gateway_http_error status=%s %s", status, self._safe_error_detail(response))
            raise GatewayError("gateway_http_error", 502, status)
        try:
            payload = response.json()
        except ValueError as exc:
            raise GatewayError("gateway_malformed", 502, status) from exc
        return status, payload

    def apply_token(
        self,
        scenario: ResolvedScenario,
        *,
        tenant_id: str,
        username: str,
        user_token: str,
    ) -> TokenGrant:
        """以当前用户身份申请固定资源的单项票据。"""
        return self.apply_token_for_resource(
            space_id=scenario.space_id,
            resource_type=scenario.resource_type,
            resource_id=scenario.resource_id,
            permission_type=scenario.permission_type,
            tenant_id=tenant_id,
            username=username,
            user_token=user_token,
        )

    def apply_token_for_resource(
        self,
        *,
        space_id: str,
        resource_type: str,
        resource_id: str,
        permission_type: str,
        tenant_id: str,
        username: str,
        user_token: str,
    ) -> TokenGrant:
        """为网关返回的指定资源申请票据；调用方必须先完成资源可见性校验。"""
        body = {
            "resource_type": resource_type,
            "resource_id": str(resource_id),
            "permission_type": permission_type,
        }
        _, payload = self._request(
            "POST",
            f"space/{space_id}/apply_token/",
            tenant_id=tenant_id,
            user_token=user_token,
            body=body,
        )
        return parse_apply_response(
            payload,
            space_id=str(space_id),
            username=username,
            resource_type=resource_type,
            resource_id=str(resource_id),
            permission_type=permission_type,
        )

    def list_templates(self, *, space_id: str, tenant_id: str, user_token: str) -> list[dict]:
        """获取当前租户在目标空间中可见的流程列表。"""
        _, payload = self._request(
            "GET",
            f"space/{space_id}/get_template_list/?offset=0&limit=200",
            tenant_id=tenant_id,
            user_token=user_token,
        )
        if not isinstance(payload, dict) or payload.get("result") is not True:
            raise GatewayError("gateway_business", 502, 200)
        if payload.get("code") not in (0, "0"):
            raise GatewayError("gateway_business", 502, 200)
        return sanitize_template_list(payload.get("data"), request_tenant=tenant_id)

    def sdk_check(
        self,
        scenario: ResolvedScenario,
        *,
        tenant_id: str,
        username: str,
        user_token: str,
        token: str,
    ) -> dict:
        """调用白名单 SDK 只读接口并返回脱敏核对字段。"""
        if scenario.kind == "task_view":
            path = f"sdk/task/get_task_detail/{scenario.resource_id}/"
        else:
            path = f"sdk/template/{scenario.resource_id}/"
        path = f"{path}?space_id={scenario.space_id}"
        _, payload = self._request(
            "GET",
            path,
            tenant_id=tenant_id,
            user_token=user_token,
            extra_headers={"BKFLOW-TOKEN": token},
        )
        data = check_business_payload(payload, target="sdk")
        return sanitize_sdk_data(
            kind=scenario.kind,
            data=data,
            resource_id=scenario.resource_id,
            space_id=scenario.space_id,
            tenant_id=tenant_id,
            permission_type=scenario.permission_type,
        )

    def create_template(
        self,
        *,
        space_id: str,
        name: str,
        username: str,
        tenant_id: str,
        user_token: str,
    ) -> ProvisionResult:
        """以当前用户身份创建本租户流程（自动发布 1.0.0）。"""
        body = {
            "name": name,
            "auto_release": True,
            "creator": username,
        }
        _, payload = self._request(
            "POST",
            f"space/{space_id}/create_template/",
            tenant_id=tenant_id,
            user_token=user_token,
            body=body,
        )
        return parse_created_resource(
            payload,
            resource_type="TEMPLATE",
            space_id=space_id,
            tenant_id=tenant_id,
            username=username,
        )

    def copy_template(
        self,
        *,
        space_id: str,
        source_template_id: str,
        name: str,
        username: str,
        tenant_id: str,
        user_token: str,
    ) -> ProvisionResult:
        """以当前用户身份复制公共模板为本租户私有副本，并发布 1.0.0。"""
        body = {
            "name": name,
            "source_template_id": int(source_template_id),
            "auto_release": True,
            "creator": username,
        }
        _, payload = self._request(
            "POST",
            f"space/{space_id}/create_template/",
            tenant_id=tenant_id,
            user_token=user_token,
            body=body,
        )
        return parse_created_resource(
            payload,
            resource_type="TEMPLATE",
            space_id=space_id,
            tenant_id=tenant_id,
            username=username,
        )

    def update_template(
        self,
        *,
        space_id: str,
        template_id: str,
        name: str,
        tenant_id: str,
        user_token: str,
    ) -> ProvisionResult:
        """以当前用户身份修改本租户流程名称。"""
        _, payload = self._request(
            "POST",
            f"space/{space_id}/update_template/{template_id}/",
            tenant_id=tenant_id,
            user_token=user_token,
            body={"name": name},
        )
        return parse_updated_template(
            payload,
            template_id=template_id,
            space_id=space_id,
            tenant_id=tenant_id,
        )

    def delete_template(
        self,
        *,
        space_id: str,
        template_id: str,
        tenant_id: str,
        user_token: str,
    ) -> None:
        """以当前用户身份删除本租户流程；被引用时返回可归类冲突。"""
        _, payload = self._request(
            "POST",
            f"space/{space_id}/delete_template/{template_id}/",
            tenant_id=tenant_id,
            user_token=user_token,
            body={},
        )
        if isinstance(payload, dict) and payload.get("result") is False:
            data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
            if data.get("parent_templates") or data.get("decision_templates"):
                raise GatewayError("template_delete_referenced", 409, 200)
        check_business_payload(payload, target="gateway")

    def create_task(
        self,
        *,
        space_id: str,
        template_id: str,
        name: str,
        username: str,
        tenant_id: str,
        user_token: str,
    ) -> ProvisionResult:
        """以当前用户身份从固定模板创建本租户任务（不启动任务）。"""
        body = {
            "template_id": int(template_id),
            "name": name,
            "creator": username,
        }
        _, payload = self._request(
            "POST",
            f"space/{space_id}/create_task/",
            tenant_id=tenant_id,
            user_token=user_token,
            body=body,
        )
        return parse_created_resource(
            payload,
            resource_type="TASK",
            space_id=space_id,
            tenant_id=tenant_id,
            username=username,
            expected_template_id=template_id,
        )


class MockGateway:
    """离线模拟网关：记录调用次数，支持测试注入各类失败响应。"""

    def __init__(self) -> None:
        self.calls: list[dict] = []
        self.failure_mode = ""
        self.failure_target = ""
        self._templates_by_tenant: dict[str, list[dict]] = {}
        self._next_template_ids: dict[str, int] = {}

    def reset(self) -> None:
        self.calls.clear()
        self.failure_mode = ""
        self.failure_target = ""
        self._templates_by_tenant.clear()
        self._next_template_ids.clear()

    def set_failure(self, mode: str, target: str = "") -> None:
        self.failure_mode = mode
        self.failure_target = target

    def _raise_failure(self, mode: str, target: str) -> None:
        mapping = {
            "result_false": (f"{target}_business", 502, 200),
            "code_500": (f"{target}_business", 502, 200),
            "malformed": (f"{target}_malformed", 502, 200),
            "timeout": ("gateway_timeout", 504, None),
            "http_403": ("gateway_forbidden", 403, 403),
            "redirect": ("gateway_unexpected_redirect", 502, 302),
            "empty_token": ("gateway_empty_token", 502, 200),
            "expired": ("gateway_token_expired", 502, 200),
            "wrong_user": ("gateway_identity_mismatch", 502, 200),
            "wrong_space": ("gateway_space_mismatch", 502, 200),
            "wrong_resource": ("gateway_resource_mismatch", 502, 200),
            "sdk_result_false": ("sdk_business", 502, 200),
            "sdk_malformed": ("sdk_malformed", 502, 200),
        }
        category, status, http_status = mapping.get(mode, (f"{target}_business", 502, 200))
        raise GatewayError(category, status, http_status)

    def _active_failure(self, target: str) -> str:
        if self.failure_mode and self.failure_target in ("", target):
            return self.failure_mode
        return ""

    def apply_token(
        self,
        scenario: ResolvedScenario,
        *,
        tenant_id: str,
        username: str,
        user_token: str,
    ) -> TokenGrant:
        return self.apply_token_for_resource(
            space_id=str(scenario.space_id),
            resource_type=scenario.resource_type,
            resource_id=scenario.resource_id,
            permission_type=scenario.permission_type,
            tenant_id=tenant_id,
            username=username,
            user_token=user_token,
        )

    def apply_token_for_resource(
        self,
        *,
        space_id: str,
        resource_type: str,
        resource_id: str,
        permission_type: str,
        tenant_id: str,
        username: str,
        user_token: str,
    ) -> TokenGrant:
        self.calls.append(
            {
                "method": "apply_token",
                "space_id": str(space_id),
                "resource_type": resource_type,
                "resource_id": str(resource_id),
                "permission_type": permission_type,
                "tenant_id": tenant_id,
                "username": username,
            }
        )
        mode = self._active_failure("gateway")
        if mode:
            self._raise_failure(mode, "gateway")
        raw = f"{tenant_id}|{username}|{space_id}|{resource_type}|{resource_id}|{permission_type}"
        token = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]
        return TokenGrant(
            token=token,
            expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
            resource_type=resource_type,
            resource_id=str(resource_id),
            permission_type=permission_type,
            space_id=str(space_id),
            username=username,
        )

    def _base_templates(self, tenant_id: str) -> list[dict]:
        items = [
            {
                "id": "901",
                "name": "公共流程（只读）",
                "tenant": "system",
                "version": "1.0.2",
                "is_enabled": True,
                "shared": tenant_id != "system",
            }
        ]
        if tenant_id == "system":
            items.append(
                {"id": "902", "name": "仅草稿流程（管理员）", "tenant": "system", "version": "", "is_enabled": True, "shared": False}
            )
        elif tenant_id == "canway":
            items.append(
                {"id": "911", "name": "canway 私有副本", "tenant": "canway", "version": "1.0.0", "is_enabled": True, "shared": False}
            )
        elif tenant_id == "zhongjin":
            items.append(
                {"id": "921", "name": "zhongjin 私有副本", "tenant": "zhongjin", "version": "1.0.0", "is_enabled": True, "shared": False}
            )
        return items

    def _tenant_templates(self, tenant_id: str) -> list[dict]:
        if tenant_id not in self._templates_by_tenant:
            self._templates_by_tenant[tenant_id] = self._base_templates(tenant_id)
        return self._templates_by_tenant[tenant_id]

    def _allocate_template_id(self, tenant_id: str) -> str:
        start = {"canway": 912, "zhongjin": 922}.get(tenant_id, 932)
        next_id = self._next_template_ids.get(tenant_id, start)
        self._next_template_ids[tenant_id] = next_id + 1
        return str(next_id)

    def _find_template(self, tenant_id: str, template_id: str) -> dict | None:
        for item in self._tenant_templates(tenant_id):
            if item["id"] == str(template_id):
                return item
        return None

    def list_templates(self, *, space_id: str, tenant_id: str, user_token: str) -> list[dict]:
        self.calls.append(
            {
                "method": "template_list",
                "space_id": str(space_id),
                "tenant_id": tenant_id,
            }
        )
        mode = self._active_failure("gateway")
        if mode:
            self._raise_failure(mode, "gateway")
        return [dict(item) for item in self._tenant_templates(tenant_id)]

    def sdk_check(
        self,
        scenario: ResolvedScenario,
        *,
        tenant_id: str,
        username: str,
        user_token: str,
        token: str,
    ) -> dict:
        self.calls.append(
            {
                "method": "sdk_check",
                "kind": scenario.kind,
                "space_id": scenario.space_id,
                "resource_id": scenario.resource_id,
                "permission_type": scenario.permission_type,
                "tenant_id": tenant_id,
                "username": username,
            }
        )
        mode = self._active_failure("sdk")
        if mode:
            self._raise_failure(mode, "sdk")

        if scenario.kind == "task_view":
            task = MOCK_TASKS.get(scenario.resource_id)
            if task is None:
                raise GatewayError("sdk_resource_not_found", 404, 200)
            data: dict = {
                "id": int(scenario.resource_id),
                "space_id": int(scenario.space_id),
                "state": task["state"],
                "extra_info": {
                    "template_id": task["template_id"],
                    "template_version": task["template_version"],
                },
            }
        else:
            template = MOCK_TEMPLATES.get(scenario.resource_id, {"version": "", "is_enabled": True})
            data = {
                "id": int(scenario.resource_id),
                "space_id": int(scenario.space_id),
                "version": template["version"],
                "is_enabled": template["is_enabled"],
            }
        return sanitize_sdk_data(
            kind=scenario.kind,
            data=data,
            resource_id=scenario.resource_id,
            space_id=scenario.space_id,
            tenant_id=tenant_id,
            permission_type=scenario.permission_type,
        )

    def create_template(
        self,
        *,
        space_id: str,
        name: str,
        username: str,
        tenant_id: str,
        user_token: str,
    ) -> ProvisionResult:
        self.calls.append(
            {
                "method": "create_template",
                "space_id": str(space_id),
                "tenant_id": tenant_id,
                "username": username,
            }
        )
        mode = self._active_failure("provision")
        if mode:
            self._raise_failure(mode, "provision")
        resource_id = self._allocate_template_id(tenant_id)
        self._tenant_templates(tenant_id).append(
            {
                "id": resource_id,
                "name": name,
                "tenant": tenant_id,
                "version": "1.0.0",
                "is_enabled": True,
                "shared": False,
            }
        )
        return ProvisionResult(
            resource_type="TEMPLATE",
            resource_id=resource_id,
            space_id=str(space_id),
            name=name,
            tenant_id=tenant_id,
        )

    def copy_template(
        self,
        *,
        space_id: str,
        source_template_id: str,
        name: str,
        username: str,
        tenant_id: str,
        user_token: str,
    ) -> ProvisionResult:
        self.calls.append(
            {
                "method": "template_copy",
                "space_id": str(space_id),
                "source_template_id": str(source_template_id),
                "tenant_id": tenant_id,
                "username": username,
            }
        )
        mode = self._active_failure("provision")
        if mode:
            self._raise_failure(mode, "provision")
        if self._find_template(tenant_id, source_template_id) is None:
            raise GatewayError("gateway_business", 502, 200)
        resource_id = self._allocate_template_id(tenant_id)
        self._tenant_templates(tenant_id).append(
            {
                "id": resource_id,
                "name": name,
                "tenant": tenant_id,
                "version": "1.0.0",
                "is_enabled": True,
                "shared": False,
            }
        )
        return ProvisionResult(
            resource_type="TEMPLATE",
            resource_id=resource_id,
            space_id=str(space_id),
            name=name,
            tenant_id=tenant_id,
        )

    def update_template(
        self,
        *,
        space_id: str,
        template_id: str,
        name: str,
        tenant_id: str,
        user_token: str,
    ) -> ProvisionResult:
        self.calls.append(
            {
                "method": "update_template",
                "space_id": str(space_id),
                "template_id": str(template_id),
                "tenant_id": tenant_id,
            }
        )
        mode = self._active_failure("provision")
        if mode:
            self._raise_failure(mode, "provision")
        target = self._find_template(tenant_id, template_id)
        if target is None or target.get("tenant") != tenant_id:
            raise GatewayError("gateway_business", 502, 200)
        target["name"] = name
        return ProvisionResult(
            resource_type="TEMPLATE",
            resource_id=str(template_id),
            space_id=str(space_id),
            name=name,
            tenant_id=tenant_id,
        )

    def delete_template(
        self,
        *,
        space_id: str,
        template_id: str,
        tenant_id: str,
        user_token: str,
    ) -> None:
        self.calls.append(
            {
                "method": "delete_template",
                "space_id": str(space_id),
                "template_id": str(template_id),
                "tenant_id": tenant_id,
            }
        )
        mode = self._active_failure("provision")
        if mode:
            self._raise_failure(mode, "provision")
        target = self._find_template(tenant_id, template_id)
        if target is None or target.get("tenant") != tenant_id:
            raise GatewayError("gateway_business", 502, 200)
        self._tenant_templates(tenant_id).remove(target)

    def create_task(
        self,
        *,
        space_id: str,
        template_id: str,
        name: str,
        username: str,
        tenant_id: str,
        user_token: str,
    ) -> ProvisionResult:
        self.calls.append(
            {
                "method": "create_task",
                "space_id": str(space_id),
                "template_id": str(template_id),
                "tenant_id": tenant_id,
                "username": username,
            }
        )
        mode = self._active_failure("provision")
        if mode:
            self._raise_failure(mode, "provision")
        resource_id = {"canway": "951", "zhongjin": "952"}.get(tenant_id, "953")
        return ProvisionResult(
            resource_type="TASK",
            resource_id=resource_id,
            space_id=str(space_id),
            name=name,
            tenant_id=tenant_id,
        )


def validate_gateway_base(base_url: str) -> str:
    """校验网关根地址：必须 HTTPS、无凭据/查询串，并以 / 结尾。"""
    if not isinstance(base_url, str) or not base_url.strip():
        raise GatewayError("gateway_config_missing", 503)
    parsed = urlparse(base_url.strip())
    if parsed.scheme != "https" or not parsed.netloc:
        raise GatewayError("gateway_config_invalid", 503)
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise GatewayError("gateway_config_invalid", 503)
    path = parsed.path or "/"
    if not path.endswith("/"):
        path += "/"
    return f"https://{parsed.netloc}{path}"


_gateway: RealGateway | MockGateway | None = None


def get_gateway() -> RealGateway | MockGateway:
    """按运行模式返回网关客户端单例。"""
    global _gateway
    if _gateway is not None:
        return _gateway
    if settings.LAB_MODE == "mock":
        if not settings.LAB_MOCK_ALLOWED:
            raise GatewayError("mock_mode_forbidden", 503)
        _gateway = MockGateway()
        return _gateway
    if settings.LAB_MODE != "pmc":
        raise GatewayError("mode_invalid", 503)
    _gateway = RealGateway(
        app_code=settings.APP_CODE,
        app_secret=settings.APP_TOKEN,
        base_url=getattr(settings, "BKFLOW_GATEWAY_BASE", ""),
        timeout=float(getattr(settings, "LAB_GATEWAY_TIMEOUT", 10)),
    )
    return _gateway


def reset_gateway() -> None:
    """测试或配置变更后重置网关单例。"""
    global _gateway
    _gateway = None
