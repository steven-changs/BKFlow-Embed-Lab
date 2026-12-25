# 问题与阻塞事项清单

更新日期：2026-12-25  
说明：以下均为**尚未获得平台权限或资源**造成的阻塞，不包含已通过本地模拟验证的代码问题。

## 1. 需要平台权限或人工确认的事项

| 编号 | 阻塞项 | 所在层 | 需要谁操作 | 具体动作 | 解除后复测 |
| --- | --- | --- | --- | --- | --- |
| B01 | 新 SaaS 应用未注册，全租户资格未确认 | 蓝鲸开发者中心 | PMC 应用管理员 | 创建应用 `bkflow-embed-lab`（或平台分配 ID），确认 `tenant_mode=global`、应用归属 `system`，配置测试环境模块 `default` | I01、I03–I05 |
| B02 | 独立私有仓库、构建流水线与测试环境未建立 | GitHub/GitLab + PMC 流水线 | 仓库/流水线管理员 | 创建独立私有仓库，推送本目录 `main`；关联测试模块，配置构建检查与部署；禁用自动推广 | I12 及所有 PMC 实测 |
| B03 | 新应用无网关 P0 资源授权 | API 网关（bkflow-eng-svc） | 网关管理员 | 授权 `apply_token`、`sdk_fetch_template`、`sdk_get_task_detail`；核实应用与 global 空间绑定 | I03、I05、I09、I11 |
| B04 | 独立 global 测试空间与测试数据未创建 | BKFlow 管理 | BKFlow 管理员 | 创建空间 G（system/global/绑定新应用），发布模板 S（版本 V），创建 D、C、Z、TC、TZ；回填真实 ID | I03–I11 |
| B05 | 真实测试用户名单与登录态字段待提供/核实 | 蓝鲸统一登录 + SaaS 配置 | PMC 应用管理员/测试负责人 | 提供 system、canway、zhongjin 至少各一名获准用户真实用户名；确认登录态可读取 `username`、`tenant_id` 与可用用户凭据 | I01、I03、I04 |
| B06 | BKFlow 页面嵌入策略与真实登录跳转未实测 | BKFlow 站点/浏览器 | 站点与运维负责人 | 探测无票固定入口，记录 `frame-ancestors`/CSP/X-Frame-Options/登录跳转/站点 Cookie 实际拦截层；不修改 BKFlow 安全策略 | I02、I03 |
| B07 | 网关/代理/监控/访问日志脱敏未核查 | 网关与运维 | 网关管理员/运维 | 核对不记录 `X-Bkapi-Authorization`、`BK_TOKEN`、`BKFLOW-TOKEN`、含 `token=` 查询串与响应体 | I12 及 L07 真实日志复核 |

## 2. 代码层面已知限制（非阻塞，已在文档说明）

| 编号 | 事项 | 当前处理 |
| --- | --- | --- |
| L-01 | 首版仅支持 3 种固定 `kind`（模板查看/编辑、任务查看），不支持调试、任务执行、任意跳转 | 按任务书范围实现；后续按开关与权限逐批扩展 |
| L-02 | PMC 默认 `LAB_ENABLE_EDIT=false`、`LAB_ENABLE_TASK=false`、`LAB_ENABLE_OPERATE=false` | 部署后填写真实空间/模板/任务配置，编辑与任务场景由管理员按需开启 |
| L-03 | 真实网关响应字段（如草稿标记字段名、`auth`、`tenant_id`）可能随版本差异缺省 | 解析逻辑对缺省字段返回 `null`/`未返回`，不虚构字段；PMC 实测时以实际响应调整脱敏提取并记录 |
| L-04 | 依赖 BlueApps `bk_token` 登录中间件获取 `request.user` 与站点 Cookie `bk_token` | PMC 实测 I01 时核对登录中间件凭证是否可用；若平台仅提供应用会话而无用户态网关凭据，按任务书列为集成阻塞，不冒用其他应用、不改代申请 |
| L-05 | iframe `load` 事件只表示已导航 | 页面明确提示“待人工核对”，验收需人工确认画布版本/节点；不读取子页 DOM 或依赖 `postMessage` 授权 |
| L-06 | 切换资源/退出时 BKFlow 站点自身 `bkflow-token` Cookie 可能保留旧票据 | 本 SaaS 每次销毁并新建 iframe，由 BKFlow 页面首次初始化读取 URL 新 token 并覆盖 Cookie；旧 Cookie 残留影响需在 I07/I08 用隔离浏览器配置核实 |
| L-07 | 首版未实现票据撤销 | 票据默认由空间配置到期（通常 1 小时）；如需主动撤销需另行申请 `revoke_token` 权限 |
| L-08 | `app_desc.yaml` 声明 MySQL 附加资源 | 若平台模板不需要或自动注入数据库变量，按平台实际调整 `DATABASES`/addons 后重新验证 `/readyz` 与登录 |
| L-09 | 本地未取得 PMC 开发者中心实际提供的官方 Python SaaS 项目模板 | 当前基于已安装的 `blueapps` 框架与标准 `app_desc.yaml` 约定实现；创建应用时需与平台实际模板的运行时、MySQL 变量名、登录配置项逐项对齐后再部署 |
| L-10 | 本地 BKFlow 使用 FakeUser 管理员且豁免登录，模拟 Token 不写入 BKFlow 数据库 | 仅本地联调限制，VIEW 场景也可能进入编辑/保存；不得据此判断权限通过，VIEW/EDIT 与租户隔离须在 PMC 用真实 Token 验证 |
| L-11 | BKFlow 编辑页通过 `localStorage.tplTabStorage` 统计多标签页，父页面移除 iframe 时清理不一定执行 | 保存时多标签页提示为 BKFlow 前端上游行为且仅为二次确认；验收台已禁用加载中重复点击并在切换/关闭时先导航 `about:blank`；必要时在 BKFlow 来源执行 `localStorage.removeItem('tplTabStorage')` |

## 3. 当前未完成工作

- 未注册 PMC SaaS 应用、未创建独立仓库远端、未推送、未配置流水线、未部署；
- 未创建独立 BKFlow global 空间与测试资源；
- 未申请任何网关权限；
- 未执行任何真实登录、iframe 嵌入与 SDK 联调；
- 未记录任何真实环境的“通过”结论。
