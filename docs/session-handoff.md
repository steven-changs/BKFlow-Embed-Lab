# 会话交接文档（BKFlow 画布验收台）

- 更新时间：2026-12-28
- 用途：供下一个 AI/开发会话快速理解项目当前状态、约束与后续工作入口
- 仓库：`D:\program\project\BAK1\BKFlow-Embed-Lab`
- 远端：Gitee `git@gitee.com:chang-shijie/bkflow-embed-lab.git`、GitHub `git@github.com:steven-changs/BKFlow-Embed-Lab.git`，分支 `main`
- 最新提交：`6c9fd9e feat: system管理员可为普通用户授予编辑与任务能力`
- 工作区状态：仅有一个未跟踪的空文件 `测试部署的信息归纳.txt`，不要误提交
- BKFlow 主仓库：`D:\program\project\BAK1\BKFlow`（当前本地分支 `feature/tenant-space-rest`，本项目不修改其源码）

## 1. 项目目标与边界

本项目是独立蓝鲸 SaaS 应用 `bkflow-embed-lab`（BKFlow 画布验收台），用于 BKFlow **全租户空间改造**的联调、验收与演示：

- 通过真实蓝鲸登录识别当前用户、租户与验收台角色；
- 通过 iframe 加载固定 BKFlow 画布路由，并由服务端申请资源票据；
- 通过 BKFlow API 网关完成流程列表、创建、复制、编辑、重命名、删除、创建任务、SDK 只读对照；
- 提供同租户按流程授权与 platform（`system` 租户 `space_admin`）用户能力授权；
- 只读验证与脱敏记录，不保存/打印真实密钥、Cookie、票据。

明确限制：
- 不修改 BKFlow 仓库源码，不通过改库或关闭 BKFlow 安全策略绕过验收；
- 测试应用身份必须是 `bkflow-embed-lab`，禁止复用 `bk_sops` 或其他应用身份；
- `runtime.txt` 保持 `python-3.10.5`；`app_desc.yaml` 配额 `4C2G`；
- 真实平台环境变量由 PMC 控制台/流水线注入，不写死真实密钥到仓库。

## 2. 技术栈与部署

- Django 4.2.30、blueapps 4.16rc6、requests 2.33.0、whitenoise 6.8.2、gunicorn 23.0.0、PyMySQL 1.1.1
- `app_desc.yaml`：单 `web` 进程，`4C2G`，1 副本，端口 5000，MySQL 附加资源；`preRelease` 执行 `bash bin/pre_release.sh`
- `bin/pre_release.sh`：`manage.py check` → PMC 下 `migrate --noinput` → `createcachetable account_cache`（幂等跳过已存在）→ `collectstatic --noinput`
- `bin/start_web.sh`：gunicorn 绑定 `0.0.0.0:${PORT:-5000}`，workers=2/threads=4，访问日志不含查询串
- 本地运行：`python manage.py migrate` + `python manage.py runserver 127.0.0.1:8765 --noreload`；mock 登录页 `/mock/login/`
- 完整 CI：`bash scripts/ci_check.sh`；当前 **117 项测试全部通过**，敏感信息检查通过
- 单独检查：`python manage.py check`、`python manage.py test tests -v 1`、`python manage.py collectstatic --noinput`

## 3. 运行模式与安全隔离

| 模式 | 触发条件 | 身份来源 | 网关 |
| --- | --- | --- | --- |
| `mock` | 本地且无平台环境变量 | `MOCK_DIRECTORY` + `MOCK_ALLOWLIST` | `MockGateway`，不访问网络 |
| `pmc` | 平台存在 `BKPAAS_ENVIRONMENT`/`BKPAAS_APP_ID` 或显式 `LAB_MODE=pmc` | BlueApps `bk_token` 登录中间件 | `RealGateway` |

关键行为：
- `LAB_MOCK_ALLOWED = LAB_MODE == "mock" and not IN_PLATFORM`；平台环境声明 mock 时 `/readyz` 返回 503、mock 路由 404。
- `/healthz` 存活、`/readyz` 配置就绪（返回缺失原因分类）。
- PMC 下补齐了 BlueApps 设置：`account.User`、`TokenBackend`、`LoginRequiredMiddleware`、`BK_LOGIN_URL/BK_LOGIN_INNER_URL`、`BK_API_URL_TMPL`、`BK_COMPONENT_API_URL`、部署子路径、`STATIC_ROOT`、HTTPS CSRF 来源、`SECURE_PROXY_SSL_HEADER` 等。
- 安全响应头：
  - 非静态响应 `Cache-Control: no-store...`；
  - CSP 限制 `frame-src`/`form-action` 为自身与配置的 BKFlow 来源；
  - 表单页面（`/`、`/template-list/`、`/mock/login/`、`/mock/login/submit/`）`Referrer-Policy: same-origin`，其余 `no-referrer`；
  - 写接口全部 CSRF 校验；PMC 下 `CSRF_TRUSTED_ORIGINS` 自动包含平台根地址 http/https；
  - 日志不记录票据、请求头、响应体或查询串。
