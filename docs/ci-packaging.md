# Git 仓库与流水线打包部署流程分析

日期：2026-12-25  
范围：独立测试 SaaS `BKFlow-Embed-Lab`（应用 ID 拟 `bkflow-embed-lab`，单 Web 模块 `default`）。

## 1. 当前代码仓状态

- 本地独立目录：`D:\program\project\BAK1\BKFlow-Embed-Lab`
- 本地 Git 仓库已初始化：分支 `main`，无远端（`git remote -v` 为空），工作区已提交全部代码与文档；
- 已跟踪/准备提交内容：`app_desc.yaml`、`runtime.txt`、`requirements.txt`、`settings.py`、`config/`、`lab/`、`tests/`、`bin/`、`scripts/`、`docs/`、`.env.example`、`.gitattributes`；
- 已忽略且不应提交：`db.sqlite3`、`staticfiles/`、`.env`、`.idea/`、`__pycache__/`；
- 仓库侧打包前置项已补齐：
  - `runtime.txt`（`python-3.11.17`，与 BKFlow PMC 运行版本对齐）；
  - `.gitattributes`（Shell/Python/YAML 等统一 LF，避免 Windows 换行导致 `bash bin/start_web.sh` 失败）；
  - `bin/pre_release.sh`（`check`、`migrate`、`createcachetable account_cache`（已存在跳过）、`collectstatic`，必需步骤失败即中断）；
  - `scripts/ci_check.sh`（安装依赖、`manage.py check`、71 项单测、敏感信息检查）；
  - `scripts/check_secrets.py`（高置信度凭据模式扫描）；
  - `bin/start_web.sh`（gunicorn，访问日志不含查询串，端口 5000）。

## 2. 平台打包模型（蓝鲸 PaaS 3 / Python SaaS）

当前项目按蓝鲸开发者中心标准 Python SaaS 形态组织，**首选方式是由 PaaS 直接从 Git 仓库拉取源码打包，无需先在本地自行打成 Docker 镜像**：

```text
Git 仓库（main / 测试分支）
   ↓ PaaS 关联代码库 + 模块 default
构建（Python buildpack）
   - 读取 app_desc.yaml（模块、进程、环境变量、addons、hooks）
   - 读取 runtime.txt 选择 Python 3.11.17
   - 读取 requirements.txt 安装依赖
   - 产出可运行构建版本/镜像并记录提交号与构建号
   ↓ 部署到测试环境模块 default
预发布钩子 bin/pre_release.sh
   - manage.py check
   - manage.py migrate（创建 blueapps account/session 等表）
   - createcachetable account_cache（已存在跳过）
   - collectstatic（打包静态资源，Whitenoise 提供）
   ↓
启动进程 bash bin/start_web.sh
   - gunicorn wsgi:application，监听 0.0.0.0:${PORT:-5000}
   - 平台探活 /healthz、/readyz
```

### 关键文件职责

| 文件 | 作用 | 注意事项 |
| --- | --- | --- |
| `app_desc.yaml` | PaaS 应用/模块/进程/环境/附加资源/钩子声明 | `sourceDir: ./`；`addons: mysql`；Web 进程 `bash bin/start_web.sh`；预发布 `bash bin/pre_release.sh`；不写任何密钥 |
| `runtime.txt` | 构建 Python 版本 | 当前 `python-3.11.17`，需与 PMC 模板可用版本一致 |
| `requirements.txt` | 构建期依赖 | 已锁定本地验证版本；需确认 PMC PyPI 镜像存在同版本，尤其 `blueapps==4.16rc6`、`requests==2.33.0` |
| `bin/pre_release.sh` | 部署前初始化 | 迁移/缓存表/静态收集；需要平台 MySQL 环境变量可用；`LAB_MODE=mock` 时跳过数据库步骤仅用于本地 |
| `bin/start_web.sh` | 启动命令 | 绑定 `${PORT:-5000}`；日志格式 `%(U)s` 不含查询串，避免票据进入访问日志 |
| `.gitattributes` | 统一 LF | 确保 `bin/*.sh` 在 Linux 构建环境中正常执行 |
| `.env.example` | 配置样例 | 只有占位符；真实值与密钥走平台托管环境变量 |

### 平台侧必须确认的打包前置

