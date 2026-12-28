"""页面、健康检查、签发嵌入、SDK 对照与脱敏记录接口。"""

import json
import logging
from datetime import datetime, timezone as dt_timezone
from typing import Any
from urllib.parse import urlencode, urlparse

from django.conf import settings
from django.http import (
    Http404,
    HttpRequest,
    HttpResponse,
    HttpResponseNotAllowed,
    HttpResponseRedirect,
    JsonResponse,
)
from django.shortcuts import redirect, render
from django.urls import reverse

from lab import capabilities, grants, policy
from lab.diagnostics import (
    append_report,
    get_report,
    new_trace_id,
    redact_text,
    update_conclusion,
)
from lab.embed import EmbedError, build_embed_url, validate_site_url
from lab.gateway import GatewayError, get_gateway, validate_gateway_base
from lab.identity import (
    MOCK_SESSION_KEY,
    Identity,
    IdentityError,
    find_directory_user,
    get_user_credential,
    is_tenant_user,
    list_all_tenant_users,
    list_tenant_users,
    resolve_identity,
)
from lab.mock_data import (
    MOCK_CANVAS_NODES,
    MOCK_DIRECTORY,
    MOCK_LOGIN_CHOICES,
    MOCK_TEMPLATES,
)

logger = logging.getLogger("lab")

GRANTS_SESSION_KEY = "lab_grants"

DEFAULT_MESSAGES = {
    "not_authenticated": "请先通过蓝鲸统一登录",
    "user_disabled": "当前用户已被禁用",
    "user_not_allowed": "当前身份不在验收测试名单内",
    "tenant_mismatch": "当前登录租户与测试名单不一致",
    "tenant_missing": "当前登录身份缺少可信租户",
    "tenant_invalid": "当前登录租户格式无效",
    "user_credential_missing": "缺少可用的用户登录凭据，无法调用网关",
    "allowlist_missing": "验收名单尚未配置",
    "csrf_failed": "请求校验失败，请刷新页面后重试",
    "scenario_invalid": "场景参数格式无效",
    "scenario_unknown": "场景不存在或未配置",
    "unexpected_parameter": "请求包含未允许的参数",
    "body_invalid": "请求内容格式无效",
    "tenant_not_allowed": "当前租户无权访问该场景",
    "role_not_allowed": "当前角色无权访问该场景",
    "feature_edit_disabled": "编辑场景尚未开放",
    "feature_task_disabled": "任务场景尚未开放",
    "resource_not_configured": "当前租户未配置该场景资源",
    "sdk_not_enabled": "该场景未开放 SDK 只读对照",
    "gateway_forbidden": "BKFlow 网关拒绝了本次申请",
    "gateway_timeout": "BKFlow 网关调用超时",
    "gateway_business": "BKFlow 网关返回业务失败",
    "gateway_token_expired": "签发的资源票据已过期",
    "gateway_identity_mismatch": "签发结果与当前用户不一致",
    "gateway_space_mismatch": "签发结果与目标空间不一致",
    "gateway_resource_mismatch": "签发结果与目标资源不一致",
    "gateway_empty_token": "签发结果缺少有效票据",
    "gateway_config_missing": "真实网关配置尚未就绪",
    "gateway_config_invalid": "真实网关配置无效",
    "token_not_applied": "请先为所选流程申请 Token",
    "token_expired": "Token 已过期，请重新申请",
    "grant_invalid": "已申请的 Token 与当前身份或场景不一致，请重新申请",
    "mock_mode_forbidden": "平台环境禁止使用本地模拟模式",
    "mode_invalid": "运行模式配置无效",
    "provision_disabled": "流程创建/复制/任务操作尚未开启",
    "provision_not_allowed": "当前身份无权创建/复制流程或创建任务",
    "template_not_published": "该流程没有正式发布版本，不能创建任务",
    "gateway_resource_invalid": "网关返回的资源编号无效",
    "gateway_tenant_mismatch": "网关返回的资源租户与当前身份不一致",
    "gateway_malformed": "BKFlow 网关返回数据格式异常",
    "gateway_http_error": "BKFlow 网关返回异常状态",
    "gateway_unreachable": "无法连接 BKFlow 网关",
    "gateway_unexpected_redirect": "BKFlow 网关返回了非预期跳转",
    "template_list_disabled": "流程列表页面尚未开启",
    "template_id_invalid": "流程编号无效",
    "template_not_visible": "该流程不在当前租户可见范围内",
    "template_not_writable": "共享流程只读，不能执行该操作",
    "template_edit_not_allowed": "当前身份无权编辑该流程",
    "template_name_invalid": "流程名称无效（1-128 个字符）",
    "template_delete_referenced": "流程已被引用，无法删除",
    "template_grant_user_invalid": "目标用户不是当前租户的有效用户",
    "template_grant_self": "不能给当前用户自己授权",
    "template_grant_permission_invalid": "授权权限无效",
    "platform_admin_not_allowed": "仅 system 租户空间管理员可执行平台用户授权",
    "capability_invalid": "平台授权能力无效",
    "capability_user_invalid": "目标用户不是有效的验收用户",
    "method_not_allowed": "请求方法不被允许",
}


class RequestError(Exception):
    """请求参数错误。"""

    def __init__(self, category: str, status: int = 400) -> None:
        super().__init__(category)
        self.category = category
        self.status = status


def _json(payload: dict, status: int = 200) -> JsonResponse:
    return JsonResponse(payload, status=status, json_dumps_params={"ensure_ascii": False})


def _wants_json(request: HttpRequest) -> bool:
    content_type = (request.content_type or "").lower()
    accept = (request.META.get("HTTP_ACCEPT") or "").lower()
    return "application/json" in content_type or "application/json" in accept


def _error_payload(category: str, trace_id: str) -> dict:
    return {
        "ok": False,
        "category": category,
        "trace_id": trace_id,
        "message": DEFAULT_MESSAGES.get(category, "请求未能完成，请查看脱敏诊断信息"),
    }


def _error_response(request: HttpRequest, *, category: str, status: int, trace_id: str, as_json: bool | None = None):
    payload = _error_payload(category, trace_id)
    if as_json if as_json is not None else _wants_json(request):
        return _json(payload, status)
    return render(
        request,
        "lab/error.html",
        {"category": category, "trace_id": trace_id, "message": payload["message"]},
        status=status,
    )


def _identity_summary(identity: Identity) -> dict:
    return {"user": identity.masked_name, "tenant": identity.tenant_id}


def _parse_scenario_body(request: HttpRequest) -> str:
    """只接受唯一业务字段 scenario，拒绝附加 tenant/user/resource/action/url。"""
    content_type = (request.content_type or "").lower()
    if "application/json" in content_type:
        try:
            data: Any = json.loads(request.body.decode("utf-8") or "{}")
        except (ValueError, UnicodeDecodeError) as exc:
            raise RequestError("body_invalid") from exc
        if not isinstance(data, dict):
            raise RequestError("body_invalid")
    else:
        data = request.POST.dict()
    keys = set(data) - {"csrfmiddlewaretoken"}
    if keys != {"scenario"}:
        raise RequestError("unexpected_parameter")
    scenario = data.get("scenario")
    if not isinstance(scenario, str):
        raise RequestError("scenario_invalid")
    return scenario


def _require_method(request: HttpRequest, allowed: tuple[str, ...]) -> HttpResponse | None:
    if request.method not in allowed:
        response = _json(_error_payload("method_not_allowed", new_trace_id()), 405)
        response["Allow"] = ", ".join(allowed)
        return response
    return None


def _parse_empty_json_body(request: HttpRequest) -> None:
    """流程列表操作接口不接受前端传入资源、租户、模板树或地址，只允许空对象。"""
    content_type = (request.content_type or "").lower()
    if "application/json" in content_type:
        raw_body = (request.body or b"").decode("utf-8").strip()
        if not raw_body:
            return
        try:
            data = json.loads(raw_body)
        except (ValueError, UnicodeDecodeError) as exc:
            raise RequestError("body_invalid") from exc
        if not isinstance(data, dict):
            raise RequestError("body_invalid")
    else:
        data = request.POST.dict()
    keys = set(data) - {"csrfmiddlewaretoken"}
    if keys:
        raise RequestError("unexpected_parameter")


def _provision_role_allowed(identity: Identity) -> bool:
    """判断身份是否满足流程操作的租户与角色白名单（不含功能开关）。"""
    if identity.is_mock and not settings.LAB_MOCK_ALLOWED:
        return False
    tenants = getattr(settings, "LAB_PROVISION_TENANTS", [])
    roles = set(getattr(settings, "LAB_PROVISION_ROLES", []))
    if not isinstance(tenants, list) or identity.tenant_id not in tenants:
        return False
    return bool(set(identity.roles) & roles)


def _provision_allowed(identity: Identity) -> bool:
    if not getattr(settings, "LAB_ENABLE_PROVISION", False):
        return False
    return _provision_role_allowed(identity)