- 切换账号：PMC 会删除父域 `bk_token` Cookie 并跳转蓝鲸登录；mock 清理会话回模拟登录页。

## 4. 身份、租户、角色与授权模型

### 4.1 基础

- 身份来自服务端登录态，不接受前端传入 user/tenant/token/url。
- `LAB_USERS` JSON 结构：`{用户名: {"tenant_id": "...", "roles": [...]}}`。
- 角色仅接受 `viewer` / `editor` / `space_admin`：
  - `viewer`：可登录、查看本租户可见流程列表、申请 VIEW 票据查看画布；默认无流程管理/任务创建能力，但可被授权。
  - `editor` / `space_admin`：在 `LAB_ENABLE_PROVISION=true` 且租户命中 `LAB_PROVISION_TENANTS` 时，默认拥有流程管理（创建/复制/编辑/重命名/删除/创建任务/同租户授权）。
  - `system` 租户的 `space_admin` 作为平台管理员，可通过“用户授权”入口给任意租户用户授予 `edit`/`task` 能力（`_platform_admin_allowed`）。
- 姓名展示取 BlueApps 登录态 `display_name`/`nickname`，最后回退用户名；**邮箱不参与鉴权，不写入环境变量**。

### 4.2 旧场景机制（首页 iframe/SDK 对照仍保留）

- `LAB_SCENARIOS` 定义 `space_id` 与 `scenarios`；`kind` 仅支持 `template_view` / `template_edit` / `task_view`。
- 固定路径：
  - `template/view/{id}/?space_id={G}&token={token}`（查看与编辑均使用该视图入口；编辑携带 EDIT 票据，进入后点击“编辑”初始化草稿/发布按钮）
  - `taskflow/execute/{G}/?instanceId={taskId}&token={token}`
- `allowed_tenants` / `allowed_roles` 控制旧场景白名单。
- `LAB_ENABLE_EDIT` / `LAB_ENABLE_TASK` / `LAB_ENABLE_OPERATE` 为场景/操作开关，PMC 初始 false（mock 中 edit/task 默认 true）。
- 当前 `LAB_ENABLE_OPERATE` 仅为预留，真实任务操作接口未接入。

### 4.3 流程列表授权（当前重点）

- 列表数据来自 BKFlow `get_template_list`，按当前用户真实租户查询；列表项字段脱敏。
- `writable = 模板 tenant == 当前用户 tenant`；共享 system 模板对其他租户只读。
- 查看画布 VIEW 票据：任意可见且有权限登录的用户可申请。
- 流程管理（创建/复制/编辑/重命名/删除/同租户授权）：`editor`/`space_admin` 角色，或平台 `edit` 能力，或按流程授权 `edit`（编辑/重命名场景）。
- 创建任务：`editor`/`space_admin` 角色，或平台 `task` 能力；要求模板已发布（有 version）。
- 同租户按流程授权表 `lab_templategrant`：
  - `space_id + tenant_id + template_id + grantee_username` 唯一；
  - 权限 `view`/`edit`，`edit` 让普通用户可编辑/重命名该流程；
  - API：`users/grants/grant/revoke`。
- 平台用户能力授权表 `lab_usercapabilitygrant`：
  - `space_id + tenant_id + username + capability` 唯一；
  - 能力 `edit`（流程管理）/ `task`（创建任务等任务操作）；
  - API：`capabilities/capability/capability/revoke`；
  - 目标可为任意租户的名单有效用户，仅 `system` 租户 `space_admin` 操作；
  - 授权仍只在该用户自己的租户可见范围内生效，撤销立即失效。

### 4.4 当前完整 `LAB_USERS` 示例（新普通用户 + 既有示例用户）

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

注意：PMC 平台实际已有其他真实用户名时，必须保留原条目并合并，不能整体覆盖。三个 normal 用户保持 `viewer` 即可，由 `system` 管理员在流程列表页“用户授权”中授予 `edit`/`task`。

## 5. 已实现功能与接口

### 5.1 页面

