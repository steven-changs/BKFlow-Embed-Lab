# 测试与验收报告（本地模拟阶段）

报告日期：2026-12-25  
范围：独立项目 `D:\program\project\BAK1\BKFlow-Embed-Lab`，仅本地模拟模式，不含任何真实平台或 BKFlow 调用。

## 1. 状态总览

| 状态 | 项目 |
| --- | --- |
| 已开发 | 完整独立 Django + BlueApps 兼容 SaaS 源码、页面、模拟登录、模拟网关、部署文件与文档 |
| 本地模拟通过 | 71 项离线自动化测试全部通过；本地 HTTP 冒烟流程通过；本地无头浏览器端到端 15 项检查全部通过 |
| 已部署 | **否**（未注册蓝鲸应用、未推送独立仓库、未配置流水线、未部署 PMC） |
| PMC 实测通过 | **0 项**（所有 I01–I12 均未执行） |
| 权限或环境阻塞 | 应用注册/全租户资格、独立仓库与流水线、网关 P0 权限、独立空间与测试资源、日志脱敏核查 |
| 验收失败 | 无（尚未进入真实环境验收） |

> 禁止将本地模拟结果、设计预期或代码审查结论标记为真实环境通过；下表严格区分。

## 2. 已执行命令与结果

| 命令 | 结果 |
| --- | --- |
| `python manage.py check` | `System check identified no issues (0 silenced).` |
| `python manage.py test tests -v 1` | `Ran 71 tests ... OK` · `OK` |
| `python manage.py migrate --noinput` | 本地 SQLite 应用 sessions 迁移成功 |
| `python manage.py collectstatic --noinput` | `2 static files copied` |
| PMC 配置解析自检（dummy env，无真实请求） | `System check identified no issues`，中间件/登录跳转可加载；`/healthz` 200、`/readyz` 200（mock 配置）、未登录 `/` 302 到平台登录页 |
| 本地 HTTP 冒烟（`runserver 127.0.0.1:8765` + requests 会话） | 见下表 |

本地 HTTP 冒烟逐项观察（全部使用模拟目录与模拟网关）：

| 步骤 | 观察结果 |
| --- | --- |
| `GET /healthz` | 200 `{"status": "ok"}` |
| `GET /readyz` | 200 `{"status": "ready", "mode": "mock"}` |
| `GET /mock/login/` | 200，设置 CSRF Cookie |
| 提交 `canway_alice` 模拟登录 | 302 到 `/` |
| `GET /` | 200，含应用标题、CSP 含 `frame-src`、`Cache-Control: no-store...` |
| `GET /api/me/` | 200，租户 `canway`，脱敏用户 `张***` / `cw***`，角色 `viewer` |
| `GET /api/scenarios/` | 200，返回 `shared_view`、`private_view`、`task_view`（未包含管理场景） |
| `POST /api/embed-ticket/`（form + CSRF） | 303 到 `http://127.0.0.1:8765/mock/template/view/901/?space_id=900&token=...`；`Cache-Control` 含 `no-store` |
| `GET` 重定向后的模拟画布 | 200，显示“本地模拟画布（非真实 BKFlow）”，页面正文不回显票据 |
| `POST /api/sdk-check/` | 200，资源 901、版本 1.0.2、`published_marker=true` |
| `POST /api/embed-ticket/`（`shared_edit`，canway 普通用户） | 403 `tenant_not_allowed`，未签发 |
| `GET /api/report/` | 3 条记录（iframe ok / sdk ok / iframe denied），无 32 位票据泄露 |

## 3. 离线自动化覆盖（L01–L07）

测试文件：`tests/test_lab.py`（71 个测试方法，Django `TestCase`，不访问网络）。