1. **MySQL 附加资源**：`app_desc.yaml` 已声明 `addons: mysql`。需确认平台注入的是 `MYSQL_NAME/USER/PASSWORD/HOST/PORT`（或 `GCS_MYSQL_*`），因为 `config/default.py` 通过 BlueApps 默认库配置读取这些变量；若实际模板注入变量名不同，需要调整 `config/default.py` 后再部署。
2. **依赖可安装**：构建机 `pip install -r requirements.txt` 能拉取全部锁定版本；若镜像缺少预发布版本，升级为 PMC 平台模板实际可用版本并回归测试。
3. **静态资源**：`pre_release` 执行 `collectstatic`，应用使用 Whitenoise 提供 `/static/`；平台若启用独立静态资源域名/前缀（`BKPAAS_REMOTE_STATIC_URL`）需部署后验证登录页样式与 JS 加载。
4. **统一登录中间件**：`config/default.py` 仅在 `LAB_MODE=pmc` 时加载 `blueapps.account`、登录中间件、`account_cache` 与数据库；`app_desc.yaml` 已固定 `LAB_MODE=pmc`，平台内误配 mock 会被 `/readyz` 拒绝（503）。
5. **首次部署空配置策略**：`LAB_SPACE_ID`、`LAB_SCENARIOS`、`LAB_USERS` 目前为空。先部署可登录空状态版本以获取真实测试环境访问地址 `platform_url` 供创建 BKFlow 空间使用；资源就绪后在平台填入真实值并重新加载进程，确认 `/readyz` 返回 200 且 `mode=pmc`。

## 3. 放到 Git 上的步骤（需要你创建独立私有仓库）

当前没有远端，且原 BKFlow 仓库不能被推送。请先在你们的 Git 平台（工蜂 / GitLab / GitHub 等）创建**独立私有仓库**，然后执行：

```bash
cd D:/program/project/BAK1/BKFlow-Embed-Lab
git remote add origin <独立私有仓库地址>
git push -u origin main
```

如果平台要求标签与发版对应：

```bash
git tag v0.1.0
git push origin v0.1.0
```

推送前核对：

```bash
git ls-files | grep -E "db\.sqlite3|staticfiles/|\.env$|\.idea/" && echo "存在不应提交文件" || echo "仓库内容干净"
git ls-files --eol bin/start_web.sh bin/pre_release.sh | grep -v "i/lf" && echo "换行异常" || echo "脚本 LF 正常"
```

## 4. 流水线打包方案

### 方案 A（推荐）：PaaS 关联 Git 仓库自动构建

1. 蓝鲸开发者中心 → 应用 `bkflow-embed-lab` → 代码库/模块绑定 → 选择独立私有仓库与分支（`main` 或保护后的发布分支）；
2. 模块 `default` 的源码目录保持 `./`；
3. 平台触发构建：checkout → buildpack 读取 `app_desc.yaml` / `runtime.txt` / `requirements.txt` 安装依赖并构建；
4. 部署到测试环境：执行 `bin/pre_release.sh` → 启动 `bin/start_web.sh`；
5. 记录构建号、提交 SHA、部署版本；保留上一通过版本用于回退。

### 方案 B：CI 平台先检查再打包源码产物

如 PMC 使用蓝盾 / GitLab CI / GitHub Actions 统一流水线，建议阶段如下：

| 阶段 | 执行内容 | 命令/产物 | 失败处理 |
| --- | --- | --- | --- |
| 1 检出 | 拉取指定分支/标签，记录提交 SHA | `git checkout <ref>` | 失败终止 |
| 2 依赖安装 | 安装锁定依赖（可缓存 pip） | `python -m pip install -r requirements.txt` | 失败禁止发布 |
| 3 质量门禁 | 项目检查、71 项单测、敏感信息扫描 | `bash scripts/ci_check.sh`（`CI_SKIP_PIP=1` 可跳过重复安装） | 失败禁止发布 |
| 4 打包源码产物 | 只打包 Git 已跟踪文件，天然排除 `db.sqlite3`/`staticfiles`/`.env` | `git archive --format=tar.gz --prefix=bkflow-embed-lab/ -o build/bkflow-embed-lab-${COMMIT_SHA}.tar.gz HEAD` | 产物命名带 SHA |
| 5 产物校验 | 确认包内无本地库/密钥/静态产物且含必需文件 | 列出 tar 内容并做校验和 | 异常终止 |
| 6 部署/触发 | 调用 PaaS 部署（API/流水线插件）部署到测试模块 `default`；或由 PaaS 流水线构建部署 | 覆盖部署，执行预发布钩子 | 失败保留旧版本 |
| 7 发布后检查 | 探活、就绪、登录与画布冒烟 | `GET /healthz`、`GET /readyz`、真实登录检查 | 触发回退 |

说明：