def _capability_flags(identity: Identity, config: Any) -> dict:
    """汇总角色与平台能力的实际可用权限。"""
    feature_enabled = bool(getattr(settings, "LAB_ENABLE_PROVISION", False))
    role_allowed = _provision_role_allowed(identity)
    user_caps = (
        capabilities.user_capabilities(config.space_id, identity.tenant_id, identity.username)
        if feature_enabled
        else set()
    )
    edit_allowed = bool(feature_enabled and (role_allowed or "edit" in user_caps))
    task_allowed = bool(feature_enabled and (role_allowed or "task" in user_caps))
    return {
        "feature": feature_enabled,
        "role": role_allowed,
        "capabilities": user_caps,
        "edit": edit_allowed,
        "task": task_allowed,
    }


def _platform_admin_allowed(identity: Identity) -> bool:
    """system 租户空间管理员作为平台管理员，可为任意租户用户授予能力。"""
    return bool(
        getattr(settings, "LAB_ENABLE_PROVISION", False)
        and identity.tenant_id == "system"
        and "space_admin" in identity.roles
    )


def _provision_name(prefix: str, tenant_id: str) -> str:
    stamp = datetime.now(dt_timezone.utc).strftime("%Y%m%d%H%M%S")
    safe_tenant = "".join(ch for ch in tenant_id if ch.isalnum() or ch in "-_")[:16] or "tenant"
    return f"{prefix}-{safe_tenant}-{stamp}"[:128]


# ---------- 健康检查 ----------


def healthz(request: HttpRequest) -> JsonResponse:
    """存活探针：不读取用户会话、不泄露配置。"""
    return _json({"status": "ok"})


def readiness_reasons() -> list[str]:
    """计算配置就绪原因，任何一项不满足都拒绝就绪。"""
    reasons: list[str] = []
    if settings.LAB_MODE == "invalid":
        return ["invalid_mode"]
    if settings.LAB_MODE == "mock":
        if not settings.LAB_MOCK_ALLOWED:
            reasons.append("mock_mode_forbidden_in_platform")
        local_url = getattr(settings, "LAB_LOCAL_BKFLOW_URL", "")
        if local_url:
            try:
                validate_site_url(local_url, require_https=False)
            except EmbedError as exc:
                reasons.append(exc.category)
        try:
            policy.load_config()
        except policy.PolicyError as exc:
            reasons.append(exc.category)
        return reasons

    if not settings.APP_CODE or not settings.APP_TOKEN:
        reasons.append("app_credentials_missing")
    try:
        validate_site_url(getattr(settings, "BKFLOW_SITE_URL", ""), require_https=True)
    except EmbedError as exc:
        reasons.append(exc.category)
    try:
        validate_gateway_base(getattr(settings, "BKFLOW_GATEWAY_BASE", ""))
    except GatewayError as exc:
        reasons.append(exc.category)
    try:
        policy.load_config()
    except policy.PolicyError as exc:
        reasons.append(exc.category)
    users = getattr(settings, "LAB_USERS", None)
    if not isinstance(users, dict) or not users:
        reasons.append("allowlist_missing")
    return reasons


def readyz(request: HttpRequest) -> JsonResponse:
    """就绪探针：仅返回简短状态与分类，不返回票据或配置值。"""
    reasons = readiness_reasons()
    if reasons:
        return _json({"status": "not_ready", "reasons": reasons}, 503)
    return _json({"status": "ready", "mode": settings.LAB_MODE})


# ---------- 页面 ----------


def index(request: HttpRequest) -> HttpResponse:
    """验收台主页面：顶部身份栏、左侧菜单、中间画布、右侧诊断。"""
    if settings.LAB_MOCK_ALLOWED and request.method == "GET":
        if not request.session.get(MOCK_SESSION_KEY):
            return redirect("lab_mock_login_page")
    try:
        identity = resolve_identity(request)
    except IdentityError as exc:
        trace_id = new_trace_id()
        return _error_response(request, category=exc.category, status=exc.status, trace_id=trace_id)
    context = {
        "mode": settings.LAB_MODE,
        "is_mock": identity.is_mock,
        "identity_name": identity.masked_name,
        "identity_tenant": identity.tenant_id,
        "logout_url": reverse("lab_mock_logout") if identity.is_mock else reverse("lab_logout"),
        "switch_account_url": reverse("lab_mock_login_page") if identity.is_mock else reverse("lab_switch_account"),
    }
    return render(request, "lab/index.html", context)


def template_list_page(request: HttpRequest) -> HttpResponse:
    """独立流程列表页面：展示当前租户可见模板并支持申请 Token 打开画布。"""
    if settings.LAB_MOCK_ALLOWED and request.method == "GET":
        if not request.session.get(MOCK_SESSION_KEY):
            return redirect("lab_mock_login_page")
    try:
        identity = resolve_identity(request)
    except IdentityError as exc:
        return _error_response(request, category=exc.category, status=exc.status, trace_id=new_trace_id())
    if not settings.LAB_ENABLE_TEMPLATE_LIST:
        return _error_response(
            request,
            category="template_list_disabled",
            status=403,
            trace_id=new_trace_id(),
        )
    return render(
        request,
        "lab/template_list.html",
        {
            "mode": settings.LAB_MODE,
            "is_mock": identity.is_mock,
            "identity_name": identity.masked_name,
            "identity_tenant": identity.tenant_id,
            "logout_url": reverse("lab_mock_logout") if identity.is_mock else reverse("lab_logout"),
            "switch_account_url": reverse("lab_mock_login_page") if identity.is_mock else reverse("lab_switch_account"),
        },
    )


def _platform_login_redirect(request: HttpRequest) -> HttpResponse:
    """清理平台登录 Cookie 后跳转蓝鲸统一登录，确保可以切换账号。"""
    login_url = (getattr(settings, "BK_LOGIN_URL", "") or "").rstrip("/")
    if not login_url:
        return redirect("lab_index")
    target = request.build_absolute_uri(reverse("lab_index"))
    if target.startswith("http://"):
        target = "https://" + target[len("http://"):]
    query = urlencode({"c_url": target, "app_code": settings.APP_CODE})
    response = HttpResponseRedirect(f"{login_url}/?{query}")
    login_host = urlparse(login_url).hostname
    cookie_domain = f".{login_host}" if login_host else None
    # 平台统一登录 Cookie 设置在父域名上，必须带相同 Domain 删除才能切换账号。
    response.delete_cookie("bk_token", path="/", domain=cookie_domain)
    return response


def logout_view(request: HttpRequest) -> HttpResponse:
    """清理本应用会话并退出平台登录态；mock 模式返回模拟登录页。"""
    if settings.LAB_MOCK_ALLOWED:
        request.session.flush()
        return redirect("lab_mock_login_page")
    from django.contrib import auth

    auth.logout(request)
    return _platform_login_redirect(request)


def switch_account_view(request: HttpRequest) -> HttpResponse:
    """切换登录账号入口：清理当前会话与平台 Cookie 后前往登录页。"""
    return logout_view(request)


# ---------- 模拟登录与模拟画布（仅 mock 模式注册路由） ----------


def _require_mock_mode() -> None:
    if not settings.LAB_MOCK_ALLOWED:
        raise Http404("mock mode disabled")


def mock_login_page(request: HttpRequest) -> HttpResponse:
    _require_mock_mode()
    users = [
        {
            "key": key,
            "display": MOCK_DIRECTORY[key]["display_name"],
            "tenant": MOCK_DIRECTORY[key]["tenant_id"],
        }
        for key in MOCK_LOGIN_CHOICES
    ]
    return render(
        request,
        "lab/mock_login.html",
        {"users": users, "current": request.session.get(MOCK_SESSION_KEY)},
    )


def mock_login_submit(request: HttpRequest) -> HttpResponse:
    _require_mock_mode()
    if request.method != "POST":
        return HttpResponseNotAllowed(["POST"])
    key = request.POST.get("mock_user")
    if key not in MOCK_LOGIN_CHOICES:
        return render(
            request,
            "lab/error.html",
            {"category": "mock_user_invalid", "trace_id": new_trace_id(), "message": "请选择有效的测试身份"},
            status=400,
        )
    request.session.cycle_key()
    # 模拟登录切换用户时清理旧身份的已申请 Token，避免同一会话残留旧授权
    request.session.pop(GRANTS_SESSION_KEY, None)
    request.session[MOCK_SESSION_KEY] = key
    return redirect("lab_index")


def mock_task_canvas(request: HttpRequest, space_id: int) -> HttpResponse:
    """本地模拟任务画布：仅读取数字任务编号用于展示，不保存票据。"""
    _require_mock_mode()
    raw_instance_id = request.GET.get("instanceId", "")
    resource_id = int(raw_instance_id) if raw_instance_id.isdigit() else 0
    return mock_canvas(request, "task", resource_id, space_id=str(space_id))


