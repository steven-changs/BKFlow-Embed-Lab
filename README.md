# BKFlow 画布验收台（BKFlow Embed Lab）

面向 BKFlow 全租户空间改造的独立测试 SaaS。用户通过蓝鲸统一登录后，在同一界面完成：

- 查看可信登录态识别出的当前用户、真实租户与业务角色；
- 通过带 CSRF 的表单 POST 申请本人资源票据，并以 303 把固定 BKFlow 画布路由加载进 iframe；
- 后端独立调用 SDK 只读接口做数据对照；
- 导出仅含脱敏字段的验收记录，供人工核对与客户演示。

> 当前状态：**本地模拟模式已开发并通过离线测试与本地 HTTP 冒烟；尚未注册蓝鲸应用、未部署 PMC、未完成任何真实环境验收。** 真实环境结果与阻塞详见 `docs/test-report.md`、`docs/acceptance-fill-15.md`、`docs/blockers.md`。

## 1. 快速开始（本地模拟模式）

环境要求：Python 3.11+（本地验证使用 Python 3.12.10）、可安装依赖；首次需要联网安装 `requirements.txt`（若本机已具备同版本依赖可跳过）。

```bash
cd D:/program/project/BAK1/BKFlow-Embed-Lab
python -m pip install -r requirements.txt
python manage.py migrate
python manage.py runserver 127.0.0.1:8765
```

浏览器打开 `http://127.0.0.1:8765/mock/login/`，选择预置测试身份进入验收台。

常用本地检查：

```bash
python manage.py check
python manage.py test tests -v 1
python manage.py collectstatic --noinput
curl http://127.0.0.1:8765/healthz
curl http://127.0.0.1:8765/readyz
```

### 本地与 BKFlow 联调（iframe 嵌入验证）

BKFlow 本地开发默认端口：Interface `8000`、Engine `8001`、前端开发服务器 `9007`（HTTPS）。为避开冲突，验收台本地固定使用 `8765`：

| 服务 | 端口 | 访问地址 |
| --- | --- | --- |
| BKFlow Interface（含本地构建前端） | 8000 | http://localhost:8000/ |
| BKFlow Engine（如需启动） | 8001 | - |
| BKFlow 前端 dev server（可选，HTTPS） | 9007 | https://localhost:9007/ |
| BKFlow 画布验收台（本项目） | **8765** | http://127.0.0.1:8765/mock/login/ |

启动 BKFlow 本地 Interface（在 BKFlow 目录，使用其自身环境，不在本文档修改 BKFlow 代码）：

```bash
cd D:/program/project/BAK1/BKFlow
"D:/program/env/bkflow_env_py311/Scripts/python.exe" -c "from env_loader import load_service_env; load_service_env('interface'); import sys, runpy; sys.argv=['manage.py','runserver','0.0.0.0:8000','--noreload']; runpy.run_path('manage.py', run_name='__main__')"
```

启动验收台并指向本地 BKFlow（本地模拟身份使用 `system_admin`，本地 BKFlow 默认 FakeUser 为 system 管理员；仅用于验证 iframe 可嵌入与画布渲染，不替代 PMC 验收）：

```bash
cd D:/program/project/BAK1/BKFlow-Embed-Lab
python manage.py migrate
LAB_MODE=mock \
LAB_LOCAL_BKFLOW_URL=http://localhost:8000/ \
LAB_SCENARIOS='{"space_id":"14","scenarios":{"shared_view":{"label":"公共流程 S","kind":"template_view","resources":{"*":"13"},"allowed_tenants":["system"],"allowed_roles":["space_admin","editor","viewer"],"sdk":true},"shared_flow_12":{"label":"公共流程（系统公共流程）","kind":"template_view","resources":{"*":"12"},"allowed_tenants":["system"],"allowed_roles":["space_admin","editor","viewer"],"sdk":true},"copy_view":{"label":"公共流程 Copy S","kind":"template_view","resources":{"*":"15"},"allowed_tenants":["system"],"allowed_roles":["space_admin","editor","viewer"],"sdk":true},"draft_view":{"label":"仅草稿流程 D","kind":"template_view","resources":{"*":"14"},"allowed_tenants":["system"],"allowed_roles":["space_admin"],"sdk":true},"shared_edit":{"label":"公共流程 S（编辑）","kind":"template_edit","resources":{"*":"13"},"allowed_tenants":["system"],"allowed_roles":["space_admin"],"sdk":false}}}' \
python manage.py runserver 127.0.0.1:8765 --noreload
```

