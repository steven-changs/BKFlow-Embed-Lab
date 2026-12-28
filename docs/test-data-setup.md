# 测试数据准备说明

首版所有资源必须使用**独立授权的测试资源**，不复用历史空间 3 的模板/任务/绑定，不使用 `bk_sops` 凭证。

## 1. 独立空间 G

- 归属租户：`system`
- 模式：`global`
- 绑定应用：新 SaaS 实际应用 ID（`bkflow-embed-lab`）
- 名称建议：`BKFlow-画布验收-<批次号>`
- 记录实际空间 ID（正整数）→ 填入 SaaS 环境变量 `LAB_SPACE_ID`

优先由 BKFlow 管理员通过管理页面创建。仅当明确采用 API 建空间时，才申请 `create_space` 并由该应用以获准 system 用户在创建能力已启用时调用（先查重、超时后查状态、不能自动重试；不传 superusers、不代绑其他应用）：

```json
{
  "name": "BKFlow-画布验收-批次号",
  "platform_url": "https://<新应用实际测试地址及前缀>/",
  "app_code": "<新应用实际标识>",
  "tenant_mode": "global",
  "tenant_id": "system"
}
```

## 2. 专用模板与任务

| 别名 | 内容 | 用途 | 记录字段 |
| --- | --- | --- | --- |
| S | 公共模板：开始 → 消息展示 → 结束，使用模拟文本，无外部插件/通知/回调/定时触发；发布正式版本 | system 维护、canway/zhongjin 只读查看与 SDK 对照 | 模板 ID `S`、正式版本 `V`（如 `1.0.0`） |
| D | 仅草稿模板（不发布，无正式版本） | 验证普通用户不能读取共享草稿 | 模板 ID `D` |
| C | canway 私有副本（可基于 S 复制） | canway 本人查看/（获准时）编辑，zhongjin 不可见 | 模板 ID `C` |
| Z | zhongjin 私有副本 | zhongjin 本人查看/（获准时）编辑，canway 不可见 | 模板 ID `Z` |
| TC | canway 专用任务（由 S 或 C 创建，只读查看） | 任务画布与 SDK 详情对照 | 数字任务 ID `TC`、归属租户 `canway`、状态 |
| TZ | zhongjin 专用任务 | 同上 | 数字任务 ID `TZ`、归属租户 `zhongjin`、状态 |

可选操作对照（首版默认不开启，按需另行授权并设置 `LAB_ENABLE_EDIT=true` / `LAB_ENABLE_TASK=true`）：

- 为 S 保存未发布草稿标记（例如修改节点但不发布），用于验证只读用户看不到未发布内容；
- 为 C/Z 设置可编辑测试副本，仅授权编辑者角色。

## 3. 测试用户与角色（`LAB_USERS`）

为每个租户准备至少一名获准测试用户；真实用户名来自蓝鲸登录态（`request.user.username`），租户必须与登录态的 `tenant_id` 完全一致：

- `system`：管理员测试用户，角色建议 `space_admin`、`editor`、`viewer`（用于管理场景与仅草稿查看）；
- `canway`：普通只读用户 `viewer`（用于 I03/I05 等）；如需验证私有副本编辑，另配一名 `editor`；
- `zhongjin`：普通只读用户 `viewer`；如需验证编辑，另配 `editor`。

完整示例（`system_admin` / `canway_alice` / `canway_editor` / `zhongjin_alice` 为本地模拟与既有示例用户；如果平台已有其他真实用户名，请保留原条目后合并，不要整体覆盖环境变量）：

```json
{
  "system_admin": {"tenant_id": "system", "roles": ["space_admin", "editor", "viewer"]},
  "canway_alice": {"tenant_id": "canway", "roles": ["viewer"]},
  "canway_editor": {"tenant_id": "canway", "roles": ["editor", "viewer"]},
  "zhongjin_alice": {"tenant_id": "zhongjin", "roles": ["viewer"]},
  "system-normal1": {"tenant_id": "system", "roles": ["viewer"]},
  "canway-normal1": {"tenant_id": "canway", "roles": ["viewer"]},
  "zhongjin-normal1": {"tenant_id": "zhongjin", "roles": ["viewer"]}
}
```

说明：
- `roles` 是验收台默认角色，不是蓝鲸管理员角色：`viewer` 可登录、查看本租户可见流程并申请 VIEW 票据；`editor`/`space_admin` 在 `LAB_ENABLE_PROVISION=true` 且租户命中 `LAB_PROVISION_TENANTS` 时拥有创建/复制/编辑/重命名/删除/创建任务/同租户授权能力。
- **平台用户授权**：`system` 租户的 `space_admin`（例如 `system_admin`）在流程列表页使用“用户授权”入口，可给任意租户的普通用户授予 `edit`（编辑流程）或 `task`（任务操作，当前落实为创建任务）能力，授权记录保存在 `lab_usercapabilitygrant` 表。被授权用户无需改成 `editor` 角色，仍保持 `viewer` 即可在登录后使用对应能力；撤销后立即失效。
- 列表可见性按租户隔离：`system-normal1` 看到 system 自有流程；`canway-normal1` 看到 canway 自有流程 + system 共享的已发布流程；`zhongjin-normal1` 同理；互相看不到其他租户私有流程。
- 申请 Token 不要求管理员身份：任意已登录用户都可申请可见流程的 VIEW 票据；EDIT 票据/流程管理需要编辑权限（角色、同租户按流程授权或平台 `edit` 能力）；创建任务需要角色或平台 `task` 能力。
- `LAB_USERS` 只需要用户名、可信租户与验收台角色；用户姓名来自蓝鲸登录态的 `display_name`/`nickname`，邮箱不参与鉴权，无需写入环境变量。