def mock_canvas(request: HttpRequest, kind: str, resource_id: int, space_id: str = "") -> HttpResponse:
    """本地模拟画布：仅用于离线页面与交互验证，明确标注非真实 BKFlow。"""
    _require_mock_mode()
    if kind == "task":
        title = "任务画布（模拟）"
        version = ""
        template_id = ""
    else:
        title = "流程画布（模拟）"
        template_info = MOCK_TEMPLATES.get(str(resource_id), {})
        version = template_info.get("version", "")
        template_id = str(resource_id)
    context = {
        "title": title,
        "kind": kind,
        "resource_id": resource_id,
        "space_id": space_id,
        "template_id": template_id,
        "version": version,
        "nodes": MOCK_CANVAS_NODES,
        "is_published": bool(version),
    }
    return render(request, "lab/mock_canvas.html", context)


# ---------- 只读 API ----------


def api_me(request: HttpRequest) -> HttpResponse:
    """返回脱敏后的当前身份、可信租户与功能开关。"""
    method_error = _require_method(request, ("GET",))
    if method_error:
        return method_error
    try:
        identity = resolve_identity(request)
    except IdentityError as exc:
        return _json(_error_payload(exc.category, new_trace_id()), exc.status)
    space_ready = not readiness_reasons()
    capabilities_set: set[str] = set()
    edit_allowed = False
    task_allowed = False
    try:
        config = policy.load_config()
        flags = _capability_flags(identity, config)
        capabilities_set = flags["capabilities"]
        edit_allowed = flags["edit"]
        task_allowed = flags["task"]
    except policy.PolicyError:
        pass
    return _json(
        {
            "ok": True,
            "mode": settings.LAB_MODE,
            "mock": identity.is_mock,
            "tenant": identity.tenant_id,
            "user": {
                "display": identity.masked_name,
                "id": identity.masked_id,
                "roles": list(identity.roles),
            },
            "features": {
                "edit": bool(settings.LAB_ENABLE_EDIT),
                "task": bool(settings.LAB_ENABLE_TASK),
                "operate": bool(settings.LAB_ENABLE_OPERATE),
                "provision": bool(edit_allowed or task_allowed),
                "edit_flow": edit_allowed,
                "task_operate": task_allowed,
                "capabilities": sorted(capabilities_set),
                "platform_authorize": _platform_admin_allowed(identity),
            },
            "environment": {
                "name": "local-mock" if identity.is_mock else "pmc",
                "ready": space_ready,
            },
        }
    )


def api_scenarios(request: HttpRequest) -> HttpResponse:
    """返回当前身份已授权的场景别名、资源及允许动作。"""
    method_error = _require_method(request, ("GET",))
    if method_error:
        return method_error
    try:
        identity = resolve_identity(request)
    except IdentityError as exc:
        return _json(_error_payload(exc.category, new_trace_id()), exc.status)
    try:
        config = policy.load_config()
        scenarios = policy.list_authorized(identity)
    except policy.PolicyError as exc:
        return _json(_error_payload(exc.category, new_trace_id()), exc.status)
    return _json({"ok": True, "space_ready": bool(config.space_id), "scenarios": scenarios})


def api_template_list(request: HttpRequest) -> HttpResponse:
    """以当前登录用户身份调用 BKFlow 获取当前租户可见的流程列表。"""
    method_error = _require_method(request, ("GET",))
    if method_error:
        return method_error
    trace_id = new_trace_id()
    if not settings.LAB_ENABLE_TEMPLATE_LIST:
        return _json(_error_payload("template_list_disabled", trace_id), 403)
    try:
        identity = resolve_identity(request)
    except IdentityError as exc:
        return _json(_error_payload(exc.category, trace_id), exc.status)
    try:
        config = policy.load_config()
        credential = get_user_credential(request, identity)
        templates = get_gateway().list_templates(
            space_id=config.space_id,
            tenant_id=identity.tenant_id,
            user_token=credential,
        )
    except policy.PolicyError as exc:
        return _json(_error_payload(exc.category, trace_id), exc.status)
    except IdentityError as exc:
        return _json(_error_payload(exc.category, trace_id), exc.status)
    except GatewayError as exc:
        logger.warning("template_list_failed category=%s tenant=%s trace=%s", exc.category, identity.tenant_id, trace_id)
        return _json(_error_payload(exc.category, trace_id), exc.status)
    logger.info("template_list_ok tenant=%s count=%s trace=%s", identity.tenant_id, len(templates), trace_id)
    flags = _capability_flags(identity, config)
    feature_enabled = flags["feature"]
    can_manage = flags["edit"]
    user_grants = grants.user_grant_map(config.space_id, identity.tenant_id, identity.username)
    counts = (
        grants.grant_counts(config.space_id, identity.tenant_id, [item.get("id", "") for item in templates])
        if can_manage
        else {}
    )
    for item in templates:
        template_id = item.get("id", "")
        writable = bool(item.get("tenant") and item.get("tenant") == identity.tenant_id)
        grant_permission = user_grants.get(template_id, "")
        item["writable"] = writable
        item["grant_permission"] = grant_permission
        item["can_edit"] = bool(feature_enabled and writable and (can_manage or grant_permission == "edit"))
        item["can_delete"] = bool(can_manage and writable)
        item["can_authorize"] = bool(can_manage and writable)
        item["can_task"] = bool(feature_enabled and flags["task"])
        if can_manage:
            item["grant_count"] = counts.get(template_id, 0)
    return _json(
        {
            "ok": True,
            "trace_id": trace_id,
            "space_id": config.space_id,
            "can_manage": can_manage,
            "can_task": bool(feature_enabled and flags["task"]),
            "can_platform_authorize": _platform_admin_allowed(identity),
            "capabilities": sorted(flags["capabilities"]),
            "templates": templates,
        }
    )


def _parse_template_open_body(request: HttpRequest) -> str:
    """流程列表打开接口只接受唯一 template_id，且必须是正整数数字字符串。"""
    content_type = (request.content_type or "").lower()
    if "application/json" in content_type:
        try:
            data = json.loads(request.body.decode("utf-8") or "{}")
        except (ValueError, UnicodeDecodeError) as exc:
            raise RequestError("body_invalid") from exc
    else:
        data = request.POST.dict()
    if not isinstance(data, dict):
        raise RequestError("body_invalid")
    keys = set(data) - {"csrfmiddlewaretoken"}
    if keys != {"template_id"}:
        raise RequestError("unexpected_parameter")
    template_id = data.get("template_id")
    if not isinstance(template_id, str) or not template_id.isdigit() or template_id.startswith("0"):
        raise RequestError("template_id_invalid")
    if len(template_id) > 16:
        raise RequestError("template_id_invalid")
    return template_id


def api_template_list_open(request: HttpRequest) -> HttpResponse:
    """校验模板在当前租户列表内后申请 VIEW 票据并 303 跳转固定画布路由。"""
    method_error = _require_method(request, ("POST",))
    if method_error:
        return method_error
    trace_id = new_trace_id()
    if not settings.LAB_ENABLE_TEMPLATE_LIST:
        return _error_response(request, category="template_list_disabled", status=403, trace_id=trace_id)
    try:
        identity = resolve_identity(request)
    except IdentityError as exc:
        return _error_response(request, category=exc.category, status=exc.status, trace_id=trace_id)
    try:
        template_id = _parse_template_open_body(request)
    except RequestError as exc:
        return _error_response(request, category=exc.category, status=exc.status, trace_id=trace_id)
    try:
        config = policy.load_config()
        credential = get_user_credential(request, identity)
        gateway = get_gateway()
        visible_templates = gateway.list_templates(
            space_id=config.space_id,
            tenant_id=identity.tenant_id,
            user_token=credential,
        )
        if not any(item.get("id") == template_id for item in visible_templates):
            return _error_response(request, category="template_not_visible", status=403, trace_id=trace_id)
        grant = gateway.apply_token_for_resource(
            space_id=config.space_id,
            resource_type="TEMPLATE",
            resource_id=template_id,
            permission_type="VIEW",
            tenant_id=identity.tenant_id,
            username=identity.username,
            user_token=credential,
        )
        resolved = policy.ResolvedScenario(
            key=f"template_{template_id}",
            label="流程画布",
            kind="template_view",
            resource_type="TEMPLATE",
            permission_type="VIEW",
            resource_id=template_id,
            space_id=config.space_id,
            sdk_enabled=False,
            path_template=policy.ALLOWED_KINDS["template_view"]["path"],
        )
        embed_url = build_embed_url(request, resolved, grant.token)
    except policy.PolicyError as exc:
        return _error_response(request, category=exc.category, status=exc.status, trace_id=trace_id)
    except IdentityError as exc:
        return _error_response(request, category=exc.category, status=exc.status, trace_id=trace_id)
    except GatewayError as exc:
        logger.warning("template_list_open_failed category=%s tenant=%s trace=%s", exc.category, identity.tenant_id, trace_id)
        return _error_response(request, category=exc.category, status=exc.status, trace_id=trace_id)
    except EmbedError as exc:
        return _error_response(request, category=exc.category, status=exc.status, trace_id=trace_id)
    logger.info("template_list_open_ok template_id=%s tenant=%s trace=%s", template_id, identity.tenant_id, trace_id)
    response = HttpResponseRedirect(embed_url)
    response.status_code = 303
    response["Cache-Control"] = "no-store"
    response["Referrer-Policy"] = "no-referrer"
    return response