打开 `http://127.0.0.1:8765/mock/login/`，选择“系统管理员”，进入“iframe 画布”，依次操作：选择流程 → 点击“申请 Token”（页面只显示脱敏签发信息）→ 点击“加载画布”（复用已申请 Token 并以 303 加载 iframe）。本示例包含模板 12/13/14/15 共 5 个场景；切换流程、关闭画布或 Token 过期后需重新申请。同一时刻只保留一个 iframe，避免同一站点下 BKFlow 的资源票据 Cookie 互相覆盖。`LAB_LOCAL_BKFLOW_URL` 仅在 mock 模式生效，PMC 模式忽略；本地验证使用模拟票据，本地 BKFlow 页面因本地 FakeUser 管理员豁免票据而正常渲染，**不能作为 PMC 签发/授权验收依据**。

本地联调注意：

- 本地 BKFlow 的 `local_settings.py` 使用 FakeUser 管理员（system、superuser）并豁免登录，且模拟 Token 不会写入 BKFlow 数据库；因此本地即使选择 VIEW 场景，仍可能通过 BKFlow 页面进入编辑并保存。这是本地联调环境限制，不代表 PMC 真实权限行为；VIEW/EDIT 权限边界必须在 PMC 使用真实 Token 验证。
- BKFlow 编辑页会把打开标签页计数写入 `http://localhost:8000` 的 `localStorage.tplTabStorage`（按用户/空间/模板计数），父页面移除 iframe 时不一定触发其清理逻辑，因此重复加载编辑画布后保存时可能出现“当前流程模板在浏览器多个标签页打开”提示（仅提示，点确定可继续保存）。如需重置该计数，请在 BKFlow 站点来源下执行 `localStorage.removeItem('tplTabStorage')` 或清除该站点数据。验收台已禁用加载中的重复点击，并在切换/关闭时先导航到 `about:blank` 再移除 iframe。

最近一次本地验证结果（2026-12-25）：

- `python manage.py check`：`System check identified no issues (0 silenced).`
- `python manage.py test tests -v 1`：**Ran 71 tests ... OK**（全部离线，无真实平台访问）
- 本地 HTTP 冒烟：`/healthz` 200、`/readyz` 200（mode=mock）、模拟登录 302、首页 200、`/api/me/` 200（tenant=canway，脱敏用户）、`/api/scenarios/` 200、嵌入表单 POST 303 到 `/mock/template/view/901/?space_id=900&token=...`、模拟画布 200 且不回显票据、SDK 对照 200（901 / 1.0.2 / published=true）、未授权场景 403（`tenant_not_allowed`）、报告 3 条且无 32 位票据泄露。
- 本地无头浏览器端到端：15 项检查全部通过（登录跳转、概览、多流程下拉、选择后加载禁用、申请 Token 脱敏展示、加载画布导航、SDK 对照字段、权限验证页、验收记录三类事件、人工结论持久化、退出返回登录页）。

## 2. 运行模式与安全隔离

| 模式 | 触发条件 | 身份来源 | 网关 | 说明 |
| --- | --- | --- | --- | --- |
| `mock` | 本地未配置平台环境变量且 `LAB_MODE=mock`（默认） | 服务端会话中的预置模拟目录 | `MockGateway`（不访问网络） | 仅用于本地开发、演示与离线测试 |
| `pmc` | 平台环境（存在 `BKPAAS_ENVIRONMENT` 或 `BKPAAS_APP_ID`）默认 pmc，或显式 `LAB_MODE=pmc` | 蓝鲸统一登录（BlueApps `bk_token` 中间件） | 真实 BKFlow 网关 | 必须配置完整，否则 `/readyz` 返回 503 |

关键隔离规则（已实现并有测试覆盖）：

