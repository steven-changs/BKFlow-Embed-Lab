# 部署、启动、健康检查与回退说明

## 1. 部署前提

- 已按 `docs/platform-manual-actions.md` 完成蓝鲸 SaaS 应用注册、独立私有仓库关联、构建流水线与测试环境模块配置；
- 应用具备全租户资格，平台已注入 `BKPAAS_APP_ID`、`BKPAAS_APP_SECRET`、`BKPAAS_ENVIRONMENT`、`BKPAAS_SUB_PATH`、`BKPAAS_URL`；
- BKFlow 网关已为 `bkflow-embed-lab` 授予 `apply_token`、`sdk_fetch_template`、`sdk_get_task_detail`，以及流程列表所需的 `get_template_list`（启用创建/复制/改名/删除流程、创建任务时还需 `create_template`、`update_template`、`delete_template`、`create_task`）；
- 已准备独立 global 测试空间 G、模板 S/D、可选私有副本 C/Z、任务 TC/TZ，并核对真实资源 ID；
- 已确认 SaaS 测试环境 HTTPS 地址与子路径、BKFlow 站点根地址、网关根地址。

## 2. 环境变量（平台托管注入）

首版 `LAB_MODE=pmc`，其余示例值（真实值由管理员填写，不写入仓库）：

```text
LAB_MODE=pmc
BKFLOW_SITE_URL=https://apps.<pmc-domain>/bkflow-eng-svc/
BKFLOW_GATEWAY_BASE=https://bkapi.<pmc-domain>/api/bkflow-eng-svc/prod/
LAB_SPACE_ID=<G>
LAB_SCENARIOS=<场景配置 JSON，见 test-data-setup.md>
LAB_USERS=<测试名单 JSON，见 test-data-setup.md>
LAB_ENABLE_EDIT=false
LAB_ENABLE_TASK=false
LAB_ENABLE_OPERATE=false
LAB_ENABLE_TEMPLATE_LIST=true
LAB_ENABLE_PROVISION=false
LAB_PROVISION_TENANTS=canway,zhongjin
LAB_PROVISION_ROLES=editor,space_admin
DJANGO_ALLOWED_HOSTS=*
LAB_LOG_LEVEL=INFO
```

说明：

- `BKFLOW_SITE_URL`、`BKFLOW_GATEWAY_BASE` 必须 HTTPS、不含用户信息/查询串/片段；站点地址保留部署前缀与结尾斜杠。
- `LAB_ENABLE_PROVISION=true` 时流程列表开放“创建流程 / 复制流程 / 编辑流程 / 重命名 / 删除流程 / 创建任务 / 授权”，默认关闭且仅允许 `LAB_PROVISION_TENANTS` 中角色的用户执行管理操作；被授权用户按授权级别可编辑或重命名对应流程。
- “授权”记录保存在本应用数据表 `lab_templategrant` 中，`bin/pre_release.sh` 的 `migrate` 会自动建表；`system` 租户 `space_admin` 通过“用户授权”入口授予任意租户普通用户的平台 `edit`/`task` 能力保存在 `lab_usercapabilitygrant` 表；两表均不保存票据、凭据或流程树。
- `BKPAAS_APP_ID`/`BKPAAS_APP_SECRET` 是**新 SaaS 自己的应用身份**，禁止复用 `bk_sops` 或旧应用密钥。
- `LAB_CSRF_TRUSTED_ORIGINS` 仅当存在跨域访问来源时填写 `https://<实际域名>`。
- 需要 MySQL 附加资源承载 BlueApps 登录用户、会话、缓存表与流程授权表。若平台未自动创建，`app_desc.yaml` 的 `addons.mysql` 已声明；实际资源名称/配额以平台创建向导为准。
- `bin/pre_release.sh` 会执行 `migrate`、`createcachetable account_cache`、`collectstatic`；若平台预发布钩子环境未注入数据库变量，请按平台模板改用受支持方式配置数据库。

## 3. 构建流水线建议

合并请求阶段（任一失败禁止发布）：

```bash
python -m pip install -r requirements.txt
python manage.py check
python manage.py test tests -v 1
# 敏感信息检查：禁止把真实密钥、Cookie、票据写入仓库或构建日志
```

部署测试环境阶段：