def _parse_json_fields(request: HttpRequest, *, required: set[str]) -> dict:
    """解析 JSON 或表单请求体，拒绝缺少字段或任意附加字段。"""
    content_type = (request.content_type or "").lower()
    if "application/json" in content_type:
        try:
            data = json.loads(request.body.decode("utf-8") or "{}")
        except (ValueError, UnicodeDecodeError) as exc:
            raise RequestError("body_invalid") from exc
    else:
        data = request.POST.dict()
    if not isinstance(data, dict):
        raise RequestError("body_invalid")
    keys = set(data) - {"csrfmiddlewaretoken"}
    if keys != required:
        raise RequestError("unexpected_parameter")
    return data


def _validate_template_id(template_id: Any) -> str:
    if not isinstance(template_id, str) or not template_id.isdigit() or template_id.startswith("0"):
        raise RequestError("template_id_invalid")
    if len(template_id) > 16:
        raise RequestError("template_id_invalid")
    return template_id


def _find_visible_template(
    *,
    gateway: Any,
    config: Any,
    identity: Identity,
    credential: str,
    template_id: str,
) -> tuple[list[dict], dict | None]:
    templates = gateway.list_templates(
        space_id=config.space_id,
        tenant_id=identity.tenant_id,
        user_token=credential,
    )
    target = next((item for item in templates if item.get("id") == template_id), None)
    return templates, target


def _is_template_writable(identity: Identity, target: dict) -> bool:
    return bool(target.get("tenant") and target.get("tenant") == identity.tenant_id)


def _require_edit_permission(identity: Identity, config: Any, trace_id: str) -> HttpResponse | None:
    if not getattr(settings, "LAB_ENABLE_PROVISION", False):
        return _json(_error_payload("provision_disabled", trace_id), 403)
    if not _capability_flags(identity, config)["edit"]:
        return _json(_error_payload("provision_not_allowed", trace_id), 403)
    return None


def api_template_list_edit(request: HttpRequest) -> HttpResponse:
    """申请 EDIT 票据并 303 加载流程编辑画布；共享流程或无权用户拒绝。"""
    method_error = _require_method(request, ("POST",))
    if method_error:
        return method_error
    trace_id = new_trace_id()
    if not settings.LAB_ENABLE_TEMPLATE_LIST:
        return _error_response(request, category="template_list_disabled", status=403, trace_id=trace_id)
    try:
        identity = resolve_identity(request)
    except IdentityError as exc:
        return _error_response(request, category=exc.category, status=exc.status, trace_id=trace_id)
    if not settings.LAB_ENABLE_PROVISION:
        return _error_response(request, category="provision_disabled", status=403, trace_id=trace_id)
    try:
        template_id = _validate_template_id(_parse_template_open_body(request))
    except RequestError as exc:
        return _error_response(request, category=exc.category, status=exc.status, trace_id=trace_id)
    try:
        config = policy.load_config()
        credential = get_user_credential(request, identity)
        gateway = get_gateway()
        _, target = _find_visible_template(
            gateway=gateway,
            config=config,
            identity=identity,
            credential=credential,
            template_id=template_id,
        )
        if target is None:
            return _error_response(request, category="template_not_visible", status=403, trace_id=trace_id)
        if not _is_template_writable(identity, target):
            return _error_response(request, category="template_not_writable", status=403, trace_id=trace_id)
        user_permission = grants.user_grant_map(config.space_id, identity.tenant_id, identity.username).get(template_id, "")
        if not (_capability_flags(identity, config)["edit"] or user_permission == "edit"):
            return _error_response(request, category="template_edit_not_allowed", status=403, trace_id=trace_id)
        grant = gateway.apply_token_for_resource(
            space_id=config.space_id,
            resource_type="TEMPLATE",
            resource_id=template_id,
            permission_type="EDIT",
            tenant_id=identity.tenant_id,
            username=identity.username,
            user_token=credential,
        )
        resolved = policy.ResolvedScenario(
            key=f"template_edit_{template_id}",
            label="流程编辑画布",
            kind="template_edit",
            resource_type="TEMPLATE",
            permission_type="EDIT",
            resource_id=template_id,
            space_id=config.space_id,
            sdk_enabled=False,
            path_template=policy.ALLOWED_KINDS["template_edit"]["path"],
        )
        embed_url = build_embed_url(request, resolved, grant.token)
    except policy.PolicyError as exc:
        return _error_response(request, category=exc.category, status=exc.status, trace_id=trace_id)
    except IdentityError as exc:
        return _error_response(request, category=exc.category, status=exc.status, trace_id=trace_id)
    except GatewayError as exc:
        logger.warning("template_edit_failed category=%s tenant=%s trace=%s", exc.category, identity.tenant_id, trace_id)
        return _error_response(request, category=exc.category, status=exc.status, trace_id=trace_id)
    except EmbedError as exc:
        return _error_response(request, category=exc.category, status=exc.status, trace_id=trace_id)
    logger.info("template_edit_ok template_id=%s tenant=%s trace=%s", template_id, identity.tenant_id, trace_id)
    response = HttpResponseRedirect(embed_url)
    response.status_code = 303
    response["Cache-Control"] = "no-store"
    response["Referrer-Policy"] = "no-referrer"
    return response


def api_template_list_update(request: HttpRequest) -> HttpResponse:
    """修改当前租户可写流程的名称。"""
    method_error = _require_method(request, ("POST",))
    if method_error:
        return method_error
    trace_id = new_trace_id()
    if not settings.LAB_ENABLE_TEMPLATE_LIST:
        return _json(_error_payload("template_list_disabled", trace_id), 403)
    try:
        identity = resolve_identity(request)
    except IdentityError as exc:
        return _json(_error_payload(exc.category, trace_id), exc.status)
    if not settings.LAB_ENABLE_PROVISION:
        return _json(_error_payload("provision_disabled", trace_id), 403)
    try:
        data = _parse_json_fields(request, required={"template_id", "name"})
        template_id = _validate_template_id(data.get("template_id"))
        raw_name = data.get("name")
        if not isinstance(raw_name, str):
            raise RequestError("template_name_invalid")
        name = raw_name.strip()
        if not 1 <= len(name) <= 128 or any(ord(ch) < 32 for ch in name):
            raise RequestError("template_name_invalid")
    except RequestError as exc:
        return _json(_error_payload(exc.category, trace_id), exc.status)
    try:
        config = policy.load_config()
        credential = get_user_credential(request, identity)
        gateway = get_gateway()
        _, target = _find_visible_template(
            gateway=gateway,
            config=config,
            identity=identity,
            credential=credential,
            template_id=template_id,
        )
        if target is None:
            return _json(_error_payload("template_not_visible", trace_id), 403)
        if not _is_template_writable(identity, target):
            return _json(_error_payload("template_not_writable", trace_id), 403)
        user_permission = grants.user_grant_map(config.space_id, identity.tenant_id, identity.username).get(template_id, "")
        if not (_capability_flags(identity, config)["edit"] or user_permission == "edit"):
            return _json(_error_payload("template_edit_not_allowed", trace_id), 403)
        updated = gateway.update_template(
            space_id=config.space_id,
            template_id=template_id,
            name=name,
            tenant_id=identity.tenant_id,
            user_token=credential,
        )
    except policy.PolicyError as exc:
        return _json(_error_payload(exc.category, trace_id), exc.status)
    except IdentityError as exc:
        return _json(_error_payload(exc.category, trace_id), exc.status)
    except GatewayError as exc:
        logger.warning("template_update_failed category=%s tenant=%s trace=%s", exc.category, identity.tenant_id, trace_id)
        return _json(_error_payload(exc.category, trace_id), exc.status)
    logger.info("template_update_ok template_id=%s tenant=%s trace=%s", template_id, identity.tenant_id, trace_id)
    return _json(
        {
            "ok": True,
            "trace_id": trace_id,
            "updated": {
                "resource_type": updated.resource_type,
                "resource_id": updated.resource_id,
                "space_id": updated.space_id,
                "name": updated.name or name,
                "tenant": updated.tenant_id,
            },
        }
    )