- 不建议把 `staticfiles/` 打进源码产物；`pre_release.sh` 会在部署阶段执行 `collectstatic`。
- 不建议在 CI 产物中携带 `.env`、`db.sqlite3`、`.idea`；`git archive` 不会包含被 `.gitignore` 忽略且未跟踪的文件（注意不要 `git add -f` 这些文件）。
- 真实密钥（`BKPAAS_APP_SECRET`、数据库密码）由平台托管注入；CI 中仅保存部署凭据（如 PaaS API 凭据），并开启掩码。
- 环境变量（`LAB_SPACE_ID`、`LAB_SCENARIOS`、`LAB_USERS` 等）建议在平台环境配置中维护，不写入 `app_desc.yaml` 的真实值或 CI 明文；如需版本化，可只在受控的部署配置中维护非敏感参数。

### 示例：GitLab CI（若使用 GitLab/工蜂，可按实际 runner 调整）

```yaml
stages:
  - verify
  - package

verify:
  stage: verify
  image: python:3.11
  script:
    - bash scripts/ci_check.sh

package:
  stage: package
  image: alpine:3.20
  needs: ["verify"]
  script:
    - apk add --no-cache git tar gzip
    - mkdir -p build
    - git archive --format=tar.gz --prefix=bkflow-embed-lab/ -o build/bkflow-embed-lab-${CI_COMMIT_SHA}.tar.gz HEAD
    - tar -tzf build/bkflow-embed-lab-${CI_COMMIT_SHA}.tar.gz | grep -E "db\.sqlite3|(^|/)\.env$" && exit 1 || true
  artifacts:
    paths:
      - build/*.tar.gz
    expire_in: 7 days
```

> 若代码库已由蓝鲸开发者中心直接关联并构建，则 `package` 产物仅作为归档/回溯，不需要手工上传到 PaaS。

### 示例：蓝盾 / 蓝鲸 CI 思路

- 拉代码插件：关联独立仓库、分支/标签；
- 构建环境：Python 3.11；
- 构建脚本：`pip install -r requirements.txt`、`bash scripts/ci_check.sh`；
- 归档插件：`git archive` 产物或由 PaaS 构建包自动归档；
- 部署插件：调用蓝鲸开发者中心部署测试环境模块 `default`；
- 质量红线：阶段 3 失败禁止进入部署插件；生产环境部署仅人工触发并保留回退版本。

## 5. 推荐流水线触发策略

| 事件 | 流水线行为 |
| --- | --- |
| 合并请求到 `main` | 执行 `scripts/ci_check.sh`（check + 71 tests + secret scan），禁止发布 |
| 推送到 `main` / 测试分支 | 质量门禁通过后构建并部署 PMC 测试环境模块 `default`（或人工确认后部署） |
| 打标签 `v*` | 构建归档产物；是否自动推广生产需单独决策（本项目目前只部署测试环境） |

## 6. 部署后验证顺序（测试环境）

1. `GET /healthz` → 200 `{"status":"ok"}`；
2. `GET /readyz` → 200 `{"status":"ready","mode":"pmc"}`；首次空配置部署出现 503 属于预期，按原因补齐 `LAB_SPACE_ID`、`LAB_SCENARIOS`、`LAB_USERS` 后重启；
3. 真实蓝鲸登录进入验收台，确认 `/api/me/` 返回可信租户（system/canway/zhongjin）与脱敏用户；
4. 选择流程 → 申请 Token → 加载画布，检查 iframe 画布版本/节点与人工确认结论；
5. 执行 SDK 接口对照，确认脱敏字段与 iframe 分开记录；
6. 检查网关、反向代理、SaaS 访问日志无 `token=`、`BKFLOW-TOKEN`、`bk_token`、`X-Bkapi-Authorization` 明文；
7. 回退演练：在平台回退到上一通过版本，核对 `/healthz`、`/readyz` 与登录。

## 7. 仍需人工确认/提供的信息

1. **Git 平台与仓库地址**：工蜂 / GitLab / GitHub 或其他；仓库组织与私有权限；是否允许我从本地推送（需要远端地址与授权）还是由你推送。
2. **流水线平台**：使用蓝鲸开发者中心自带的源码构建/部署流水线，还是蓝盾 / GitLab CI / GitHub Actions；若需要仓库内 CI 文件名（如 `.gitlab-ci.yml`）我可以按实际平台补全。
3. **PMC 应用注册信息**：`bkflow-embed-lab` 是否可用、模块名是否 `default`、是否使用平台标准 Python SaaS 模板、Python 可用版本与 PyPI 镜像。
4. **MySQL 附加资源注入的变量名**（`MYSQL_*` 还是 `GCS_MYSQL_*` 或其他），以及是否需要调整 `config/default.py` 的数据库读取逻辑。
5. **部署凭据**（仅用于 CI 部署插件，不写入仓库；请由你在平台托管配置）。
6. BKFlow 独立空间 G、模板 S/D、私有副本 C/Z、任务 TC/TZ 与真实测试用户名单，用于填写 `LAB_SPACE_ID`、`LAB_SCENARIOS`、`LAB_USERS`。