```bash
bash bin/pre_release.sh
bash bin/start_web.sh   # 由平台进程配置执行，端口 5000
```

配置要点：

- 运行时 Python 3.11/3.12（本地验证 3.12.10；依赖版本见 `requirements.txt`）；
- 仅一个 `web` 进程，副本 1~2，端口 5000；不启用 Celery、消息队列或额外 worker；
- 禁用自动推广到其它环境；
- 记录构建号、提交号、部署版本与回退版本。

## 4. 启动与健康检查

进程命令：`bash bin/start_web.sh`（gunicorn，访问日志格式不含查询串，避免 UUID/票据出现在访问日志）。

部署后检查顺序：

1. `GET /healthz` → 200 `{"status": "ok"}`；
2. `GET /readyz` → 200 `{"status": "ready", "mode": "pmc"}`；若 503，根据 `reasons` 分类修正配置，不查看任何真实密钥值；
3. 顶层登录 SaaS，确认页面顶部展示真实用户与可信租户（脱敏）；
4. 依次执行 `docs/test-report.md` 中的 I01~I12。

常见就绪失败原因：

| reasons | 处理 |
| --- | --- |
| `mock_mode_forbidden_in_platform` | 平台环境把 `LAB_MODE` 改为 `pmc` |
| `app_credentials_missing` | 确认平台已注入 `BKPAAS_APP_ID`/`BKPAAS_APP_SECRET` |
| `bkflow_site_url_missing` / `_not_https` / `_invalid` | 核对 `BKFLOW_SITE_URL` |
| `gateway_config_missing` / `_invalid` | 核对 `BKFLOW_GATEWAY_BASE` |
| `space_id_invalid` / `scenarios_not_configured` | 核对 `LAB_SPACE_ID` 与 `LAB_SCENARIOS` JSON |
| `allowlist_missing` | 核对 `LAB_USERS` JSON |

## 5. 回退与恢复

1. **发现异常（如疑似授权串用、票据处理异常）**：立即在平台把 `LAB_ENABLE_EDIT`/`LAB_ENABLE_TASK` 保持为 `false`，暂停对外演示；若需完全停止签发，回退到健康检查通过的上一构建或临时将入口指向错误提示版本（不修改 BKFlow）。
2. **回退 SaaS**：在蓝鲸开发者中心/流水线把测试环境模块回退到上一通过验证的构建版本；核对 `/healthz`、`/readyz` 与实际登录。
3. **不回退 BKFlow、不删除历史测试资源**；不在 BKFlow 侧修改或关闭安全策略来追求通过率。
4. **已签发票据**：关闭页面或回退 SaaS 不会自动撤销 BKFlow 中已签发的资源票据；默认有效期为空间配置（通常 1 小时），到期自动失效。若需要立即撤销，需另行申请网关 `revoke_token` 权限并按测试生命周期处理，且禁止提交空对象 `{}`。
5. **恢复验证**：回退后重新执行无票探测（I02）、无权限拒绝（I06）与 SDK/iframe 基础路径（I03、I05），确认无敏感信息残留。

## 6. 本地部署前自检命令

```bash
cd D:/program/project/BAK1/BKFlow-Embed-Lab
python manage.py check
python manage.py test tests -v 1
python manage.py collectstatic --noinput
```

使用模拟环境变量验证 PMC 配置解析（不发真实请求、不打印密钥）：

```bash
LAB_MODE=pmc BKPAAS_ENVIRONMENT=prod BKPAAS_APP_ID=bkflow-embed-lab BKPAAS_APP_SECRET=<dummy> \
BKPAAS_URL=https://paas.bk-pmc.bktencent.com BKPAAS_SUB_PATH=/bkflow-embed-lab/ \
BK_LOGIN_URL=https://paas.bk-pmc.bktencent.com/login \
BK_LOGIN_INNER_URL=https://paas.bk-pmc.bktencent.com/login \
BKFLOW_SITE_URL=https://apps.bk-pmc.bktencent.com/bkflow-eng-svc/ \
BKFLOW_GATEWAY_BASE=https://bkapi.bk-pmc.bktencent.com/api/bkflow-eng-svc/prod/ \
LAB_SPACE_ID=<G> LAB_SCENARIOS='<json>' LAB_USERS='<json>' \
python manage.py check
```