def api_template_list_delete(request: HttpRequest) -> HttpResponse:
    """删除当前租户可写流程，并清理本应用内的流程授权。"""
    method_error = _require_method(request, ("POST",))
    if method_error:
        return method_error
    trace_id = new_trace_id()
    if not settings.LAB_ENABLE_TEMPLATE_LIST:
        return _json(_error_payload("template_list_disabled", trace_id), 403)
    try:
        identity = resolve_identity(request)
    except IdentityError as exc:
        return _json(_error_payload(exc.category, trace_id), exc.status)
    if not settings.LAB_ENABLE_PROVISION:
        return _json(_error_payload("provision_disabled", trace_id), 403)
    try:
        data = _parse_json_fields(request, required={"template_id"})
        template_id = _validate_template_id(data.get("template_id"))
    except RequestError as exc:
        return _json(_error_payload(exc.category, trace_id), exc.status)
    try:
        config = policy.load_config()
        permission_error = _require_edit_permission(identity, config, trace_id)
        if permission_error:
            return permission_error
        credential = get_user_credential(request, identity)
        gateway = get_gateway()
        _, target = _find_visible_template(
            gateway=gateway,
            config=config,
            identity=identity,
            credential=credential,
            template_id=template_id,
        )
        if target is None:
            return _json(_error_payload("template_not_visible", trace_id), 403)
        if not _is_template_writable(identity, target):
            return _json(_error_payload("template_not_writable", trace_id), 403)
        gateway.delete_template(
            space_id=config.space_id,
            template_id=template_id,
            tenant_id=identity.tenant_id,
            user_token=credential,
        )
        grants.delete_grants_for_template(
            space_id=config.space_id,
            tenant_id=identity.tenant_id,
            template_id=template_id,
        )
    except policy.PolicyError as exc:
        return _json(_error_payload(exc.category, trace_id), exc.status)
    except IdentityError as exc:
        return _json(_error_payload(exc.category, trace_id), exc.status)
    except GatewayError as exc:
        logger.warning("template_delete_failed category=%s tenant=%s trace=%s", exc.category, identity.tenant_id, trace_id)
        return _json(_error_payload(exc.category, trace_id), exc.status)
    logger.info("template_delete_ok template_id=%s tenant=%s trace=%s", template_id, identity.tenant_id, trace_id)
    return _json({"ok": True, "trace_id": trace_id, "deleted": {"resource_type": "TEMPLATE", "resource_id": template_id}})


def api_template_list_users(request: HttpRequest) -> HttpResponse:
    """返回当前租户内可用于流程授权的其他有效用户。"""
    method_error = _require_method(request, ("GET",))
    if method_error:
        return method_error
    trace_id = new_trace_id()
    if not settings.LAB_ENABLE_TEMPLATE_LIST:
        return _json(_error_payload("template_list_disabled", trace_id), 403)
    try:
        identity = resolve_identity(request)
    except IdentityError as exc:
        return _json(_error_payload(exc.category, trace_id), exc.status)
    if not settings.LAB_ENABLE_PROVISION:
        return _json(_error_payload("provision_disabled", trace_id), 403)
    try:
        config = policy.load_config()
    except policy.PolicyError as exc:
        return _json(_error_payload(exc.category, trace_id), exc.status)
    permission_error = _require_edit_permission(identity, config, trace_id)
    if permission_error:
        return permission_error
    return _json({"ok": True, "trace_id": trace_id, "users": list_tenant_users(identity)})


def api_template_list_grants(request: HttpRequest) -> HttpResponse:
    """列出指定流程的本地授权记录。"""
    method_error = _require_method(request, ("GET",))
    if method_error:
        return method_error
    trace_id = new_trace_id()
    if not settings.LAB_ENABLE_TEMPLATE_LIST:
        return _json(_error_payload("template_list_disabled", trace_id), 403)
    try:
        identity = resolve_identity(request)
    except IdentityError as exc:
        return _json(_error_payload(exc.category, trace_id), exc.status)
    if not settings.LAB_ENABLE_PROVISION:
        return _json(_error_payload("provision_disabled", trace_id), 403)
    try:
        config = policy.load_config()
    except policy.PolicyError as exc:
        return _json(_error_payload(exc.category, trace_id), exc.status)
    permission_error = _require_edit_permission(identity, config, trace_id)
    if permission_error:
        return permission_error
    try:
        params = request.GET.dict()
        if set(params) != {"template_id"}:
            raise RequestError("unexpected_parameter")
        template_id = _validate_template_id(params.get("template_id"))
    except RequestError as exc:
        return _json(_error_payload(exc.category, trace_id), exc.status)
    try:
        credential = get_user_credential(request, identity)
        gateway = get_gateway()
        _, target = _find_visible_template(
            gateway=gateway,
            config=config,
            identity=identity,
            credential=credential,
            template_id=template_id,
        )
        if target is None:
            return _json(_error_payload("template_not_visible", trace_id), 403)
        if not _is_template_writable(identity, target):
            return _json(_error_payload("template_not_writable", trace_id), 403)
    except policy.PolicyError as exc:
        return _json(_error_payload(exc.category, trace_id), exc.status)
    except IdentityError as exc:
        return _json(_error_payload(exc.category, trace_id), exc.status)
    except GatewayError as exc:
        return _json(_error_payload(exc.category, trace_id), exc.status)
    return _json(
        {
            "ok": True,
            "trace_id": trace_id,
            "grants": grants.list_grants(config.space_id, identity.tenant_id, template_id),
        }
    )


def api_template_list_grant(request: HttpRequest) -> HttpResponse:
    """将当前租户的流程授权给同租户其他有效用户。"""
    method_error = _require_method(request, ("POST",))
    if method_error:
        return method_error
    trace_id = new_trace_id()
    if not settings.LAB_ENABLE_TEMPLATE_LIST:
        return _json(_error_payload("template_list_disabled", trace_id), 403)
    try:
        identity = resolve_identity(request)
    except IdentityError as exc:
        return _json(_error_payload(exc.category, trace_id), exc.status)
    if not settings.LAB_ENABLE_PROVISION:
        return _json(_error_payload("provision_disabled", trace_id), 403)
    try:
        config = policy.load_config()
    except policy.PolicyError as exc:
        return _json(_error_payload(exc.category, trace_id), exc.status)
    permission_error = _require_edit_permission(identity, config, trace_id)
    if permission_error:
        return permission_error
    try:
        data = _parse_json_fields(request, required={"template_id", "username", "permission"})
        template_id = _validate_template_id(data.get("template_id"))
        username = data.get("username")
        if not isinstance(username, str) or not username.strip() or username != username.strip():
            raise RequestError("template_grant_user_invalid")
        if len(username) > 128:
            raise RequestError("template_grant_user_invalid")
        permission = data.get("permission")
        if permission not in grants.VALID_PERMISSIONS:
            raise RequestError("template_grant_permission_invalid")
        if username == identity.username:
            raise RequestError("template_grant_self")
        if not is_tenant_user(identity, username):
            raise RequestError("template_grant_user_invalid")
    except RequestError as exc:
        return _json(_error_payload(exc.category, trace_id), exc.status)
    try:
        credential = get_user_credential(request, identity)
        gateway = get_gateway()
        _, target = _find_visible_template(
            gateway=gateway,
            config=config,
            identity=identity,
            credential=credential,
            template_id=template_id,
        )
        if target is None:
            return _json(_error_payload("template_not_visible", trace_id), 403)
        if not _is_template_writable(identity, target):
            return _json(_error_payload("template_not_writable", trace_id), 403)
        grants.save_grant(
            space_id=config.space_id,
            tenant_id=identity.tenant_id,
            template_id=template_id,
            username=username,
            permission=permission,
            granted_by=identity.username,
        )
    except policy.PolicyError as exc:
        return _json(_error_payload(exc.category, trace_id), exc.status)
    except IdentityError as exc:
        return _json(_error_payload(exc.category, trace_id), exc.status)
    except GatewayError as exc:
        return _json(_error_payload(exc.category, trace_id), exc.status)
    logger.info(
        "template_grant_saved template_id=%s tenant=%s permission=%s trace=%s",
        template_id,
        identity.tenant_id,
        permission,
        trace_id,
    )
    return _json(
        {
            "ok": True,
            "trace_id": trace_id,
            "grant": {"username": username, "permission": permission},
            "grants": grants.list_grants(config.space_id, identity.tenant_id, template_id),
        }
    )


def api_template_list_revoke(request: HttpRequest) -> HttpResponse:
    """撤销同租户用户对流程的本地授权。"""
    method_error = _require_method(request, ("POST",))
    if method_error:
        return method_error
    trace_id = new_trace_id()
    if not settings.LAB_ENABLE_TEMPLATE_LIST:
        return _json(_error_payload("template_list_disabled", trace_id), 403)
    try:
        identity = resolve_identity(request)
    except IdentityError as exc:
        return _json(_error_payload(exc.category, trace_id), exc.status)
    if not settings.LAB_ENABLE_PROVISION:
        return _json(_error_payload("provision_disabled", trace_id), 403)
    try:
        config = policy.load_config()
    except policy.PolicyError as exc:
        return _json(_error_payload(exc.category, trace_id), exc.status)
    permission_error = _require_edit_permission(identity, config, trace_id)
    if permission_error:
        return permission_error
    try:
        data = _parse_json_fields(request, required={"template_id", "username"})
        template_id = _validate_template_id(data.get("template_id"))
        username = data.get("username")
        if not isinstance(username, str) or not username.strip() or username != username.strip() or len(username) > 128:
            raise RequestError("template_grant_user_invalid")
    except RequestError as exc:
        return _json(_error_payload(exc.category, trace_id), exc.status)
    try:
        credential = get_user_credential(request, identity)
        gateway = get_gateway()
        _, target = _find_visible_template(
            gateway=gateway,
            config=config,
            identity=identity,
            credential=credential,
            template_id=template_id,
        )
        if target is None:
            return _json(_error_payload("template_not_visible", trace_id), 403)
        if not _is_template_writable(identity, target):
            return _json(_error_payload("template_not_writable", trace_id), 403)
        revoked = grants.revoke_grant(
            space_id=config.space_id,
            tenant_id=identity.tenant_id,
            template_id=template_id,
            username=username,
        ) > 0
    except policy.PolicyError as exc:
        return _json(_error_payload(exc.category, trace_id), exc.status)
    except IdentityError as exc:
        return _json(_error_payload(exc.category, trace_id), exc.status)
    except GatewayError as exc:
        return _json(_error_payload(exc.category, trace_id), exc.status)
    logger.info("template_grant_revoked template_id=%s tenant=%s revoked=%s trace=%s", template_id, identity.tenant_id, revoked, trace_id)
    return _json(
        {
            "ok": True,
            "trace_id": trace_id,
            "revoked": revoked,
            "grants": grants.list_grants(config.space_id, identity.tenant_id, template_id),
        }
    )