- 平台环境若声明 `LAB_MODE=mock`，`/readyz` 返回 503（`mock_mode_forbidden_in_platform`），模拟登录/模拟画布返回 404，拒绝一切签发。
- 前端不能提交 `tenant` / `user` / `resource_id` / `action` / `url` / `target`；请求体只允许 `scenario`，附加字段直接 400（`unexpected_parameter`）。
- 场景键只能映射到服务端配置的白名单模板与固定资源编号；目标页面只由 `kind` 枚举生成，禁止任意 URL 跳转。
- 身份、租户、角色全部由服务端会话/登录中间件与配置的测试名单决定；租户不匹配、禁用、租户缺失、名单外用户一律拒绝且签发调用次数为 0。
- 签发响应必须通过 HTTP 200、`result=true`、`code` 为 `0` 或 `"0"`、本人、空间、资源、非空票据、未过期等校验，任一失败不导航。
- 票据与凭据仅存在于服务端内存与必要的协议传递中：不进入响应正文（重定向 Location 按 BKFlow 现有协议携带票据）、不进入日志、不进入验收记录。
- 所有应用响应带 `Cache-Control: no-store`（静态资源除外）；登录页与主页（承载同源表单提交）使用 `Referrer-Policy: same-origin`（仍不向跨站泄露 Referer，且避免 Chrome 把表单 Origin 变成 `null` 触发 CSRF 拒绝），API、错误页与 303 跳转响应保持 `Referrer-Policy: no-referrer`；CSP `frame-src` / `form-action` 仅允许本应用与配置的 BKFlow 来源。
- 切换场景、重新申请、关闭画布时前端销毁旧 iframe 并创建新 iframe；每次请求后端都重新鉴权与签发。

## 3. 功能与接口

自建 SaaS 接口：

| 路径 | 方法 | 说明 |
| --- | --- | --- |
| `/healthz` | GET | 存活探针，不需要登录，不返回配置 |
| `/readyz` | GET | 配置就绪检查；缺失/非法/平台内 mock 均返回 503 与原因分类 |
| `/` | GET | 验收台主页面 |
| `/api/me/` | GET | 脱敏身份、可信租户、角色、功能开关、环境就绪状态 |
| `/api/scenarios/` | GET | 当前身份已授权的场景别名、资源与允许动作 |
| `/api/token/apply/` | POST | CSRF 保护；只接受 `scenario`；显式申请 Token，仅返回脱敏元数据（资源/权限/有效期/隐藏提示/追踪号），原始票据保存在服务端会话 |
| `/api/embed-launch/` | POST | CSRF 保护；使用已申请的 Token 返回 **303** 到固定 BKFlow 路由，不会自动重新申请；未申请/过期/身份或场景不匹配分别拒绝（`token_not_applied`/`token_expired`/`grant_invalid`） |
| `/api/embed-ticket/` | POST | 兼容入口：一次完成授权、申请并 303 跳转（本地脚本与回归测试使用） |
| `/template-list/` | GET | 流程列表页面：展示当前租户可见流程，支持创建流程、复制流程、创建任务（受 `LAB_ENABLE_PROVISION` 控制）与加载画布 |
| `/api/template-list/` | GET | 调用网关 `get_template_list` 返回当前租户可见流程与 `can_manage`、逐流程 `can_edit`/`can_delete`/`can_authorize`/`grant_permission` |
| `/api/template-list/open/` | POST | CSRF 保护；仅接受 `template_id`，申请 VIEW 票据并 303 加载固定画布 |
| `/api/template-list/edit/` | POST | CSRF 保护；仅接受 `template_id`，校验本租户可写与编辑权限后申请 EDIT 票据并 303 加载流程编辑画布 |
| `/api/template-list/create/` | POST | CSRF 保护；仅接受空对象 `{}`，创建本租户新流程，前端成功后自动进入编辑页 |
| `/api/template-list/copy/` | POST | CSRF 保护；仅接受 `template_id`，复制当前租户可见流程，前端成功后自动进入编辑页 |
| `/api/template-list/task/` | POST | CSRF 保护；仅接受 `template_id`，从当前租户可见且已发布流程创建任务（不启动） |
| `/api/template-list/update/` | POST | CSRF 保护；接受 `template_id` 与 `name`，重命名本租户可写流程 |
| `/api/template-list/delete/` | POST | CSRF 保护；仅接受 `template_id`，删除本租户可写流程并清理本地授权 |
| `/api/template-list/users/` | GET | 返回当前租户内可授权的其他有效用户（仅管理角色） |
| `/api/template-list/grants/` | GET | 查询指定流程的授权记录，参数仅 `template_id` |
| `/api/template-list/grant/` | POST | 为同租户其他用户授予流程 `view`/`edit` 权限 |
| `/api/template-list/revoke/` | POST | 解除同租户用户对流程的授权 |
| `/api/template-list/capabilities/` | GET | 平台管理员（system 租户 `space_admin`）查看所有租户用户与平台能力授权 |
| `/api/template-list/capability/` | POST | 平台管理员为任意租户用户设置 `edit`/`task` 能力 |
| `/api/template-list/capability/revoke/` | POST | 平台管理员撤销用户单项平台能力 |
| `/api/sdk-check/` | POST | CSRF 保护；只接受 `scenario`；独立签发并调用 SDK 只读接口，返回脱敏核对字段 |
| `/api/report/` | GET/POST | 导出当前会话脱敏记录 / 更新人工确认结论（`passed`/`failed`/`blocked`/`skipped`/`pending`） |
| `/logout/` | GET | 清理本应用会话（不回退、不删除 BKFlow Cookie） |
| `/mock/login/`、`/mock/...` | - | 仅 `LAB_MOCK_ALLOWED` 时注册路由 |

