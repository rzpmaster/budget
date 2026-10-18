# 开发与运行指南

本文保留项目的开发进度、接口说明、本地运行方式和实现细节。产品概览及 Docker 部署请参阅仓库根目录的 README。完整需求见 [需求文档](REQUIREMENTS.md)，模块边界见 [技术设计](TECHNICAL_DESIGN.md)。

## 当前开发进度

已建立五模块目录，实现账号注册登录、组织创建切换、管理员逐成员消费权限，以及独立的手工消费新增、列表、修改、软删除和恢复 API。消费不要求有预算、金融账户或用途，日期默认组织时区的今天。

预算模块现已支持年度预算创建、两层项目、父子金额约束、月份安排与快捷分配、排序及跨组移动、软删除草稿项目、复制和定档。空金额或零金额阻止定档；定档后普通修改被拒绝，管理员可确认并填写原因，对已有项目字段、金额及月份安排例外更正，保留完整审计。

消费分发已支持独立的分发队列、单笔及批量手工分发、预算外支出与撤回归属。目标必须是同组织、同核算年度、同币种的已定档预算有效叶子项目；普通成员沿用消费编辑授权。批量操作整笔回滚，分发与消费修改共享消费版本。修改年份或币种后，失效归属自动撤回；软删除保留关联供管理员恢复。

预算执行分析已提供只读年度总览、12 个月趋势、父子项目执行、月度提示和明细下钻。金额按币种及核算期间分别计算，实际消费区分预算内、预算外和未归类，父子汇总不重复累计；状态包含文字及图标，并已接入前端展示。

已接通 Next.js 前端：注册登录、组织切换、逐成员权限、手工消费、预算树和月份编制、定档、管理员例外更正、单笔及批量消费分发、年度/月度执行图表和明细下钻。提供亮色、暗色和跟随系统主题；界面使用 next-intl 支持中文和英文。

所有下拉控件采用统一主题样式；支持自定义选择器的浏览器同时使用主题菜单。组织与权限入口仅管理员可见。管理员可在「自动消费与审核 → 自动记账」保存 QQ 邮箱地址和独立 IMAP 授权码，授权码加密存储且不回显。支持测试当前表单的 IMAP/TLS 连接、设置定时拉取、五字段 Cron 表达式（默认 `0 0 1 * *`，按组织时区每月 1 日 00:00）、无需开始日期，支持最多 50 个发件人地址及备注。定时拉取默认关闭，启用后按保存的发件人精确匹配，只读收件箱，不改变已读状态。邮件按邮箱、UIDVALIDITY 和 UID 去重并加密缓存。后台自动解析招商银行 HTML 账单，普通消费自动入账，退款关联原消费后人工确认；还款排除，退款沿用原消费核算日期，疑似重复显式确认。盖章 PDF 等附件格式保留待处理。

邮箱配置及定时任务使用 `mailbox_connections`、`mailbox_polling`、`mailbox_schedules` 和 `mailbox_messages` 表，升级后运行 `python -m app.migrate` 或重新运行后端启动脚本。加密密钥可由 `MAILBOX_ENCRYPTION_KEY` 提供（Fernet 格式）；未配置时首次保存自动生成 `backend/.mailbox.key`。备份邮箱配置须同时保留此密钥，丢失后需重新填写授权码；密钥文件已排除 Git。

规则及 AI 自动分发和邀请邮件尚未实现。邮件解析与逐笔审核已接入「消费记录 → 邮件解析与审核」；退款通过审核接口关联原消费并按原核算期间抵扣，分析按独立核算日期计算。定档后的结构迁移仍未开放，避免绕过已有消费保护；当前增量尚非完整 MVP。

预算金额支持 CNY、USD、JPY、HKD、EUR；按币种最小货币单位校验，平均分配使用整数货币单位处理尾差。集成测试使用 SQLite，尚未完成 PostgreSQL 环境验证。

## 预算接口

组织前缀为 `/api/v1/organizations/{organization_id}/budgets`，身份使用登录 Cookie。成员可读，管理员可写。修改请求携带整份预算的 `version`；成功返回完整预算及新版本，旧版本返回 409。

