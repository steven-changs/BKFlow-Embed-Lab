# 平台人工操作单（需有权限人员确认）

以下操作需要真实平台权限或人工审批，本地无法代为执行。请按顺序在对应平台完成并把脱敏结果填入 `docs/acceptance-fill-15.md`。

## A. 蓝鲸开发者中心（PMC）

1. 登录 PMC 蓝鲸开发者中心，确认当前账号具备“创建 SaaS 应用 / 管理应用 / 配置环境”权限。
2. 新建 SaaS 应用：
   - 应用 ID：`bkflow-embed-lab`（若被占用，使用平台分配的 ID，并同步修改 `app_desc.yaml` 的 `bkAppCode` 与 `config/__init__.py` 默认值）；
   - 应用名称：`BKFlow 画布验收台`；英文名：`BKFlow Embed Lab`；
   - 开发框架：Python / Django，基于平台当前可用的官方 Python SaaS 模板确认运行时与进程约定；
   - 确认并记录：**是否具备全租户应用资格**（应用归属租户 `system`、`tenant_mode=global`）。若不满足，需先由平台管理员完成资格审批，该项为后续所有签发的前置条件。
3. 记录应用的：App Code、测试环境域名、子路径前缀（`BKPAAS_SUB_PATH`）、模块名（默认应为 `default`）、测试环境访问地址（HTTPS）。
4. 确认应用模块：
   - Web 进程命令：`bash bin/start_web.sh`；
   - 预发布钩子：`bash bin/pre_release.sh`；
   - 端口 5000；
   - 附加资源：MySQL（如平台模板要求）；
   - 环境变量按 `docs/deployment.md` 填写（密钥由平台托管，禁止截图/复制明文）。
5. 配置蓝鲸统一登录：确认应用已启用平台统一登录（BlueApps `bk_token` 方式），核对登录回调域名与子路径；确认登录后应用能读取平台注入的登录态（用户 Cookie `bk_token`、用户信息中的 `tenant_id`）。
6. 如需从蓝鲸工作台嵌入 SaaS 页面，确认工作台来源与 SaaS 页面的嵌入策略（本应用不设置 `X-Frame-Options`、不设置 `frame-ancestors`，默认允许被工作台嵌入；如平台模板或网关覆盖了该配置需记录实际值）。

## B. 独立代码仓库

由有权限人员创建**独立私有仓库**（不要在 BKFlow 仓库中创建分支或推送源码）：

```bash
cd D:/program/project/BAK1/BKFlow-Embed-Lab
git remote add origin <独立私有仓库地址>
git push -u origin main
```

- 仓库归属与命名按用户组织授权确定；推送前确认 `.gitignore` 已排除 `db.sqlite3`、`staticfiles/`、`.env` 与真实配置。
- 如无推送权限，保持本地工作区交付，由用户在可写环境推送。

## C. 构建流水线与部署

1. 在流水线中关联独立仓库的 `main`（或测试分支）与 PMC 测试环境模块 `default`。
2. 构建阶段运行 `docs/deployment.md` 第 3 节的检查与测试命令；测试失败禁止发布。
3. 配置测试环境变量（托管凭据），禁用自动推广到其他环境。
4. 触发一次构建并部署；记录提交号、构建号、部署版本、回退可用版本。
5. 部署后先以未完成配置的空状态版本验证可登录与 `/healthz`；再按 `docs/test-data-setup.md` 填入 `LAB_SPACE_ID`、`LAB_SCENARIOS`、`LAB_USERS` 并重新加载，确认 `/readyz` 返回 200 且 `mode=pmc`。

## D. BKFlow 网关权限（网关 bkflow-eng-svc / stage prod，gateway id 25）

在新应用身份下申请以下网关资源授权（详细见 `docs/api-gateway-permissions.md`）：

