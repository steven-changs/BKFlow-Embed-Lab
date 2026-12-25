# 测试与验收报告（本地模拟阶段）

报告日期：2026-12-25  
范围：独立项目 `D:\program\project\BAK1\BKFlow-Embed-Lab`，仅本地模拟模式，不含任何真实平台或 BKFlow 调用。

## 1. 状态总览

| 状态 | 项目 |
| --- | --- |
| 已开发 | 完整独立 Django + BlueApps 兼容 SaaS 源码、页面、模拟登录、模拟网关、部署文件与文档 |
| 本地模拟通过 | 51 项离线自动化测试全部通过；本地 HTTP 冒烟流程通过 |
| 已部署 | **否**（未注册蓝鲸应用、未推送独立仓库、未配置流水线、未部署 PMC） |
| PMC 实测通过 | **0 项**（所有 I01–I12 均未执行） |
| 权限或环境阻塞 | 应用注册/全租户资格、独立仓库与流水线、网关 P0 权限、独立空间与测试资源、日志脱敏核查 |
| 验收失败 | 无（尚未进入真实环境验收） |

> 禁止将本地模拟结果、设计预期或代码审查结论标记为真实环境通过；下表严格区分。

## 2. 已执行命令与结果

| 命令 | 结果 |
| --- | --- |
| `python manage.py check` | `System check identified no issues (0 silenced).` |
| `python manage.py test tests -v 1` | `Ran 51 tests in 0.176s` · `OK` |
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

测试文件：`tests/test_lab.py`（51 个测试方法，Django `TestCase`，不访问网络）。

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

## 6. 本地复现方式

```bash
cd D:/program/project/BAK1/BKFlow-Embed-Lab
python manage.py check
python manage.py test tests -v 1
python manage.py runserver 127.0.0.1:8000
# 浏览器打开 http://127.0.0.1:8000/mock/login/
```