| 接口 | 用途 |
|---|---|
| `GET /`、`POST /` | 列表及创建年度预算 |
| `GET /{id}`、`PUT /{id}` | 读取及修改草稿名称、说明；年份币种不可改 |
| `POST /{id}/items` | 新增一级项目 |
| `POST /{id}/items/{parent_id}/children` | 在一级项目下新增子项目；有月份安排时须明确 `inherit_allocations=true` |
| `PUT /{id}/items/{item_id}` | 修改项目；未提交 `allocations` 时保留原安排，空数组表示清空 |
| `PUT /{id}/items/{item_id}/allocations` | 替换完整月份安排 |
| `POST /{id}/items/{item_id}/allocation-preset` | `even` 平均分配、`all` 全部安排到指定月、`monthly` 每月金额乘 12 |
| `PUT /{id}/order` | 一级项目排序或受影响父组的完整子项目排序与移动 |
| `POST /{id}/items/{item_id}/delete` | 软删除草稿项目及其子项目 |
| `POST /{id}/lock` | 校验并定档，不停止记录消费 |
| `POST /{id}/corrections/{item_id}` | 已定档项目的管理员例外更正，须 `confirmed=true` 和非空 `reason` |
| `POST /{id}/copy` | 按 `source_version` 复制到新年度草稿，原预算不变 |

## 消费分发接口

组织前缀为 `/api/v1/organizations/{organization_id}/distribution`。

- `GET /`：分页读取已确认、未删除的消费及其归属，支持核算年度 `year`、币种 `currency` 和状态 `state` 筛选，状态为 `project`、`outside`、`unclassified`。没有关联的消费自然属于未归类，不需要生成占位记录。
- `PUT /`：单笔分发。请求包含 `consumption_id`、消费当前 `version`、归属 `state`；归入项目时还须传 `budget_id`、`budget_version` 和 `item_id`。标记预算外支出须指定已定档预算及版本，不能同时指定项目；清除归属则不能指定预算或项目。
- `POST /batch`：以 `assignments` 数组提交最多 200 笔分发。任意一笔失败时全部回滚；不允许同一消费重复出现。

分发操作返回消费的新版本，后续编辑或再次分发须使用该版本。预算通过无内容变化的行写入保护与管理员更正串行化，分发不会增加预算版本。仅修改同年度的消费月份、金额或用途时保持有效归属；跨年度或项目币种变化自动撤回为未归类并留审计。消费金额仍由消费模块维护。

## 预算执行分析接口

组织前缀为 `/api/v1/organizations/{organization_id}/analysis`，仅提供 GET。组织成员可读，所有查询强制组织隔离。

- `GET /overview?year=2027&month=8&currency=CNY`：返回年度及指定月消费净额、待确认数量与净额、12 月趋势、预算汇总和包含父子项目的执行结果。`year` 必填；`month` 默认为组织时区的当前月份，`currency` 默认为组织币种。无预算或只有草稿时也能查询实际消费；草稿项目不生成执行率或超支结论。
- `GET /consumptions?year=2027&month=8&item_id=...`：分页读取参与统计的已确认、未删除明细。父项目下钻包含其叶子子项目；可用 `state=project|outside|unclassified` 分别下钻三种实际消费。币种默认同上。

`annual.net` 是全部已确认消费减退款；`project_net + outside_net + unclassified_net = net`。`budget.assigned_actual` 只表示已归入预算项目的净额，不能当作全部消费；待确认金额单独提示，忽略和已删除记录不参与核算。金额使用十进制字符串返回。

年度项目状态使用精确金额判断：实际大于预算为 `over`，达到 80% 且未超过预算为 `warning`，使用率只用于展示，不用四舍五入后的百分比判定超支。月度状态独立使用 `above`、`near`、`below`、`unplanned` 等提示。`signal` 同时包含 `code`、中文 `label` 和图标名称 `icon`，前端用文字和图标共同展示。

## 本地运行

项目根目录提供 PowerShell 启动脚本（也可从其他工作目录通过脚本绝对路径调用）：

