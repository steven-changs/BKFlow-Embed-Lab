"""本地模拟模式的目录、场景和网关模拟数据。

仅当 LAB_MODE=mock 且不在蓝鲸平台环境时才允许被启用，真实环境禁止使用。
"""

MOCK_SPACE_ID = "900"

# 模拟登录目录：包含正常、同显示名不同稳定身份、禁用、缺失租户和名单外用户。
MOCK_DIRECTORY: dict[str, dict] = {
    "system_admin": {
        "username": "system_admin",
        "stable_id": "sys-admin-001",
        "display_name": "系统管理员",
        "tenant_id": "system",
        "is_active": True,
    },
    "canway_alice": {
        "username": "canway_alice",
        "stable_id": "cw-alice-001",
        "display_name": "张三",
        "tenant_id": "canway",
        "is_active": True,
    },
    "canway_editor": {
        "username": "canway_editor",
        "stable_id": "cw-editor-001",
        "display_name": "李四",
        "tenant_id": "canway",
        "is_active": True,
    },
    "zhongjin_alice": {
        "username": "zhongjin_alice",
        "stable_id": "zj-alice-001",
        "display_name": "张三",
        "tenant_id": "zhongjin",
        "is_active": True,
    },
    "system-normal1": {
        "username": "system-normal1",
        "stable_id": "sys-normal1-001",
        "display_name": "system-normal1",
        "tenant_id": "system",
        "is_active": True,
    },
    "canway-normal1": {
        "username": "canway-normal1",
        "stable_id": "cw-normal1-001",
        "display_name": "canway-normal1",
        "tenant_id": "canway",
        "is_active": True,
    },
    "zhongjin-normal1": {
        "username": "zhongjin-normal1",
        "stable_id": "zj-normal1-001",
        "display_name": "zhongjin-normal1",
        "tenant_id": "zhongjin",
        "is_active": True,
    },
    "outsider": {
        "username": "outsider",
        "stable_id": "out-001",
        "display_name": "名单外用户",
        "tenant_id": "canway",
        "is_active": True,
    },
    "disabled_user": {
        "username": "disabled_user",
        "stable_id": "dis-001",
        "display_name": "禁用用户",
        "tenant_id": "canway",
        "is_active": False,
    },
    "no_tenant_user": {
        "username": "no_tenant_user",
        "stable_id": "notenant-001",
        "display_name": "缺失租户用户",
        "tenant_id": "",
        "is_active": True,
    },
}

# 允许登录并签发模拟票据的测试名单（与真实模式 LAB_USERS 结构一致）。
MOCK_ALLOWLIST: dict[str, dict] = {
    "system_admin": {"tenant_id": "system", "roles": ["space_admin", "editor", "viewer"]},
    "canway_alice": {"tenant_id": "canway", "roles": ["viewer"]},
    "canway_editor": {"tenant_id": "canway", "roles": ["editor", "viewer"]},
    "zhongjin_alice": {"tenant_id": "zhongjin", "roles": ["viewer"]},
    "system-normal1": {"tenant_id": "system", "roles": ["viewer"]},
    "canway-normal1": {"tenant_id": "canway", "roles": ["viewer"]},
    "zhongjin-normal1": {"tenant_id": "zhongjin", "roles": ["viewer"]},
    "disabled_user": {"tenant_id": "canway", "roles": ["viewer"]},
    "no_tenant_user": {"tenant_id": "canway", "roles": ["viewer"]},
}

# 模拟登录页可选的已授权活跃身份。
MOCK_LOGIN_CHOICES = [
    "system_admin",
    "canway_alice",
    "canway_editor",
    "zhongjin_alice",
    "system-normal1",
    "canway-normal1",
    "zhongjin-normal1",
]

# 与真实 LAB_SCENARIOS 结构完全一致的场景配置。
MOCK_SCENARIOS: dict = {
    "space_id": MOCK_SPACE_ID,
    "scenarios": {
        "shared_view": {
            "label": "公共流程（只读）",
            "kind": "template_view",
            "resources": {"*": "901"},
            "allowed_tenants": ["system", "canway", "zhongjin"],
            "allowed_roles": ["viewer", "editor", "space_admin"],
            "sdk": True,
        },
        "shared_edit": {
            "label": "公共流程（编辑）",
            "kind": "template_edit",
            "resources": {"*": "901"},
            "allowed_tenants": ["system"],
            "allowed_roles": ["space_admin"],
            "sdk": False,
        },
        "draft_view": {
            "label": "仅草稿流程（管理员）",
            "kind": "template_view",
            "resources": {"*": "902"},
            "allowed_tenants": ["system"],
            "allowed_roles": ["space_admin"],
            "sdk": True,
        },
        "private_view": {
            "label": "本租户副本",
            "kind": "template_view",
            "resources": {"system": "931", "canway": "911", "zhongjin": "921"},
            "allowed_tenants": ["system", "canway", "zhongjin"],
            "allowed_roles": ["viewer", "editor", "space_admin"],
            "sdk": True,
        },
        "private_edit": {
            "label": "本租户副本（编辑）",
            "kind": "template_edit",
            "resources": {"system": "931", "canway": "911", "zhongjin": "921"},
            "allowed_tenants": ["system", "canway", "zhongjin"],
            "allowed_roles": ["editor", "space_admin"],
            "sdk": False,
        },
        "task_view": {
            "label": "本租户任务",
            "kind": "task_view",
            "resources": {"system": "953", "canway": "951", "zhongjin": "952"},
            "allowed_tenants": ["system", "canway", "zhongjin"],
            "allowed_roles": ["viewer", "editor", "space_admin"],
            "sdk": True,
        },
    },
}

# 模拟网关数据：仅包含脱敏展示所需的最小字段。
MOCK_TEMPLATES: dict[str, dict] = {
    "901": {"version": "1.0.2", "is_enabled": True},
    "902": {"version": "", "is_enabled": True},
    "911": {"version": "1.0.0", "is_enabled": True},
    "921": {"version": "1.0.0", "is_enabled": True},
    "931": {"version": "1.0.0", "is_enabled": True},
}

MOCK_TASKS: dict[str, dict] = {
    "951": {"state": "FINISHED", "template_id": "901", "template_version": "1.0.2"},
    "952": {"state": "CREATED", "template_id": "901", "template_version": "1.0.2"},
    "953": {"state": "FINISHED", "template_id": "901", "template_version": "1.0.2"},
}

# 模拟画布展示用节点名称。
MOCK_CANVAS_NODES = ("开始", "消息展示", "结束")