def _require_platform_admin(identity: Identity, trace_id: str) -> HttpResponse | None:
    if not getattr(settings, "LAB_ENABLE_PROVISION", False):
        return _json(_error_payload("provision_disabled", trace_id), 403)
    if not _platform_admin_allowed(identity):
        return _json(_error_payload("platform_admin_not_allowed", trace_id), 403)
    return None


def api_template_list_capabilities(request: HttpRequest) -> HttpResponse:
    """平台管理员查看所有租户用户及已授予的编辑/任务能力。"""
    method_error = _require_method(request, ("GET",))
    if method_error:
        return method_error
    trace_id = new_trace_id()
    if not settings.LAB_ENABLE_TEMPLATE_LIST:
        return _json(_error_payload("template_list_disabled", trace_id), 403)
    try:
        identity = resolve_identity(request)
    except IdentityError as exc:
        return _json(_error_payload(exc.category, trace_id), exc.status)
    permission_error = _require_platform_admin(identity, trace_id)
    if permission_error:
        return permission_error
    try:
        config = policy.load_config()
    except policy.PolicyError as exc:
        return _json(_error_payload(exc.category, trace_id), exc.status)
    return _json(
        {
            "ok": True,
            "trace_id": trace_id,
            "users": list_all_tenant_users(identity),
            "grants": capabilities.list_capabilities(config.space_id),
        }
    )


def api_template_list_capability(request: HttpRequest) -> HttpResponse:
    """平台管理员覆盖授予某用户编辑流程/任务操作能力。"""
    method_error = _require_method(request, ("POST",))
    if method_error:
        return method_error
    trace_id = new_trace_id()
    if not settings.LAB_ENABLE_TEMPLATE_LIST:
        return _json(_error_payload("template_list_disabled", trace_id), 403)
    try:
        identity = resolve_identity(request)
    except IdentityError as exc:
        return _json(_error_payload(exc.category, trace_id), exc.status)
    permission_error = _require_platform_admin(identity, trace_id)
    if permission_error:
        return permission_error
    try:
        data = _parse_json_fields(request, required={"username", "capabilities"})
        username = data.get("username")
        if not isinstance(username, str) or not username.strip() or username != username.strip() or len(username) > 128:
            raise RequestError("capability_user_invalid")
        raw_capabilities = data.get("capabilities")
        if not isinstance(raw_capabilities, list):
            raise RequestError("capability_invalid")
        if any(not isinstance(cap, str) or cap not in capabilities.VALID_CAPABILITIES for cap in raw_capabilities):
            raise RequestError("capability_invalid")
        if username == identity.username:
            raise RequestError("template_grant_self")
        target = find_directory_user(username)
        if target is None:
            raise RequestError("capability_user_invalid")
    except RequestError as exc:
        return _json(_error_payload(exc.category, trace_id), exc.status)
    try:
        config = policy.load_config()
        capabilities.set_user_capabilities(
            space_id=config.space_id,
            tenant_id=target["tenant_id"],
            username=username,
            capabilities=set(raw_capabilities),
            granted_by=identity.username,
        )
    except policy.PolicyError as exc:
        return _json(_error_payload(exc.category, trace_id), exc.status)
    logger.info(
        "user_capability_saved tenant=%s capabilities=%s trace=%s",
        target["tenant_id"],
        ",".join(sorted(set(raw_capabilities))),
        trace_id,
    )
    return _json(
        {
            "ok": True,
            "trace_id": trace_id,
            "grant": {
                "username": username,
                "tenant_id": target["tenant_id"],
                "capabilities": sorted(set(raw_capabilities)),
            },
            "grants": capabilities.list_capabilities(config.space_id),
        }
    )


def api_template_list_capability_revoke(request: HttpRequest) -> HttpResponse:
    """平台管理员撤销某用户的单项平台能力。"""
    method_error = _require_method(request, ("POST",))
    if method_error:
        return method_error
    trace_id = new_trace_id()
    if not settings.LAB_ENABLE_TEMPLATE_LIST:
        return _json(_error_payload("template_list_disabled", trace_id), 403)
    try:
        identity = resolve_identity(request)
    except IdentityError as exc:
        return _json(_error_payload(exc.category, trace_id), exc.status)
    permission_error = _require_platform_admin(identity, trace_id)
    if permission_error:
        return permission_error
    try:
        data = _parse_json_fields(request, required={"username", "capability"})
        username = data.get("username")
        if not isinstance(username, str) or not username.strip() or username != username.strip() or len(username) > 128:
            raise RequestError("capability_user_invalid")
        capability = data.get("capability")
        if capability not in capabilities.VALID_CAPABILITIES:
            raise RequestError("capability_invalid")
    except RequestError as exc:
        return _json(_error_payload(exc.category, trace_id), exc.status)
    try:
        config = policy.load_config()
        revoked = capabilities.revoke_capability_by_username(
            space_id=config.space_id,
            username=username,
            capability=capability,
        ) > 0
    except policy.PolicyError as exc:
        return _json(_error_payload(exc.category, trace_id), exc.status)
    logger.info("user_capability_revoked capability=%s revoked=%s trace=%s", capability, revoked, trace_id)
    return _json(
        {
            "ok": True,
            "trace_id": trace_id,
            "revoked": revoked,
            "grants": capabilities.list_capabilities(config.space_id),
        }
    )


def api_embed_ticket(request: HttpRequest) -> HttpResponse:
    """表单 POST：校验登录、CSRF、业务授权并签发，303 跳转到固定画布路由。"""
    method_error = _require_method(request, ("POST",))
    if method_error:
        return method_error
    trace_id = new_trace_id()
    try:
        identity = resolve_identity(request)
    except IdentityError as exc:
        return _error_response(request, category=exc.category, status=exc.status, trace_id=trace_id)

    summary = _identity_summary(identity)
    try:
        scenario_key = _parse_scenario_body(request)
    except RequestError as exc:
        append_report(
            request,
            scenario="unknown",
            entry="iframe",
            identity_summary=summary,
            result="denied",
            category=exc.category,
            trace_id=trace_id,
        )
        return _error_response(request, category=exc.category, status=exc.status, trace_id=trace_id)

    try:
        resolved = policy.authorize(identity, scenario_key)
    except policy.PolicyError as exc:
        append_report(
            request,
            scenario=scenario_key,
            entry="iframe",
            identity_summary=summary,
            result="denied",
            category=exc.category,
            trace_id=trace_id,
        )
        return _error_response(request, category=exc.category, status=exc.status, trace_id=trace_id)

    try:
        credential = get_user_credential(request, identity)
        grant = get_gateway().apply_token(
            resolved,
            tenant_id=identity.tenant_id,
            username=identity.username,
            user_token=credential,
        )
        embed_url = build_embed_url(request, resolved, grant.token)
    except IdentityError as exc:
        append_report(
            request,
            scenario=resolved.key,
            entry="iframe",
            identity_summary=summary,
            result="denied",
            category=exc.category,
            trace_id=trace_id,
        )
        return _error_response(request, category=exc.category, status=exc.status, trace_id=trace_id)
    except GatewayError as exc:
        append_report(
            request,
            scenario=resolved.key,
            entry="iframe",
            identity_summary=summary,
            result="error",
            category=exc.category,
            http_status=exc.http_status,
            trace_id=trace_id,
        )
        return _error_response(request, category=exc.category, status=exc.status, trace_id=trace_id)
    except EmbedError as exc:
        append_report(
            request,
            scenario=resolved.key,
            entry="iframe",
            identity_summary=summary,
            result="error",
            category=exc.category,
            trace_id=trace_id,
        )
        return _error_response(request, category=exc.category, status=exc.status, trace_id=trace_id)

    append_report(
        request,
        scenario=resolved.key,
        entry="iframe",
        identity_summary=summary,
        result="ok",
        category="",
        http_status=303,
        trace_id=trace_id,
        detail="已签发并跳转固定画布路由，加载事件仅代表已导航，需人工核对画布",
    )
    logger.info("embed_ok scenario=%s tenant=%s trace=%s", resolved.key, identity.tenant_id, trace_id)
    response = HttpResponseRedirect(embed_url)
    response.status_code = 303
    response["Cache-Control"] = "no-store"
    response["Referrer-Policy"] = "no-referrer"
    return response