| 优先级 | 资源 operationId | 路径 | 用途 |
| --- | --- | --- | --- |
| P0 | `apply_token` | `POST /space/{space_id}/apply_token/` | 本人申请固定资源票据 |
| P0 | `sdk_fetch_template` | `GET /sdk/template/{template_id}/` | 模板 SDK 只读对照 |
| P0 | `sdk_get_task_detail` | `GET /sdk/task/get_task_detail/{task_id}/` | 任务 SDK 只读对照 |

同时核实：

- 应用为全租户应用且已在目标空间绑定（`tenant_mode=global`、应用 ID 为新 SaaS 实际 ID）；
- 以上资源网关认证要求：应用认证 + 用户认证（`userVerifiedRequired=true`）；
- 暂不申请：`operate_task`、`sdk_operate_task`、`apply_token_by_app`、`create_space`、`revoke_token`（如测试生命周期需要撤销票据再单独申请并记录）。

## E. 独立 BKFlow 测试空间与测试数据

由 BKFlow 管理员按 `docs/test-data-setup.md` 准备：

1. 新建 global 测试空间 G（归属 `system`、绑定新 SaaS 应用 `bkflow-embed-lab`），记录真实空间 ID；
2. 在 G 中创建公共模板 S（开始 → 消息展示 → 结束），发布正式版本 V；保留一个未发布草稿标记；创建仅草稿模板 D；
3. 为 canway、zhongjin 各准备：私有副本 C/Z、专用任务 TC/TZ（只读查看用）；
4. 记录各资源真实数字 ID，填入 SaaS 的 `LAB_SCENARIOS` 与 `LAB_SPACE_ID`；
5. 提供 system、canway、zhongjin 各至少一名获准测试用户的真实用户名（含普通业务用户；管理员账号单独记录），填入 `LAB_USERS`；
6. 不修改历史空间 3 的绑定、不使用 `bk_sops` 密钥、不操作历史任务 2/3。

## F. 日志与脱敏核查（运维/网关负责人）

1. 网关访问日志：确认不记录 `X-Bkapi-Authorization` 请求头与 `BKFLOW-TOKEN` 请求头、不记录响应体；
2. 反向代理/接入层访问日志：确认不记录含 `token=` 的查询串（SaaS 跳转后的 iframe 请求落在 BKFlow 站点，其访问日志由 BKFlow 侧负责核对）；
3. SaaS 访问日志：`bin/start_web.sh` 已使用不含查询串的 gunicorn 日志格式，`lab` 日志只输出场景、租户、追踪号；
4. 监控/APM/错误上报：确认不采集请求头、Cookie、查询串与响应体；
5. 浏览器与演示截图：只截已审核画布区域，遮挡地址栏、身份、调试器与票据。

## G. 部署后冒烟与验收

按顺序执行并回填 `docs/acceptance-fill-15.md`：

1. `/healthz`、`/readyz`；
2. system / canway / zhongjin 分别顶层登录 SaaS 核对身份与租户（I01）；
3. 无票据探测固定 BKFlow 入口，分别直接顶层与经工作台祖先链，记录加载/登录跳转/被拦来源（I02）；
4. canway / zhongjin 分别查看 S（I03、I04）；
5. 两租户各做一次 SDK 对照（I05）；
6. 业务用户尝试共享编辑、调试、仅草稿入口（I06，应由 SaaS 业务策略拒绝且不签发）；
7. 切换资源、关闭、重开、刷新、退出再登录（I07）；
8. 隔离会话无票/过期/重签（I08）；
9. 两租户私有副本与对方别名对照（I09）；
10. 获准编辑者编辑自有副本（I10，首版 `LAB_ENABLE_EDIT=false` 时跳过或单独开启）；
11. 任务画布与 SDK 详情及对方拒绝（I11，首版 `LAB_ENABLE_TASK=false` 时按开关决定）；
12. 流水线复部署、健康检查、故障提示、脱敏导出与回退演练（I12）。

所有真实结果只记录脱敏信息，禁止粘贴票据、登录材料、带参数的完整 URL 或原始响应。