| 编号 | 场景 | 状态 | 主要测试/证据 |
| --- | --- | --- | --- |
| L01 | 未登录、租户缺失、用户禁用、测试名单外、CSRF 缺失 | **本地模拟通过** | `L01AuthAndCsrfTests`（7 项）：未登录 401、缺失租户/禁用/名单外拒绝、缺 CSRF 403、正确 CSRF 流程 303；所有拒绝路径模拟网关调用次数为 0 |
| L02 | 附加 tenant/user/resource_id/action/URL、未知场景、错租户别名 | **本地模拟通过** | `L02UntrustedInputTests`（6 项）：附加字段返回 400 `unexpected_parameter`；未知/含路径场景键 400；错租户场景 403；资源按租户解析（canway→911、zhongjin→921）且不调用网关 |
| L03 | 两租户正常请求，同显示名不同稳定身份 | **本地模拟通过** | `L03TenantIsolationTests`（4 项）：canway/zhongjin 同名用户显示名相同、脱敏稳定标识不同；出站请求租户/用户一致；票据不同；场景目录隐藏未授权项 |
| L04 | result=false、字符串数字码、空票、过期、错用户/空间/资源、异常返回、超时 | **本地模拟通过** | `L04GatewayResponseTests`（9 项）：`parse_apply_response` 覆盖 `code="0"` 成功、业务失败、空/无效票据、过期、身份/空间/资源不匹配、结构异常；视图层故障注入不跳转、无票据/原始错误、超时映射 504 |
| L05 | 含路径前缀站点、尾斜杠、特殊字符、任务数字 ID | **本地模拟通过** | `L05RoutingTests`（4 项）：`https://apps.../bkflow-eng-svc/` 前缀保留、无双斜杠；task 路由 `taskflow/execute/900/?instanceId=901&token=...`；非法站点/网关地址与非法票据拒绝 |
| L06 | 表单提交、关闭重开、快速切换、重新登录、无权限、平台禁用模拟 | **本地模拟通过** | `L06EmbedAndSessionTests`（8 项）：模拟登录/首页、303+no-store+no-referrer、重复与切换均重新签发、登出重登切换租户与票据、无权限 403 不签发、模拟画布不含票据、平台环境下 `/mock/login/` 404 且 `/readyz` 503 |
| L07 | 注入标记进入异常消息、响应、报表、日志 | **本地模拟通过** | `L07RedactionTests`（8 项）：`redact_text` 清洗票据/凭据键值/查询参数；导出记录仅含白名单字段；日志不含票据与凭据；注入详情被脱敏；错误页无内部细节；PMC 缺配置 `/readyz` 503 原因分类；SDK 脱敏仅返回白名单字段 |
| 附加 | SDK 对照与验收记录接口 | **本地模拟通过** | `SdkCheckAndReportApiTests`（7 项）：模板/任务 SDK 对照成功、未开放 SDK 场景拒绝、SDK 故障脱敏、人工结论白名单更新、同名不同稳定模拟身份 |

说明：以上结果仅证明本地模拟模式下业务策略、固定路由、响应校验、脱敏、CSRF 与页面接口符合设计；**不证明**真实蓝鲸登录、真实网关权限、真实 BKFlow 画布嵌入或真实多租户数据隔离已通过。

## 4. PMC 实测（I01–I12）

全部 **未执行**，原因见 `docs/blockers.md`。逐项状态与缺口见 `docs/acceptance-fill-15.md`。

## 5. 尚未验证/待真实环境核实的事项

1. PMC 新应用注册、全租户应用资格（`tenant_mode=global`、应用归属 `system`）与测试环境模块部署；
2. 蓝鲸统一登录在实测版本的中间件行为（`bk_token` Cookie、用户 `tenant_id`、不同租户同名用户区分、登录跳转）；
3. 新 SaaS 应用自身网关授权（`apply_token`、`sdk_fetch_template`、`sdk_get_task_detail`）与独立 global 空间绑定；
4. 真实签发票据格式/时间字段/错误码与本地解析规则的兼容性（尤其 403 资源拒绝时的 HTTP/业务码形态）；
5. BKFlow 画布页面对本 SaaS 来源的嵌入策略（`frame-ancestors` / CSP / X-Frame-Options / 登录跳转 / 站点 Cookie）；
6. 真实 SDK 响应字段（版本、草稿/正式标记、`auth`、空间字段）与脱敏提取逻辑的对应关系；
7. 网关、代理、SaaS 访问日志与监控的脱敏实际配置；
8. 退出登录、切换用户/租户、旧票据与旧 Cookie 残留、过期续签等真实浏览器行为（特别是 BKFlow 站点 `bkflow-token` Cookie 缓存旧票据的影响）。

## 6. 本地 iframe 嵌入联调（非 PMC 验收）

- 日期：2026-12-25；环境：本机 Windows；BKFlow 本地 Interface（含本地构建前端）端口 `8000`；验收台端口 `8765`（避开 BKFlow `8000`/`8001`/`9007`）。
- BKFlow 本地数据：space `14`（global/system），模板 S=`13`（名称 S），模板 D=`14`；本地登录默认 FakeUser `admin`（system 管理员）。
- 验收台配置：`LAB_MODE=mock`、`LAB_LOCAL_BKFLOW_URL=http://localhost:8000/`、`LAB_SCENARIOS` 指向 space 14 / 模板 13、14；模拟身份 `system_admin`。
- 验证结果：
  - `GET /readyz` 200（mock）；
  - 点击“公共流程（只读）”后，验收台返回 303 跳转 `http://localhost:8000/template/view/13/?space_id=14&token=<模拟票据>`；
  - 响应 CSP 已放行 `frame-src 'self' http://localhost:8000`、`form-action 'self' http://localhost:8000`；
  - BKFlow 页面响应无 `X-Frame-Options`、无 `CSP frame-ancestors` 阻断；
  - 无头 Chrome 实际加载：iframe 内成功渲染 BKFlow 画布页面（模板 S，开始 → 简单测试节点 → 结束），网络请求 `GET http://localhost:8000/template/view/13/` 返回 200，验收台脱敏记录为 `iframe / shared_view / ok`；
  - 截图临时文件：`C:/Users/12202/AppData/Local/Temp/bkflow-embed-lab-local-iframe.png`（仅本地验证，不含真实凭据）；
  - 多流程切换：画布页提供“选择流程”下拉框，本地示例配置 5 个场景（模板 12/13/14/15）；切换到模板 12 后 iframe 渲染“全租户空间-system公共流程”画布（开始 → 消息展示 → 结束），脱敏记录为 `iframe / shared_flow_12 / ok`；
  - 两步 Token 流程：浏览器实测“选择流程 → 申请 Token → 加载画布”：选择后加载画布按钮禁用；申请后仅显示脱敏签发信息（资源 13、VIEW、有效期、票据内容已隐藏 32 位、追踪号），页面无 32 位票据泄露；加载后 iframe 渲染模板 S 画布，脱敏记录依次为 `token / shared_view / ok` 与 `iframe / shared_view / ok`。