固定画布路由（拼接在 `BKFLOW_SITE_URL` 之后，保留部署前缀与结尾斜杠）：

```text
template/view/{模板ID}/?space_id={G}&token={资源票据}
template/view/{模板ID}/?space_id={G}&token={资源票据}（编辑场景携带 EDIT 票据，进入后点击“编辑”进入草稿态）
taskflow/execute/{G}/?instanceId={任务ID}&token={资源票据}
```

SDK 只读对照（由后端携带 `X-Bkapi-Authorization`（应用凭证 + 当前用户 `bk_token`）、`X-Bk-Tenant-Id` 与 `BKFLOW-TOKEN` 发起）：

```text
GET {BKFLOW_GATEWAY_BASE}sdk/template/{模板ID}/?space_id={G}
GET {BKFLOW_GATEWAY_BASE}sdk/task/get_task_detail/{任务ID}/?space_id={G}
```

SDK 对照只返回：是否成功、资源类型/编号、资源 ID 匹配、返回空间匹配、版本、正式/草稿标记、授权范围（响应 `auth` 存在时）、任务状态、所属模板 ID、资源归属租户（响应返回时）、请求租户（可信身份）、追踪号。不返回流程树、模板名称、用户目录、凭据或原始错误。

## 4. 配置项

真实环境变量由蓝鲸开发者中心 / 流水线托管注入，禁止写入代码或仓库。示例见 `.env.example`。

| 变量 | 说明 |
| --- | --- |
| `LAB_MODE` | `mock` / `pmc`。平台环境禁止 mock |
| `BKFLOW_SITE_URL` | BKFlow 页面根地址，含部署前缀和结尾斜杠，必须 HTTPS |
| `BKFLOW_GATEWAY_BASE` | BKFlow 网关根地址，含结尾斜杠，必须 HTTPS |
| `LAB_SPACE_ID` | 新应用独立 global 测试空间 ID（必填，禁用历史空间 3） |
| `LAB_SCENARIOS` | 场景白名单 JSON，见 `docs/test-data-setup.md` |
| `LAB_USERS` | 测试名单 JSON：真实用户名 → 可信租户与角色，见 `docs/test-data-setup.md` |
| `LAB_ENABLE_EDIT` / `LAB_ENABLE_TASK` / `LAB_ENABLE_OPERATE` | PMC 初始均为 `false`，按需逐批开放 |
| `LAB_ENABLE_TEMPLATE_LIST` | 流程列表页面开关，默认开启 |
| `LAB_ENABLE_PROVISION` | 流程列表操作开关（创建/复制流程、创建任务），默认关闭 |
| `LAB_PROVISION_TENANTS` / `LAB_PROVISION_ROLES` | 允许在流程列表执行操作的租户与验收台角色 |
| `LAB_FRAME_SRC_ORIGINS` | 额外允许的 frame 来源（逗号分隔，选填） |
| `LAB_CSRF_TRUSTED_ORIGINS` | 跨域访问时的受信来源（选填） |
| `LAB_GATEWAY_TIMEOUT` | 网关超时秒数，默认 10 |
| `LAB_REPORT_MAX_ITEMS` | 会话验收记录最大条数，默认 100 |
| `BKPAAS_APP_ID` / `BKPAAS_APP_SECRET` | 平台注入的新 SaaS 自己的应用身份；`BKPAAS_APP_SECRET` 仅服务端使用 |
| `BKPAAS_ENVIRONMENT` / `BKPAAS_SUB_PATH` / `BKPAAS_URL` | 平台注入；子路径同时作为 `FORCE_SCRIPT_NAME` 与静态资源前缀依据 |
| `BK_LOGIN_URL` / `BK_LOGIN_INNER_URL` | 蓝鲸统一登录地址（不带结尾斜杠；未提供时由 `BKPAAS_URL` 推导） |
| `LAB_ENABLE_MOCK` 等不存在 | 不提供放开平台 mock 的开关 |