def _grants_key(identity: Identity, scenario_key: str) -> str:
    return f"{identity.tenant_id}|{identity.username}|{scenario_key}"


def _prune_grants(raw: Any) -> dict:
    """清理过期或结构异常的已申请 Token 记录。"""
    now = datetime.now(dt_timezone.utc)
    cleaned: dict = {}
    if not isinstance(raw, dict):
        return cleaned
    for key, value in raw.items():
        if not isinstance(key, str) or not isinstance(value, dict):
            continue
        expires_at = value.get("expires_at")
        try:
            parsed = datetime.fromisoformat(str(expires_at))
        except (TypeError, ValueError):
            continue
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt_timezone.utc)
        if parsed > now and isinstance(value.get("token"), str):
            cleaned[key] = value
    return cleaned


def _lookup_grant(request: HttpRequest, identity: Identity, scenario_key: str) -> tuple[dict | None, bool]:
    """读取当前身份与场景对应的已申请 Token，区分未申请与已过期。"""
    raw = request.session.get(GRANTS_SESSION_KEY)
    if not isinstance(raw, dict):
        return None, False
    key = _grants_key(identity, scenario_key)
    stored = raw.get(key)
    if not isinstance(stored, dict) or not isinstance(stored.get("token"), str):
        return None, False
    expires_at = stored.get("expires_at")
    try:
        parsed = datetime.fromisoformat(str(expires_at))
    except (TypeError, ValueError):
        raw.pop(key, None)
        request.session[GRANTS_SESSION_KEY] = raw
        request.session.modified = True
        return None, True
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt_timezone.utc)
    if parsed <= datetime.now(dt_timezone.utc):
        raw.pop(key, None)
        request.session[GRANTS_SESSION_KEY] = raw
        request.session.modified = True
        return None, True
    return stored, False


def _grant_public_payload(resolved: policy.ResolvedScenario, stored: dict, trace_id: str) -> dict:
    """返回给页面的脱敏签发结果，绝不包含票据内容。"""
    return {
        "scenario": resolved.key,
        "label": resolved.label,
        "resource_type": resolved.resource_type,
        "resource_id": resolved.resource_id,
        "permission_type": resolved.permission_type,
        "space_id": resolved.space_id,
        "expires_at": stored["expires_at"],
        "token_hint": "票据内容已隐藏",
        "token_length": len(stored["token"]),
        "trace_id": trace_id,
    }


def api_token_apply(request: HttpRequest) -> HttpResponse:
    """显式申请资源 Token：仅返回脱敏元数据，原始票据保存在服务端会话。"""
    method_error = _require_method(request, ("POST",))
    if method_error:
        return method_error
    trace_id = new_trace_id()
    try:
        identity = resolve_identity(request)
    except IdentityError as exc:
        return _json(_error_payload(exc.category, trace_id), exc.status)

    summary = _identity_summary(identity)
    try:
        scenario_key = _parse_scenario_body(request)
    except RequestError as exc:
        append_report(
            request,
            scenario="unknown",
            entry="token",
            identity_summary=summary,
            result="denied",
            category=exc.category,
            trace_id=trace_id,
        )
        return _json(_error_payload(exc.category, trace_id), exc.status)

    try:
        resolved = policy.authorize(identity, scenario_key)
    except policy.PolicyError as exc:
        append_report(
            request,
            scenario=scenario_key,
            entry="token",
            identity_summary=summary,
            result="denied",
            category=exc.category,
            trace_id=trace_id,
        )
        return _json(_error_payload(exc.category, trace_id), exc.status)

    try:
        credential = get_user_credential(request, identity)
        grant = get_gateway().apply_token(
            resolved,
            tenant_id=identity.tenant_id,
            username=identity.username,
            user_token=credential,
        )
    except IdentityError as exc:
        append_report(
            request,
            scenario=resolved.key,
            entry="token",
            identity_summary=summary,
            result="denied",
            category=exc.category,
            trace_id=trace_id,
        )
        return _json(_error_payload(exc.category, trace_id), exc.status)
    except GatewayError as exc:
        append_report(
            request,
            scenario=resolved.key,
            entry="token",
            identity_summary=summary,
            result="error",
            category=exc.category,
            http_status=exc.http_status,
            trace_id=trace_id,
        )
        return _json(_error_payload(exc.category, trace_id), exc.status)

    grants = _prune_grants(request.session.get(GRANTS_SESSION_KEY))
    stored = {
        "token": grant.token,
        "expires_at": grant.expires_at.astimezone(dt_timezone.utc).isoformat(timespec="seconds"),
        "resource_type": grant.resource_type,
        "resource_id": grant.resource_id,
        "permission_type": grant.permission_type,
        "space_id": grant.space_id,
        "owner": f"{identity.tenant_id}|{identity.username}",
    }
    grants[_grants_key(identity, resolved.key)] = stored
    request.session[GRANTS_SESSION_KEY] = dict(list(grants.items())[-20:])
    request.session.modified = True

    append_report(
        request,
        scenario=resolved.key,
        entry="token",
        identity_summary=summary,
        result="ok",
        http_status=200,
        trace_id=trace_id,
        detail=f"已申请 Token，权限 {resolved.permission_type}，内容已隐藏",
    )
    logger.info("token_apply_ok scenario=%s tenant=%s trace=%s", resolved.key, identity.tenant_id, trace_id)
    return _json(
        {
            "ok": True,
            "trace_id": trace_id,
            "grant": _grant_public_payload(resolved, stored, trace_id),
        }
    )


def api_embed_launch(request: HttpRequest) -> HttpResponse:
    """使用已申请的 Token 303 跳转到固定画布路由，不会自动重新申请。"""
    method_error = _require_method(request, ("POST",))
    if method_error:
        return method_error
    trace_id = new_trace_id()
    try:
        identity = resolve_identity(request)
    except IdentityError as exc:
        return _error_response(request, category=exc.category, status=exc.status, trace_id=trace_id)

    summary = _identity_summary(identity)
    try:
        scenario_key = _parse_scenario_body(request)
    except RequestError as exc:
        append_report(
            request,
            scenario="unknown",
            entry="iframe",
            identity_summary=summary,
            result="denied",
            category=exc.category,
            trace_id=trace_id,
        )
        return _error_response(request, category=exc.category, status=exc.status, trace_id=trace_id)

    try:
        resolved = policy.authorize(identity, scenario_key)
    except policy.PolicyError as exc:
        append_report(
            request,
            scenario=scenario_key,
            entry="iframe",
            identity_summary=summary,
            result="denied",
            category=exc.category,
            trace_id=trace_id,
        )
        return _error_response(request, category=exc.category, status=exc.status, trace_id=trace_id)

    stored, was_expired = _lookup_grant(request, identity, resolved.key)
    if not isinstance(stored, dict):
        category = "token_expired" if was_expired else "token_not_applied"
        status_code = 403 if was_expired else 409
        append_report(
            request,
            scenario=resolved.key,
            entry="iframe",
            identity_summary=summary,
            result="denied",
            category=category,
            trace_id=trace_id,
        )
        return _error_response(
            request,
            category=category,
            status=status_code,
            trace_id=trace_id,
        )

    owner_ok = (
        stored.get("owner") == f"{identity.tenant_id}|{identity.username}"
        and stored.get("resource_type") == resolved.resource_type
        and str(stored.get("resource_id")) == resolved.resource_id
        and stored.get("permission_type") == resolved.permission_type
        and str(stored.get("space_id")) == resolved.space_id
    )
    if not owner_ok:
        current_grants = request.session.get(GRANTS_SESSION_KEY)
        if isinstance(current_grants, dict):
            current_grants.pop(_grants_key(identity, resolved.key), None)
            request.session[GRANTS_SESSION_KEY] = current_grants
            request.session.modified = True
        append_report(
            request,
            scenario=resolved.key,
            entry="iframe",
            identity_summary=summary,
            result="denied",
            category="grant_invalid",
            trace_id=trace_id,
        )
        return _error_response(request, category="grant_invalid", status=403, trace_id=trace_id)

    try:
        embed_url = build_embed_url(request, resolved, stored["token"])
    except EmbedError as exc:
        current_grants = request.session.get(GRANTS_SESSION_KEY)
        if isinstance(current_grants, dict):
            current_grants.pop(_grants_key(identity, resolved.key), None)
            request.session[GRANTS_SESSION_KEY] = current_grants
            request.session.modified = True
        append_report(
            request,
            scenario=resolved.key,
            entry="iframe",
            identity_summary=summary,
            result="error",
            category=exc.category,
            trace_id=trace_id,
        )
        return _error_response(request, category=exc.category, status=exc.status, trace_id=trace_id)

    append_report(
        request,
        scenario=resolved.key,
        entry="iframe",
        identity_summary=summary,
        result="ok",
        http_status=303,
        trace_id=trace_id,
        detail="使用已申请 Token 跳转固定画布路由（未重新申请）",
    )
    logger.info("embed_launch_ok scenario=%s tenant=%s trace=%s", resolved.key, identity.tenant_id, trace_id)
    response = HttpResponseRedirect(embed_url)
    response.status_code = 303
    response["Cache-Control"] = "no-store"
    response["Referrer-Policy"] = "no-referrer"
    return response


