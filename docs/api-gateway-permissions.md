# API 网关权限申请清单

- 网关：`bkflow-eng-svc`（历史核对 gateway id 25）
- 环境阶段：`prod`（历史核对 stage_id 27）
- 调用应用：新 SaaS 应用 `bkflow-embed-lab`（禁止复用 `bk_sops` 或其他应用身份）
- 网关根地址：由平台配置 `BKFLOW_GATEWAY_BASE` 提供，历史测试值为 `https://bkapi.bk-pmc.bktencent.com/api/bkflow-eng-svc/prod/`，部署前再次核对

## 1. 首版申请（P0）

| 资源 operationId | 方法与路径（相对网关根） | 网关认证要求 | 用途 | 验收证据 |
| --- | --- | --- | --- | --- |
| `apply_token` | `POST /space/{space_id}/apply_token/` | 应用认证 + 用户认证 + 资源权限 | 以当前登录用户本人身份申请固定资源单项票据 | canway/zhongjin 本人申请共享模板 VIEW 成功；业务策略拒绝时不产生申请 |
| `sdk_fetch_template` | `GET /sdk/template/{template_id}/?space_id={G}` | 应用认证 + 用户认证 + 资源权限；需 `BKFLOW-TOKEN` | 模板 SDK 只读对照 | 返回模板 ID、版本、正式标记等脱敏字段 |
| `sdk_get_task_detail` | `GET /sdk/task/get_task_detail/{task_id}/?space_id={G}` | 应用认证 + 用户认证 + 资源权限；需 `BKFLOW-TOKEN` | 任务 SDK 只读对照 | 返回任务 ID、状态、模板版本、归属匹配等脱敏字段 |

申请时必须同时核实：

1. 新应用具备全租户应用身份（应用归属 `system`、`tenant_mode=global`），且已绑定目标 global 测试空间 G；
2. 应用已获得上述网关资源的调用授权（允许授权生效到测试环境）；
3. 用户态调用使用当前已认证用户，不改成应用态代申请（`apply_token_by_app` 首版不申请）；
4. 网关/接入日志不记录 `X-Bkapi-Authorization`、`bk_token`、`BKFLOW-TOKEN` 请求头，不记录含 `token=` 的查询串。

## 1.1 流程列表操作（可选，仅 `LAB_ENABLE_PROVISION=true` 时）

“流程列表”页面默认通过 `get_template_list` 展示当前租户可见流程；开启 `LAB_ENABLE_PROVISION=true` 后，仅 `LAB_PROVISION_TENANTS`（默认 canway、zhongjin）中的 `editor`/`space_admin` 可在列表页创建流程、复制流程与创建任务：

| 资源 operationId | 方法与路径（相对网关根） | 用途 |
| --- | --- | --- |
| `create_template` | `POST /space/{space_id}/create_template/` | 创建本租户新流程（无 `source_template_id`），或复制列表页所选流程（带 `source_template_id` + `auto_release=true`） |
| `create_task` | `POST /space/{space_id}/create_task/` | 从列表页所选且已发布流程创建本租户任务，不启动任务 |
| `get_template_list` | `GET /space/{space_id}/get_template_list/` | 流程列表页按当前登录租户查询可见流程，并用于复制/建任务前的目标可见性校验；行内按需申请 VIEW 票据加载固定画布 |

约束：

- 创建接口不接受前端附加字段（仅空对象 `{}`）；复制与创建任务只接受 `template_id`，后端先调用 `get_template_list` 确认目标在当前租户可见范围内，未发布流程拒绝创建任务；不接受流程树、任务名、租户或 URL；
- 必须使用当前登录用户凭据与真实租户，禁止用 system 管理员冒充 canway/zhongjin；
- 目标空间必须绑定新应用 `bkflow-embed-lab`（新建 global 空间 G），否则 BKFlow 应用校验会拒绝；
- 创建结果只返回资源类型/编号、空间 ID、名称、租户等最小字段，写入验收记录便于回填场景配置。

## 2. 首版不申请

| 资源 | 原因 |
| --- | --- |
| `operate_task` / `sdk_operate_task` / `sdk_operate_task_node` | 首版不执行/不操作任务；且普通 `operate_task` 用户态认证存在历史未决项，不在本应用处理 |
| `apply_token_by_app` | 首版只做本人授权，不做代申请 |
| `create_space` | 空间由管理员按管理流程创建；仅当明确改用 API 建空间时再单独申请 |
| `revoke_token` | 首版不主动撤销票据；票据默认到期失效。如测试生命周期要求撤销，再单独申请并禁止提交空对象 `{}` |
| 除 1.1 的 `create_template`/`create_task` 外的模板写接口（`update_template`、`release_template`、`debug` 相关等） | 首版不开放编辑；编辑场景仅作为策略对照，`LAB_ENABLE_EDIT` 初始关闭 |
| 其他 SDK 列表/变量/插件接口 | 首版只对照模板详情与任务详情 |

## 3. 出站请求约定（已实现）

- `POST {base}space/{G}/apply_token/`，请求体仅包含：
  ```json
  {"resource_type": "TEMPLATE", "resource_id": "<S>", "permission_type": "VIEW"}
  ```
- `GET {base}sdk/template/{S}/?space_id={G}`、`GET {base}sdk/task/get_task_detail/{T}/?space_id={G}`
- 请求头：
  - `X-Bkapi-Authorization`：JSON，包含 `bk_app_code`（= 新 SaaS 的 `BKPAAS_APP_ID`）、`bk_app_secret`（= 平台托管的 `BKPAAS_APP_SECRET`）、`bk_token`（当前登录用户凭据，由服务端从登录态获取）；
  - `X-Bk-Tenant-Id`：当前已认证用户的真实租户（来自可信登录态，不接受前端输入）；
  - `BKFLOW-TOKEN`：本次 `apply_token` 返回的资源票据（仅 SDK 调用携带）。
- `requests.Session` 关闭环境代理（`trust_env=False`）、禁止重定向（`allow_redirects=False`）、设置超时（默认 10 秒，连接/读取超时均受控）。
- 仅访问配置的固定 HTTPS 网关根地址；不记录请求头/响应体/原始异常。

## 4. 申请方式（人工操作提示）

进入 PMC 蓝鲸 API 网关 → 选择网关 `bkflow-eng-svc` → 资源权限/应用权限 → 选择新应用 `bkflow-embed-lab` → 申请上述 3 个 P0 资源（如需启用流程列表的创建/复制/建任务，再申请 1.1 中 3 个资源；或由网关管理员按清单批量授权）→ 记录授权结果与生效时间。若平台要求填写申请理由，可使用：

> BKFlow 全租户空间改造验收：通过独立测试 SaaS 以真实用户身份申请资源票据，仅调用只读 SDK 接口对照模板/任务数据，不执行任务、不修改模板。

## 5. 验收检查点

- 应用身份：确认申请接口使用的 `bk_app_code` 为 `bkflow-embed-lab`（非 `bk_sops`），且请求租户与登录用户真实租户一致；
- 全租户：请求头 `X-Bk-Tenant-Id` 指定 canway/zhongjin/system 时，网关按全租户应用规则处理；
- 拒绝路径：普通用户申请共享模板 `EDIT` 或仅草稿模板 `VIEW`、跨租户访问对方私有资源/任务时，由网关或 BKFlow 资源授权拒绝，不签发/不返回业务数据；
- 日志：抽查网关与 SaaS 访问日志，确认无 `token=` 查询串、无 `BKFLOW-TOKEN` 与 `X-Bkapi-Authorization` 明文。