- `/` 首页：身份/租户/角色/就绪状态、旧场景 iframe、SDK 对照、权限验证、验收记录、切换账号/退出。
- `/template-list/` 流程列表：
  - 列表字段（ID、名称、租户、版本、状态/授权标记、操作）；
  - 查看画布 / 编辑流程 / 重命名 / 复制流程 / 创建任务 / 删除流程 / 授权（同租户按流程）/ 创建流程；
  - 平台管理员额外显示“用户授权”按钮与平台能力面板；
  - 授权弹窗、重命名面板、操作结果面板、iframe 画布；
  - 创建/复制成功后自动刷新列表并申请 EDIT 票据进入编辑画布；
  - 前端处理能力字段：`can_manage`、`can_task`、`can_platform_authorize`、每行 `can_edit`/`can_delete`/`can_authorize`/`can_task`/`writable`/`grant_permission`/`grant_count`。

### 5.2 自建接口

页面/认证/场景：
- `GET /healthz`、`GET /readyz`
- `GET /`、`GET /template-list/`
- `GET /logout/`、`GET /switch-account/`
- PMC：`/account/`
- mock：`/mock/login/`、`/mock/login/submit/`、`/mock/logout/`、`/mock/template/view/<id>/`、`/mock/template/edit/<id>/`、`/mock/taskflow/execute/<space_id>/`
- `GET /api/me/`
- `GET /api/scenarios/`
- `POST /api/token/apply/`
- `POST /api/embed-launch/`
- `POST /api/embed-ticket/`
- `POST /api/sdk-check/`
- `GET/POST /api/report/`

流程列表：
- `GET /api/template-list/`
- `POST /api/template-list/open/`
- `POST /api/template-list/edit/`
- `POST /api/template-list/create/`
- `POST /api/template-list/copy/`
- `POST /api/template-list/task/`
- `POST /api/template-list/update/`
- `POST /api/template-list/delete/`
- `GET /api/template-list/users/`
- `GET /api/template-list/grants/`
- `POST /api/template-list/grant/`
- `POST /api/template-list/revoke/`
- `GET /api/template-list/capabilities/`
- `POST /api/template-list/capability/`
- `POST /api/template-list/capability/revoke/`

写接口只接受白名单字段（如 `template_id`、`name`、`username`、`permission`/`capabilities`），拒绝附加 tenant/url/template 树等；错误返回 `{ok:false,category,trace_id,message}`。

## 6. BKFlow 网关交互

- 站点地址 `BKFLOW_SITE_URL`，网关根地址 `BKFLOW_GATEWAY_BASE`；均要求 HTTPS 且无凭据/查询串/片段。
- 请求头：
  - `X-Bkapi-Authorization`：应用凭证 `BKPAAS_APP_ID/SECRET` + 当前用户 `bk_token`；
  - `X-Bk-Tenant-Id`：当前登录用户可信租户；
  - `BKFLOW-TOKEN`：仅 SDK 调用携带本次票据。
- `requests.Session` 禁用代理、禁止重定向、默认 10 秒超时；不记录请求头/响应体/原始异常。
- 已接入网关资源：
  - `apply_token`：`POST /space/{G}/apply_token/`
  - `sdk_fetch_template`：`GET /sdk/template/{id}/?space_id={G}`
  - `sdk_get_task_detail`：`GET /sdk/task/get_task_detail/{id}/?space_id={G}`
  - `get_template_list`：`GET /space/{G}/get_template_list/?offset=0&limit=200`
  - `create_template`：`POST /space/{G}/create_template/`
  - `update_template`：`POST /space/{G}/update_template/{T}/`（仅 `{"name": ...}`）
  - `delete_template`：`POST /space/{G}/delete_template/{T}/`（空对象；被引用时返回 409 `template_delete_referenced`）
  - `create_task`：`POST /space/{G}/create_task/`（不启动任务）
- 未使用/未申请：`operate_task`、`sdk_operate_task`、`sdk_operate_task_node`、`apply_token_by_app`、`create_space`、`revoke_token`、`release_template`、`debug` 等。
- 票据一律以当前登录用户本人身份申请；不做应用代申请；票据不返回前端正文、不进入日志或验收记录（303 Location 按 BKFlow 协议携带）。
- 响应解析严格校验业务包装（`result=true`、`code=0/"0"`）、用户/空间/资源/租户一致、token 长度/字符/过期时间等；失败分类脱敏返回。

## 7. 配置与本地数据