规则：

- 用户名不在 `LAB_USERS` 中 → 拒绝（`user_not_allowed`）；
- 登录态租户与 `LAB_USERS` 中 `tenant_id` 不一致 → 拒绝（`tenant_mismatch`）；
- 角色仅接受 `viewer` / `editor` / `space_admin`；租户范围由场景配置的 `allowed_tenants` 限定；
- 用户禁用、租户缺失在进入名单校验前即被拒绝。

## 4. 场景配置（`LAB_SCENARIOS`）

场景键只能映射到固定 `kind`（决定资源类型、权限类型与固定路由模板），`resources` 按租户提供真实数字资源 ID。示例（`<...>` 全部替换为真实数字 ID；不需要的租户/场景可整条删除）：

```json
{
  "space_id": "<G>",
  "scenarios": {
    "shared_view": {
      "label": "公共流程（只读）",
      "kind": "template_view",
      "resources": {"*": "<S>"},
      "allowed_tenants": ["system", "canway", "zhongjin"],
      "allowed_roles": ["viewer", "editor", "space_admin"],
      "sdk": true
    },
    "draft_view": {
      "label": "仅草稿流程（管理员）",
      "kind": "template_view",
      "resources": {"*": "<D>"},
      "allowed_tenants": ["system"],
      "allowed_roles": ["space_admin"],
      "sdk": true
    },
    "shared_edit": {
      "label": "公共流程（编辑）",
      "kind": "template_edit",
      "resources": {"*": "<S>"},
      "allowed_tenants": ["system"],
      "allowed_roles": ["space_admin"],
      "sdk": false
    },
    "private_view": {
      "label": "本租户副本",
      "kind": "template_view",
      "resources": {"canway": "<C>", "zhongjin": "<Z>"},
      "allowed_tenants": ["canway", "zhongjin"],
      "allowed_roles": ["viewer", "editor", "space_admin"],
      "sdk": true
    },
    "private_edit": {
      "label": "本租户副本（编辑）",
      "kind": "template_edit",
      "resources": {"canway": "<C>", "zhongjin": "<Z>"},
      "allowed_tenants": ["canway", "zhongjin"],
      "allowed_roles": ["editor"],
      "sdk": false
    },
    "task_view": {
      "label": "本租户任务",
      "kind": "task_view",
      "resources": {"canway": "<TC>", "zhongjin": "<TZ>"},
      "allowed_tenants": ["canway", "zhongjin"],
      "allowed_roles": ["viewer", "editor", "space_admin"],
      "sdk": true
    }
  }
}
```

说明：

- `kind=template_view` → `TEMPLATE` + `VIEW`，路由 `template/view/{资源}/?space_id={G}&token={票据}`；
- `kind=template_edit` → `TEMPLATE` + `EDIT`，固定入口 `template/view/{资源}/?space_id={G}&token={票据}`，受 `LAB_ENABLE_EDIT` 开关控制（PMC 初始 `false`）。在开启版本管理的空间中，进入视图后点击页头“编辑”按钮才会初始化草稿并出现保存/发布按钮；直接打开 `template/edit` 且无草稿时 BKFlow 前端不会显示保存按钮；
- `kind=task_view` → `TASK` + `VIEW`，路由 `taskflow/execute/{G}/?instanceId={任务}/&token={票据}`，受 `LAB_ENABLE_TASK` 开关控制（PMC 初始 `false`）；
- `resources` 支持 `"*"`（全租户共用）或按租户映射；未配置对应租户时拒绝（`resource_not_configured`）；
- 需要展示、切换多个模板时，在 `scenarios` 中为每个模板增加独立场景键（如 `shared_view_2`），页面会自动在“选择流程”下拉框中列出；同一时刻只加载一个 iframe，切换时销毁旧画布再新建；
- 首版只支持以上三种 `kind`，不提供调试/执行/任意 URL 场景；在场景列表中未授权条目对当前身份隐藏，后端仍独立拒绝。

## 5. 验证数据是否生效

配置注入并重新加载应用后：

1. `GET /readyz` 返回 200 且 `mode=pmc`；
2. 各测试用户登录后 `GET /api/me/` 的租户与 `LAB_USERS` 一致、用户为脱敏显示；
3. `GET /api/scenarios/` 仅返回该身份获授权场景，且资源 ID 与实际空间资源一致；
4. 无权限入口（如 canway 用户请求 `shared_edit`/`draft_view`）返回 403，且网关无签发记录（可在脱敏验收记录中看到 `result=denied`、`entry=iframe`）。

## 6. 不使用的历史资源

以下历史测试资源仅作环境参照，不写入新应用配置、不修改绑定、不作为验收证据：

- 空间 3（归属 system，global，绑定 `bk_sops`）
- 模板 1（正式版 1.0.2）、模板 2（仅草稿）
- 任务 2（canway，已完成）、任务 3（zhongjin，未启动）