def api_sdk_check(request: HttpRequest) -> HttpResponse:
    """按同一身份与场景独立签发并调用 SDK 只读接口，返回脱敏核对字段。"""
    method_error = _require_method(request, ("POST",))
    if method_error:
        return method_error
    trace_id = new_trace_id()
    try:
        identity = resolve_identity(request)
    except IdentityError as exc:
        return _json(_error_payload(exc.category, trace_id), exc.status)

    summary = _identity_summary(identity)
    try:
        scenario_key = _parse_scenario_body(request)
    except RequestError as exc:
        append_report(
            request,
            scenario="unknown",
            entry="sdk",
            identity_summary=summary,
            result="denied",
            category=exc.category,
            trace_id=trace_id,
        )
        return _json(_error_payload(exc.category, trace_id), exc.status)

    try:
        resolved = policy.authorize(identity, scenario_key)
        if not resolved.sdk_enabled:
            raise policy.PolicyError("sdk_not_enabled", 403)
    except policy.PolicyError as exc:
        append_report(
            request,
            scenario=scenario_key,
            entry="sdk",
            identity_summary=summary,
            result="denied",
            category=exc.category,
            trace_id=trace_id,
        )
        return _json(_error_payload(exc.category, trace_id), exc.status)

    try:
        credential = get_user_credential(request, identity)
        gateway = get_gateway()
        grant = gateway.apply_token(
            resolved,
            tenant_id=identity.tenant_id,
            username=identity.username,
            user_token=credential,
        )
        fields = gateway.sdk_check(
            resolved,
            tenant_id=identity.tenant_id,
            username=identity.username,
            user_token=credential,
            token=grant.token,
        )
    except IdentityError as exc:
        append_report(
            request,
            scenario=resolved.key,
            entry="sdk",
            identity_summary=summary,
            result="denied",
            category=exc.category,
            trace_id=trace_id,
        )
        return _json(_error_payload(exc.category, trace_id), exc.status)
    except GatewayError as exc:
        append_report(
            request,
            scenario=resolved.key,
            entry="sdk",
            identity_summary=summary,
            result="error",
            category=exc.category,
            http_status=exc.http_status,
            trace_id=trace_id,
        )
        return _json(_error_payload(exc.category, trace_id), exc.status)

    detail = (
        f"资源匹配={fields.get('resource_id_matched')}，"
        f"版本标记={'published' if fields.get('published_marker') else 'draft_or_empty'}"
    )
    append_report(
        request,
        scenario=resolved.key,
        entry="sdk",
        identity_summary=summary,
        result="ok",
        http_status=200,
        version=str(fields.get("version") or ""),
        trace_id=trace_id,
        detail=redact_text(detail),
    )
    return _json(
        {
            "ok": True,
            "trace_id": trace_id,
            "scenario": resolved.key,
            "fields": fields,
        }
    )


def _api_template_manage(request: HttpRequest, action: str) -> HttpResponse:
    """流程列表页的创建/复制流程与创建任务操作；目标必须在当前租户可见范围内。"""
    method_error = _require_method(request, ("POST",))
    if method_error:
        return method_error
    trace_id = new_trace_id()
    try:
        identity = resolve_identity(request)
    except IdentityError as exc:
        return _json(_error_payload(exc.category, trace_id), exc.status)
    if not settings.LAB_ENABLE_PROVISION:
        return _json(_error_payload("provision_disabled", trace_id), 403)
    try:
        if action == "create":
            _parse_empty_json_body(request)
            template_id = ""
        else:
            template_id = _parse_template_open_body(request)
    except RequestError as exc:
        return _json(_error_payload(exc.category, trace_id), exc.status)

    try:
        config = policy.load_config()
        flags = _capability_flags(identity, config)
        allowed = flags["task"] if action == "task" else flags["edit"]
        if not allowed:
            return _json(_error_payload("provision_not_allowed", trace_id), 403)
        credential = get_user_credential(request, identity)
        gateway = get_gateway()
        if action in ("copy", "task"):
            visible_templates = gateway.list_templates(
                space_id=config.space_id,
                tenant_id=identity.tenant_id,
                user_token=credential,
            )
            target = next((item for item in visible_templates if item.get("id") == template_id), None)
            if target is None:
                return _json(_error_payload("template_not_visible", trace_id), 403)
            if action == "task" and not target.get("version"):
                return _json(_error_payload("template_not_published", trace_id), 409)
        if action == "create":
            created = gateway.create_template(
                space_id=config.space_id,
                name=_provision_name("lab-new", identity.tenant_id),
                username=identity.username,
                tenant_id=identity.tenant_id,
                user_token=credential,
            )
        elif action == "copy":
            created = gateway.copy_template(
                space_id=config.space_id,
                source_template_id=template_id,
                name=_provision_name("lab-copy", identity.tenant_id),
                username=identity.username,
                tenant_id=identity.tenant_id,
                user_token=credential,
            )
        else:
            created = gateway.create_task(
                space_id=config.space_id,
                template_id=template_id,
                name=_provision_name("lab-task", identity.tenant_id),
                username=identity.username,
                tenant_id=identity.tenant_id,
                user_token=credential,
            )
    except policy.PolicyError as exc:
        return _json(_error_payload(exc.category, trace_id), exc.status)
    except IdentityError as exc:
        return _json(_error_payload(exc.category, trace_id), exc.status)
    except GatewayError as exc:
        logger.warning(
            "template_manage_failed action=%s category=%s tenant=%s trace=%s",
            action,
            exc.category,
            identity.tenant_id,
            trace_id,
        )
        return _json(_error_payload(exc.category, trace_id), exc.status)
    logger.info("template_manage_ok action=%s tenant=%s trace=%s", action, identity.tenant_id, trace_id)
    return _json(
        {
            "ok": True,
            "trace_id": trace_id,
            "created": {
                "resource_type": created.resource_type,
                "resource_id": created.resource_id,
                "space_id": created.space_id,
                "name": created.name,
                "tenant": created.tenant_id,
            },
        }
    )


def api_template_list_create(request: HttpRequest) -> HttpResponse:
    """在当前租户下创建一个新流程。"""
    return _api_template_manage(request, "create")


def api_template_list_copy(request: HttpRequest) -> HttpResponse:
    """复制当前租户可见流程为本租户副本。"""
    return _api_template_manage(request, "copy")


def api_template_list_task(request: HttpRequest) -> HttpResponse:
    """从当前租户可见且已发布流程创建本租户任务（不启动）。"""
    return _api_template_manage(request, "task")


def api_report(request: HttpRequest) -> HttpResponse:
    """导出当前会话的脱敏验收记录，或更新人工确认结论。"""
    if request.method == "GET":
        return _json({"ok": True, "items": get_report(request)})
    if request.method != "POST":
        return _json(_error_payload("method_not_allowed", new_trace_id()), 405)
    content_type = (request.content_type or "").lower()
    if "application/json" in content_type:
        try:
            data = json.loads(request.body.decode("utf-8") or "{}")
        except (ValueError, UnicodeDecodeError):
            return _json(_error_payload("body_invalid", new_trace_id()), 400)
    else:
        data = request.POST.dict()
    if not isinstance(data, dict):
        return _json(_error_payload("body_invalid", new_trace_id()), 400)
    record_id = data.get("id")
    conclusion = data.get("conclusion")
    if not isinstance(record_id, str) or not isinstance(conclusion, str):
        return _json(_error_payload("body_invalid", new_trace_id()), 400)
    if not update_conclusion(request, record_id, conclusion):
        return _json(_error_payload("report_item_invalid", new_trace_id()), 404)
    return _json({"ok": True})


def csrf_failure_view(request: HttpRequest, reason: str = "") -> HttpResponse:
    """CSRF 校验失败时返回脱敏错误页，不暴露原因细节。"""
    trace_id = new_trace_id()
    lowered = (reason or "").lower()
    if "origin" in lowered or "referer" in lowered:
        reason_kind = "origin_mismatch"
    elif "cookie not set" in lowered:
        reason_kind = "cookie_missing"
    elif "incorrect" in lowered:
        reason_kind = "token_incorrect"
    elif "missing" in lowered:
        reason_kind = "token_missing"
    else:
        reason_kind = "other"
    logger.warning("csrf_failed trace=%s reason=%s", trace_id, reason_kind)
    return _error_response(request, category="csrf_failed", status=403, trace_id=trace_id)


for _exempt_view in (healthz, readyz, logout_view, switch_account_view, csrf_failure_view):
    _exempt_view.login_exempt = True