- 关键环境变量：`LAB_MODE`、`BKFLOW_SITE_URL`、`BKFLOW_GATEWAY_BASE`、`LAB_SPACE_ID`、`LAB_SCENARIOS`、`LAB_USERS`、`LAB_ENABLE_EDIT`、`LAB_ENABLE_TASK`、`LAB_ENABLE_OPERATE`、`LAB_ENABLE_TEMPLATE_LIST`、`LAB_ENABLE_PROVISION`、`LAB_PROVISION_TENANTS`、`LAB_PROVISION_ROLES`、`LAB_CSRF_TRUSTED_ORIGINS`、`LAB_FRAME_SRC_ORIGINS`、`DJANGO_ALLOWED_HOSTS`、`LAB_LOG_LEVEL`，以及平台注入的 `BKPAAS_*`/`BK_LOGIN_*`/`BK_COMPONENT_API_URL`/`BK_API_URL_TMPL`。
- 新增数据库表（Django 迁移 0001/0002）：
  - `lab_templategrant`：`TemplateGrant`
  - `lab_usercapabilitygrant`：`UserCapabilityGrant`
- 不保存票据、凭据、流程树；`account_cache` 供 BlueApps 缓存表使用。

## 8. 关键文件索引

- `config/default.py`：模式、BlueApps、数据库/缓存、路径前缀、安全与业务配置
- `urls.py`：全部路由
- `lab/identity.py`：身份解析、名单目录、凭证读取
- `lab/policy.py`：旧场景白名单与授权
- `lab/embed.py`：固定画布 URL 与来源校验
- `lab/gateway.py`：RealGateway/MockGateway、响应解析与脱敏
- `lab/grants.py`：同租户流程授权数据访问
- `lab/capabilities.py`：平台能力授权数据访问
- `lab/models.py`：`TemplateGrant`、`UserCapabilityGrant`
- `lab/views.py`：页面/API/权限/错误/日志
- `lab/middleware.py`：CSP/Referrer/no-store
- `lab/diagnostics.py`：脱敏与验收记录
- `lab/mock_data.py`：模拟用户/场景/模板/任务
- `lab/templates/lab/*.html`、`lab/static/lab/*.js|app.css`：前端页面
- `tests/test_lab.py`：117 项离线测试
- `docs/`：部署、权限申请、测试数据、验收与阻塞文档（部分早期文档已过时，以当前代码/实际 PMC 为准）

## 9. 最近完成记录（按提交）

- `6c9fd9e` 平台能力授权：`system` 空间管理员可给任意租户普通用户授予 `edit`/`task`；新增表/接口/前端“用户授权”面板与测试。
- `c010096` 增加 3 个普通测试用户（`system-normal1`/`canway-normal1`/`zhongjin-normal1`）到本地模拟目录、文档与测试。
- `2532897` 流程列表增删改查、创建/复制后进入编辑页、同租户用户授权、全表及前端完善。
- `af2837f` 资源准备功能并入流程列表页，移除旧资源准备页面/接口。
- 更早：流程列表页面与 VIEW 票据、编辑 EDIT 票据视图入口、切换账号、CSRF/静态资源/BlueApps 登录修复等。

## 10. 已知限制与后续可能方向

1. 真实任务操作未接入（`operate_task`/节点操作/任务生命周期）；当前平台 `task` 能力只覆盖创建任务。
2. 未使用 `apply_token_by_app`；如需系统管理员或应用代其他用户申请票据，需另行设计身份核验、票据交付与审计。
3. 未接入 `revoke_token`、`create_space`、`release_template`、`debug`、快照回滚等。
4. 仍须在 PMC 完成真实登录/网关权限/iframe 嵌入/日志脱敏/测试资源最终验收；mock 仅用于离线验证。
5. 旧文档 `docs/blockers.md` 等写于 2026-12-25，部分“未部署/未注册”条目已过时，后续以当前 PMC 实际状态为准。
6. 前端后续可扩展任务列表/任务操作页、授权审计展示、发布/版本入口等。
7. 工作区未跟踪文件 `测试部署的信息归纳.txt` 为空，不属于仓库内容。

## 11. 下一个会话建议先做什么

1. 先读本文件 + `config/default.py` + `urls.py` + `lab/views.py`（重点 `api_template_list*`）确认最新状态。
2. 明确下一个具体目标（例如真实验收、任务操作、代申请、发布/版本管理、授权审计）。
3. 任何改动前置约束：不改 BKFlow 源码、不绕过租户隔离、不打印/记录密钥和票据、保持 117+ 测试通过并运行 `bash scripts/ci_check.sh`。
4. 修改后提交并同时推送 Gitee/GitHub `main`，平台从 Gitee `main` 重新部署；PMC 环境变量变更后需重启/重载应用，新增迁移由 `pre_release` 自动执行。