```powershell
# 首次使用：创建 backend/.venv 并安装后端依赖
.\scripts\start-api.ps1 -Install

# 后续启动，可选开启开发热重载
.\scripts\start-api.ps1 -Reload

# 自定义端口或 Python 可执行文件
.\scripts\start-api.ps1 -Port 8010 -PythonPath 'C:\path\to\python.exe'
```

脚本优先使用项目虚拟环境，否则使用 PATH 中的 Python；要求 Python 3.12+。它从 `backend` 启动，首次自动复制 `.env.example` 为 `.env`，初始化缺失数据表，再以前台方式启动 API，按 Ctrl+C 停止。已有 `.env` 不会覆盖；只有显式指定 `-Install` 才安装依赖。后端脚本只启动 API，前端在另一个终端启动。

前端要求 Node.js 20.9+，启动脚本会先激活 `backend/.venv`，再用 Node.js 运行前端。请先用 `start-api.ps1 -Install` 创建项目虚拟环境，然后在第二个终端执行：

```powershell
# 首次安装并启动；之后省略 -Install
.\scripts\start-web.ps1 -Install
# 后端地址不同于默认 8000 时
.\scripts\start-web.ps1 -Port 3000 -BackendUrl http://127.0.0.1:8010
```

打开 `http://127.0.0.1:3000`。前端同源代理 `/api/v1`，默认连接 `http://127.0.0.1:8000`，后端 `ALLOWED_ORIGINS` 须包含实际前端地址。自定义代理地址由 `BACKEND_URL` 提供；生产构建时也须设置它，因为重写规则在构建时确定。后端和前端均以前台运行，分别按 Ctrl+C 停止。

在 Windows 下，也可以从第三个终端一次关闭本项目的前后端服务：

```powershell
.\scripts\stop.ps1
```

启动脚本在 `.runtime/` 记录进程 ID、启动时间和可执行文件路径；停止脚本核对身份后关闭整棵服务进程树，包括热重载子进程，自定义端口也适用。进程记录不提交 Git，重复停止可安全执行。兼容旧启动方式时，仅识别本项目虚拟环境启动的 Uvicorn，以及命令行包含本项目 Next.js 完整路径的开发服务；不会仅凭端口或 `python/node` 名称关闭进程。旧脚本通过全局 Python 或自定义 `-PythonPath` 启动且没有进程记录的后端，请在原终端按 Ctrl+C 停止一次，之后使用新版脚本启动。

语言文件分别放在 `frontend/messages/zh-CN.json`、`frontend/messages/en-US.json`，内部按页面模块分组。组件通过 next-intl 读取词条，动态金额、数量和月份使用 ICU 参数；用户录入的账本名、项目名等业务数据不参与翻译。新增语言时添加对应 JSON，并在 `src/i18n/catalogs.ts` 注册。`npm run check:i18n` 检查各语言词条是否齐全、ICU 参数是否一致，以及组件中是否新增中文硬编码；生产构建前自动执行检查。正文基准字号 15px，辅助说明以 13–14px 为主，最小字号不低于 12px。

前端检查：在 `frontend` 执行 `npm run typecheck`、`npm run lint`、`npm run build`。当前锁定的开发期 ESLint 依赖存在 braces 传递依赖审计告警，暂无兼容补丁；不要使用 `npm audit fix --force` 强行降级框架工具。生产依赖审计单独使用 `npm audit --omit=dev`。

也可手工运行：