- 边界说明：本地 BKFlow 因 `local_settings.py` 启用 FakeUser 管理员且豁免登录，模板接口在无真实 BKFlow Token 记录时也可读取；因此本联调**只证明 iframe 跨端口嵌入与画布渲染可行**，不证明 PMC 真实用户态票据签发、权限隔离或资源可见性通过。
- 本地权限与多标签页提示：本地 BKFlow 使用 FakeUser 管理员（system、superuser）且豁免登录，模拟 Token 不在 BKFlow 数据库中，因此 VIEW 场景仍可能进入编辑并保存（仅本地环境限制，不代表 PMC 权限行为）；BKFlow 编辑页会把打开计数写入 `localhost:8000` 的 `localStorage.tplTabStorage`，父页面移除 iframe 时不一定触发其清理逻辑，重复加载编辑画布后保存可能出现多标签页提示（仅提示，点确定可继续）。验收台已增加加载中禁用重复点击、切换/关闭时先跳转 `about:blank` 再移除 iframe；如需重置计数可在 BKFlow 来源执行 `localStorage.removeItem('tplTabStorage')`。
- 新增自动化覆盖：`LocalBkflowOverrideTests` 2 项（本地 BKFlow 地址拼接与 CSP 放行、非法本地地址导致就绪失败）、`ReferrerPolicyAndCsrfOriginTests` 3 项（表单页面 same-origin、API/跳转 no-referrer、同源 Origin 通过 CSRF）、`TokenApplyAndLaunchTests` 7 项（脱敏签发元数据且不回显原始票据、未申请拒绝、复用已申请 Token 不重复签发、过期/身份或场景不匹配拒绝、网关故障不重试签发）；测试总数更新为 63 项，全部通过。
- 后续本地补充（2026-12-25）：新增 `RealGatewayAdapterTests`（4 项，真实网关适配层请求头/路径/超时/重定向/异常映射与脱敏单测）与 `AdditionalLocalBoundaryTests`（5 项，Token 申请失败不留授权并记录、授权后策略收紧重新校验、重新登录清理旧 Token、篡改授权拒绝、加载接口拒绝附加字段）；修复 Django 对 5xx 响应不保存会话导致失败事件不落盘的问题；模拟登录切换用户时清理旧 Token。测试总数更新为 **71 项，全部通过**。
- 修复记录：初版对登录页/主页也返回 `Referrer-Policy: no-referrer`，Chrome 提交表单时发送 `Origin: null` 被 Django CSRF 来源校验拒绝（`Origin checking failed - null`）。已将承载表单的页面改为 `Referrer-Policy: same-origin`，API/跳转/错误页仍为 `no-referrer`；真实浏览器行为（不篡改 Origin）复验登录与 iframe 画布渲染通过。

## 7. 本地可完成部分完成情况

本次已将不依赖 PMC 的本地工作自动补齐并实测：

- 自动化测试 71 项全部通过（新增真实网关适配层单测、授权后策略变化、重新登录清理、篡改授权、失败事件持久化等边界）；
- 本地无头浏览器端到端 15 项检查全部通过：未登录跳转、模拟登录、概览卡片、多流程下拉、选择后加载禁用、申请 Token 后仅显示脱敏信息且无 32 位票据、加载画布导航到本地 BKFlow、SDK 对照脱敏结果、权限验证页 5 个场景、验收记录包含 token/iframe/sdk 三类事件且无票据泄露、人工结论持久化、退出返回登录页；
- 本地自检：`python manage.py check` 无问题、`collectstatic` 成功、`/healthz` 200、`/readyz` 200；
- 失败路径：Token 申请/加载失败事件在 5xx 响应下也会保存到会话脱敏记录（已修复 Django 5xx 不保存会话的问题）。

仍必须依赖 PMC 才能完成的部分不变：真实蓝鲸登录与多租户身份、新应用全租户资格与网关 P0 授权、独立 global 空间与测试资源、真实 VIEW/EDIT 与跨租户隔离、PMC 域名嵌入策略与日志脱敏核查、I01–I12 回填与客户演示。

## 8. 本地复现方式

```bash
cd D:/program/project/BAK1/BKFlow-Embed-Lab
python manage.py check
python manage.py test tests -v 1
python manage.py runserver 127.0.0.1:8765
# 浏览器打开 http://127.0.0.1:8765/mock/login/
```
