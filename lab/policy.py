"""场景白名单与业务授权策略。

前端只能提交场景键；资源编号、权限类型、页面类型和目标租户全部由服务端
配置与可信身份决定，禁止回退到历史空间或接受前端传入的目标地址。
"""

import re
from dataclasses import dataclass
from typing import Any

from django.conf import settings

from lab.identity import Identity, VALID_ROLES
from lab.mock_data import MOCK_SCENARIOS

SCENARIO_KEY_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
RESOURCE_ID_PATTERN = re.compile(r"^[1-9][0-9]{0,15}$")
SPACE_ID_PATTERN = re.compile(r"^[1-9][0-9]{0,15}$")

ALLOWED_KINDS: dict[str, dict[str, str]] = {
    "template_view": {
        "resource_type": "TEMPLATE",
        "permission_type": "VIEW",
        "path": "template/view/{resource_id}/?space_id={space_id}&token={token}",
    },
    "template_edit": {
        "resource_type": "TEMPLATE",
        "permission_type": "EDIT",
        # BKFlow 开启版本管理且模板尚无草稿时，直接打开 template/edit 不会初始化草稿、
        # 不显示保存/发布按钮；固定使用视图入口携带 EDIT 票据，进入后点击“编辑”进入草稿态。
        "path": "template/view/{resource_id}/?space_id={space_id}&token={token}",
    },
    "task_view": {
        "resource_type": "TASK",
        "permission_type": "VIEW",
        "path": "taskflow/execute/{space_id}/?instanceId={resource_id}&token={token}",
    },
}


class PolicyError(Exception):
    """业务策略拒绝或配置异常。"""

    def __init__(self, category: str, status: int = 403) -> None:
        super().__init__(category)
        self.category = category
        self.status = status


@dataclass(frozen=True)
class ResolvedScenario:
    """已针对当前身份解析完成的固定场景。"""

    key: str
    label: str
    kind: str
    resource_type: str
    permission_type: str
    resource_id: str
    space_id: str
    sdk_enabled: bool
    path_template: str


@dataclass(frozen=True)
class ScenarioConfig:
    space_id: str
    scenarios: dict[str, dict]


def load_config() -> ScenarioConfig:
    """读取并校验当前模式的场景配置；缺失或非法时拒绝服务。"""
    if settings.LAB_MODE == "mock":
        if not settings.LAB_MOCK_ALLOWED:
            raise PolicyError("mock_mode_forbidden", 503)
        raw = getattr(settings, "LAB_SCENARIOS", None) or MOCK_SCENARIOS
    elif settings.LAB_MODE == "pmc":
        raw = getattr(settings, "LAB_SCENARIOS", None)
    else:
        raise PolicyError("mode_invalid", 503)

    if not isinstance(raw, dict):
        raise PolicyError("scenarios_not_configured", 503)
    space_id = str(raw.get("space_id", "")).strip()
    if not SPACE_ID_PATTERN.match(space_id):
        raise PolicyError("space_id_invalid", 503)
    scenarios = raw.get("scenarios")
    if not isinstance(scenarios, dict) or not scenarios:
        raise PolicyError("scenarios_not_configured", 503)
    return ScenarioConfig(space_id=space_id, scenarios=scenarios)


def _validate_scenario(key: str, raw: Any, space_id: str) -> ResolvedScenario:
    """校验单条场景配置，并解析当前租户对应的固定资源编号。"""
    if not isinstance(raw, dict):
        raise PolicyError("scenario_config_invalid", 503)
    kind = raw.get("kind")
    if kind not in ALLOWED_KINDS:
        raise PolicyError("scenario_kind_invalid", 503)
    resources = raw.get("resources")
    if not isinstance(resources, dict) or not resources:
        raise PolicyError("scenario_resources_invalid", 503)
    label = raw.get("label") or key
    return ResolvedScenario(
        key=key,
        label=str(label)[:64],
        kind=kind,
        resource_type=ALLOWED_KINDS[kind]["resource_type"],
        permission_type=ALLOWED_KINDS[kind]["permission_type"],
        resource_id="",
        space_id=space_id,
        sdk_enabled=bool(raw.get("sdk")),
        path_template=ALLOWED_KINDS[kind]["path"],
    )


def _check_feature(kind: str) -> None:
    if kind == "template_edit" and not settings.LAB_ENABLE_EDIT:
        raise PolicyError("feature_edit_disabled", 403)
    if kind == "task_view" and not settings.LAB_ENABLE_TASK:
        raise PolicyError("feature_task_disabled", 403)


def _resolve_resource(raw: dict, tenant_id: str) -> str:
    resources = raw.get("resources") or {}
    resource_id = resources.get(tenant_id, resources.get("*"))
    if not isinstance(resource_id, str) or not RESOURCE_ID_PATTERN.match(resource_id):
        raise PolicyError("resource_not_configured", 403)
    return resource_id


def authorize(identity: Identity, scenario_key: Any) -> ResolvedScenario:
    """校验身份对指定场景的业务权限，返回固定签发目标。"""
    if not isinstance(scenario_key, str) or not SCENARIO_KEY_PATTERN.match(scenario_key):
        raise PolicyError("scenario_invalid", 400)
    config = load_config()
    raw = config.scenarios.get(scenario_key)
    if not isinstance(raw, dict):
        raise PolicyError("scenario_unknown", 400)

    resolved = _validate_scenario(scenario_key, raw, config.space_id)
    allowed_tenants = raw.get("allowed_tenants")
    if not isinstance(allowed_tenants, list) or identity.tenant_id not in allowed_tenants:
        raise PolicyError("tenant_not_allowed", 403)
    allowed_roles = raw.get("allowed_roles")
    if not isinstance(allowed_roles, list) or not (set(identity.roles) & set(allowed_roles)):
        raise PolicyError("role_not_allowed", 403)
    _check_feature(resolved.kind)
    resource_id = _resolve_resource(raw, identity.tenant_id)
    return ResolvedScenario(
        key=resolved.key,
        label=resolved.label,
        kind=resolved.kind,
        resource_type=resolved.resource_type,
        permission_type=resolved.permission_type,
        resource_id=resource_id,
        space_id=resolved.space_id,
        sdk_enabled=resolved.sdk_enabled,
        path_template=resolved.path_template,
    )


def list_authorized(identity: Identity) -> list[dict]:
    """返回当前身份可见的场景目录，隐藏未授权场景及其资源。"""
    config = load_config()
    visible: list[dict] = []
    for key in config.scenarios:
        try:
            resolved = authorize(identity, key)
        except PolicyError:
            continue
        visible.append(
            {
                "scenario": resolved.key,
                "label": resolved.label,
                "kind": resolved.kind,
                "permission_type": resolved.permission_type,
                "resource_type": resolved.resource_type,
                "resource_id": resolved.resource_id,
                "embed": True,
                "sdk": resolved.sdk_enabled,
            }
        )
    return visible