需要 Python 3.12+，在 `backend` 目录执行：

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -e ".[dev]"
Copy-Item .env.example .env
.\.venv\Scripts\python -m app.migrate
.\.venv\Scripts\python -m uvicorn app.main:app --reload
```

默认使用本地 SQLite，数据库文件为 `backend/budget.db`（在 `backend` 目录启动时）；通过 `DATABASE_URL` 配置 PostgreSQL。生产环境必须启用 HTTPS 和 `SECURE_COOKIES=true`。交互接口文档位于 `/docs`。

此前已初始化数据库时，再运行 `python -m app.migrate` 创建新增预算及分发表，不会删除现有账号或消费表。

测试：在 `backend` 执行 `python -m pytest -q -p no:cacheprovider`。

## VS Code 环境

使用 VS Code 打开项目根目录，工作区默认解释器指向 `backend/.venv`，新终端自动激活该环境；测试发现和执行目录设为 `backend`。所需 Python、Pylance 和 Python Environments 扩展已在工作区推荐。

首次使用先创建并安装虚拟环境，可运行 `scripts/start-api.ps1 -Install`。如果此工作区此前已经选择过其他解释器，执行一次 `Python: Select Interpreter`，选择 `backend/.venv/Scripts/python.exe`，然后关闭旧终端并新建终端；后续会记住选择。

定时拉取进程随 API 服务启动，每 30 秒检查到期任务；多进程通过数据库租约防止重复执行。每轮最多处理 20 封候选邮件，超出 5 MiB 的邮件记录为超限并跳过；每次完成后按 Cron 计算下一次执行时间。管理员也可点击「立即拉取」，使用已保存配置执行；定时关闭时仍可手动拉取，同一组织不并发拉取。连接验证只登录并以只读方式打开收件箱，不会开始拉取邮件。

## 邮件解析与退款审核

「自动消费与审核」页展示解析汇总及账单明细，消费记录页只展示实际消费。普通消费校验通过且无疑似重复时自动入账，不需要信用卡账户；退款进入待审核，必须选择对应原消费。还款直接排除。异常和疑似重复明细保留人工处理，未支持的附件保留待处理。

部分退款显示原消费剩余净额和累计退款；全额退款保留原消费并标记“已全额退款”，净额显示零。原金额与退款事实独立保留，汇总仍按原消费减去关联退款计算，退款沿用原消费核算日期及预算归属。关联后不允许直接编辑或删除原消费或退款，以免破坏退款上限与追溯。

接口前缀 `/api/v1/organizations/{organization_id}/mailbox`，仅管理员可处理邮件。`POST /parse` 解析缓存；`GET /review-summary`、`GET /statements`、`GET /messages` 查询状态；`GET /statements/{id}/transactions` 支持状态筛选和分页。`POST /transactions/{id}/review` 使用 `{"version":1,"action":"confirm","original_consumption_id":"原消费 ID"}` 确认退款。忽略用 `{"version":1,"action":"ignore"}`。金额、日期、币种或类型异常可在审核时修正；疑似重复需显式 accept_duplicate。金融账户接口已移除，旧表只保留历史兼容。

每次拉取后自动解析；后台也处理既有缓存。首版支持 CMB HTML 表格与 MIME/GB18030；附件和未知格式保留诊断。仓库仅包含合成测试样例，不保存真实邮件或个人交易。启动脚本自动新增 consumption_refund_links 表，已有普通消费候选将按上述规则自动入账。

退款审核会依据商户、金额和日期推荐原消费并展示匹配依据；明确唯一的等额匹配会预选，部分退款或多个相近候选保留人工选择。推荐只读，不自动抵扣；用户确认后才应用退款，仍可手动搜索其他原消费。

## 自动消费与审核

侧栏提供独立的「自动消费与审核」页面，消费记录页的「自动记账」按钮导航到此页。管理员可添加多个自动项，每项选择邮箱类型（当前 QQ）与银行类型（当前招商银行），配置独立授权码、发件人和 Cron。新建默认 Cron 为 `0 0 1 * *`；选择招商银行会填入 `ccsvc@message.cmbchina.com`，支持修改和备注。新流程不设置开始日期，拉取所有符合发件人规则的历史邮件，每批最多 20 封，继续拉取时依靠 UID 去重。

邮箱驱动注册表仅处理 IMAP 连接和读取，银行解析器注册表仅按银行类型解析；邮件缓存另存自动项和银行快照，修改配置不改写历史来源。每项支持验证连接、立即拉取与定时开关。旧单邮箱配置首次升级自动迁移到自动项，保留凭据、Cron、发件人、启用状态、验证和拉取记录，并关闭旧调度以防重复执行；历史邮件、账单和消费不重新导入。