## 5. 目录结构

```text
BKFlow-Embed-Lab/
  manage.py  settings.py  urls.py  wsgi.py
  config/                 # BlueApps 风格配置（default/dev/stag/prod）
  lab/
    identity.py           # 可信身份、租户、测试名单
    policy.py             # 场景白名单、角色/租户授权、固定路由定义
    gateway.py            # 真实网关客户端、响应解析校验、模拟网关
    embed.py              # 固定路由拼接与站点/来源校验
    diagnostics.py        # 脱敏与验收记录
    middleware.py         # CSP、no-store 等安全响应头
    mock_data.py          # 本地模拟目录/场景/数据
    views.py              # 页面与 API
    templates/lab/        # 页面模板
    static/lab/           # CSS / JS
  tests/test_lab.py       # L01–L07 离线自动化测试
  docs/                   # 部署、权限、测试数据、实测报告、回填表、阻塞
  app_desc.yaml           # 蓝鲸 PaaS 部署描述（1 个 web 模块）
  bin/start_web.sh        # gunicorn 启动（访问日志不含查询串）
  bin/pre_release.sh      # migrate/createcachetable/collectstatic
  requirements.txt        # 锁定本地验证版本
  .env.example
```

## 6. 部署与平台操作

Git 上传、流水线打包与部署流程分析见 `docs/ci-packaging.md`（含 Git 推送步骤、PaaS buildpack / CI 打包两种流程、流水线阶段与示例）。

步骤、平台待办与需要人工确认的操作见：

- `docs/deployment.md`：环境变量、构建流水线建议、启动/健康检查、回退恢复
- `docs/platform-manual-actions.md`：蓝鲸开发者中心、仓库、流水线、空间与测试资源、日志脱敏核查的逐项操作单
- `docs/api-gateway-permissions.md`：P0 网关接口申请清单与权限边界
- `docs/test-data-setup.md`：独立 global 空间、公共模板 S、草稿 D、私有副本 C/Z、任务 TC/TZ 与配置示例
- `docs/test-report.md`：已执行/未执行状态与证据
- `docs/acceptance-fill-15.md`：15 号验收回填表（真实结果与缺口）
- `docs/blockers.md`：问题与阻塞事项清单
- `docs/ci-packaging.md`：Git 仓库上传、流水线打包、部署与回退流程分析

## 7. 设计边界与已知限制

- 流程列表中的创建/复制、编辑画布、重命名、删除与同租户授权仅在 `LAB_ENABLE_PROVISION=true` 时开放，并受租户与角色白名单限制；同租户用户按流程授权记录保存在 `lab_templategrant` 表，`system` 租户 `space_admin` 授予任意租户用户的编辑/任务能力保存在 `lab_usercapabilitygrant` 表，均只按同租户有效用户生效；普通用户可保持 `viewer` 角色通过平台授权获得编辑/任务能力。
- 首版不使用 `launch_id` 一次性入口，不读取 iframe 内部状态、不依赖跨域 DOM 或 `postMessage`；iframe `load` 只标记“已导航，待人工核对”。
- 本地模拟画布仅用于离线页面/交互验证，**不能**作为 PMC 画布验收证据；真实验收必须连接 PMC 的真实 BKFlow 页面。
- 真实 PMC 的用户登录态复用依赖 BlueApps `bk_token` 中间件与 Cookie 中的 `bk_token`；平台是否以该方式注入用户凭据、以及 BKFlow 站点是否允许本 SaaS 来源嵌入，需在 PMC 实测中核实（见阻塞清单）。
- 会话记录保存在服务端会话中，默认随 `SESSION_COOKIE_AGE` 过期；流程授权记录保存在 `lab_templategrant` 表，仅含空间、租户、流程、目标用户名与权限，不保存票据或流程树。
- 生成的时间字段以 UTC 记录；页面展示按浏览器本地时间显示原始 ISO 字符串。
