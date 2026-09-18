# 个人预算管理系统技术设计文档

> 2026-09-18 修订：预算领域以 `AnnualPlan → PlanItem → MonthlyAllocation` 为主模型。`PlanItem.total_amount` 是项目超支的权威基准，月份安排可为空且仅提供月度偏差提示；父项由叶子项汇总。新增计划项支持年度总额或每月金额录入；每月金额换算为年度总额并生成 12 个月安排。月份编制支持将全部金额放入单月和平均分配到全年。下文仍出现的 `BudgetProject`、`MonthlyBudgetRule` 和“双预算模型”属于旧设计，实施时以本修订及 REQUIREMENTS.md v0.9 为准，并将在迁移完成后删除。

版本：v0.2（Plan 编制交互修订稿）
状态：已确认
关联需求：[REQUIREMENTS.md](./REQUIREMENTS.md) v0.9
更新日期：2026-09-18

## 1. 设计目标

本设计用于实现已确认的个人、家庭和小型组织预算管理需求，重点保证：

1. 邮件、账单、账单交易和消费记录全链路可追溯。
2. 银行解析器可独立扩展、测试、灰度和回滚。
3. 项目预算与月度分类预算采用一致、可复核的核算口径。
4. 组织级数据隔离、角色权限和个人消费隐私可靠。
5. 自动入账和自动分类具有置信度、解释、撤销与审计机制。
6. 单机自部署简单，同时保留横向扩展能力。

## 2. 总体架构

采用模块化单体后端、独立前端和独立异步任务进程。首版不拆微服务，以降低部署及分布式一致性成本。

```text
浏览器
  │
  ▼
Next.js Web
  │ REST / JSON
  ▼
FastAPI API ─────────────── PostgreSQL
  │                              ▲
  ├── Redis / 任务队列            │
  ▼                              │
Celery Worker ── IMAP/SSL ── QQ 邮箱
  │
  ├── 机构识别器
  ├── 银行账单解析器
  ├── 账单核对器
  └── 分类及项目推荐引擎
```

### 2.1 技术选型

| 层次 | 建议技术 | 用途 |
|---|---|---|
| 前端 | Next.js、React、TypeScript | 页面、交互、服务端渲染和类型安全 |
| UI | Tailwind CSS + 可访问组件库 | 统一视觉和交互基础 |
| 数据请求 | TanStack Query | 服务端状态、缓存及失效控制 |
| 表单 | React Hook Form + Zod | 表单状态和前端校验 |
| 图表 | ECharts | 预算与实际、趋势和构成图 |
| 后端 | Python、FastAPI | REST API 和 OpenAPI |
| ORM | SQLAlchemy 2.x | 数据访问及事务 |
| 迁移 | Alembic | 数据库版本管理 |
| 校验 | Pydantic 2.x | 请求、响应和配置校验 |
| 数据库 | PostgreSQL | 业务数据、审计和查询 |
| 队列 | Celery + Redis | 邮件同步、解析和批量任务 |
| 邮件 | Python IMAP 客户端，经 TLS | QQ 邮箱读取 |
| 测试 | pytest、Playwright、Vitest | 后端、端到端和前端测试 |
| 部署 | Docker Compose + 反向代理 | 自部署和统一入口 |

Redis 仅保存任务队列、短期锁和限流状态，不作为业务事实来源。

## 3. 代码组织

建议单仓库：

```text
buget/
├── frontend/                 # Next.js
├── backend/
│   ├── app/
│   │   ├── api/              # 路由和接口 DTO
│   │   ├── auth/             # 登录、会话和权限
│   │   ├── organizations/    # 组织、成员和邀请
│   │   ├── mail/             # 邮箱连接和同步
│   │   ├── statements/       # 账单、账单交易和核对
│   │   ├── transactions/     # 消费事实及特殊交易
│   │   ├── categorization/   # 分类、标签和规则
│   │   ├── budgets/          # 项目预算和月度预算
│   │   ├── execution/        # 预算执行查询
│   │   ├── audit/            # 审计写入和查询
│   │   ├── parsers/          # 解析器协议、注册表和实现
│   │   ├── tasks/            # Celery 任务
│   │   └── shared/           # 配置、数据库、加密和通用类型
│   ├── migrations/
│   └── tests/
├── deploy/                   # Compose、代理和部署说明
└── docs/                     # ADR、接口与运维文档
```

模块只能通过公开服务接口协作，禁止路由层跨模块直接拼装数据库逻辑。

## 4. 领域边界

### 4.1 身份与组织

负责用户、组织、成员关系、邀请、角色和会话。组织是所有业务数据的隔离边界。

### 4.2 邮箱接入

负责 QQ 邮箱授权、连接检测、同步游标、邮件元数据和原始内容的短期处理。

### 4.3 账单处理

负责机构识别、解析器执行、账单、账单交易、差异核对和重新解析。

### 4.4 消费管理

负责业务消费、退款、特殊交易、承担主体、软删除及手工调整。

### 4.5 分类与规则

负责单层消费分类、多选标签、商户标准化、可解释规则及规则命中记录。

### 4.6 预算

负责项目预算、月度预算规则、单月覆盖、预算调整和项目归属规则。

### 4.7 预算执行

只读地组合预算和消费事实，提供预算—实际—差异、趋势、提醒和下钻查询，不直接修改预算或消费。

### 4.8 审计

提供追加式审计日志。普通业务模块只能写入，不能更新或删除历史审计事件。

## 5. 数据模型

所有主要业务表包含 `id`、`organization_id`、`created_at`、`updated_at`。ID 建议使用 UUIDv7；时间使用 UTC 的 `timestamptz`；金额使用 `numeric(19,4)`，API 中以十进制字符串传输。

### 5.1 身份与组织

#### users

- `id`
- `email`，全局唯一，规范化后存储
- `password_hash`
- `status`
- `last_login_at`

#### organizations

- `id`
- `name`
- `default_currency`
- `timezone`
- `default_expense_owner_type`
- `settings_json`

#### memberships

- `organization_id`
- `user_id`
- `role`：`admin`、`member`；预留 `budget_owner`
- `status`
- `joined_at`、`removed_at`
- 唯一约束：`organization_id + user_id`

#### invitations

- `organization_id`
- `email`
- `role`
- `token_hash`
- `expires_at`
- `accepted_at`、`revoked_at`
- `invited_by`

邀请令牌只存摘要，不保存明文。

### 5.2 邮箱和金融账户

#### mailbox_connections

- `organization_id`
- `owner_user_id`
- `email_address`
- `provider`：首版为 `qq`
- `encrypted_credentials`
- `sync_enabled`
- `sync_interval_minutes`
- `initial_sync_days`
- `last_sync_at`、`next_sync_at`
- `sync_cursor`
- `status`、`last_error_code`

#### financial_accounts

- `organization_id`
- `owner_user_id`，共有账户可为空
- `ownership_type`：`personal`、`shared`
- `institution_code`
- `display_name`
- `masked_number`、`last_four`
- `statement_day`、`payment_due_day`
- `currency`
- `status`

### 5.3 邮件、账单和交易

#### mail_messages

- `mailbox_connection_id`
- `provider_message_id`
- `internet_message_id`
- `sender`、`subject`、`received_at`
- `content_fingerprint`
- `institution_code`
- `processing_status`
- `raw_retention_until`
- 唯一约束：`mailbox_connection_id + provider_message_id`

完整正文只在解析所需的短期窗口内加密保存或内存处理；长期保存必要摘要、结构化结果和内容指纹。

#### parser_executions

- `mail_message_id`
- `parser_id`、`parser_version`
- `started_at`、`finished_at`
- `status`
- `confidence`
- `diagnostics_json`，必须脱敏
- `result_hash`

#### statements

- `financial_account_id`
- `mail_message_id`
- `period_start`、`period_end`
- `statement_date`、`due_date`
- `total_due`、`minimum_due`、`currency`
- `reconciliation_status`
- `detail_total`、`difference_amount`
- 唯一约束建议：`financial_account_id + period_end + statement_date`

#### statement_transactions

- `statement_id`
- `source_line_key`
- `transaction_at`、`posted_at`
- `raw_description`、`normalized_merchant`
- `amount`、`currency`
- `transaction_type`
- `installment_current`、`installment_total`
- `future_committed_amount`
- `parse_confidence`
- `processing_status`
- 唯一约束：`statement_id + source_line_key`

#### transactions

- `organization_id`
- `statement_transaction_id`，手工数据可为空
- `financial_account_id`
- `transaction_at`、`posted_at`
- `merchant_name`、`description`
- `amount`、`currency`
- `transaction_type`
- `category_id`
- `budget_project_id`，可为空
- `expense_owner_type`：`organization`、`member`
- `expense_owner_user_id`，公共支出为空
- `status`：`pending`、`confirmed`、`ignored`、`duplicate`
- `source`：`email`、`manual`
- `deleted_at`、`deleted_by`
- `version`，用于乐观锁

金额采用正值并通过交易类型决定加减方向，避免同一字段混用正负数。消费和手续费增加支出，退款减少支出，还款、转账、预授权不进入支出。

### 5.4 分类、标签和自动规则

#### categories

- `organization_id`
- `name`
- `color`、`icon`、`description`
- `is_system`
- `status`
- 唯一约束：`organization_id + normalized_name`

#### tags / transaction_tags

标签与消费为多对多关系。标签停用不删除历史关联。

#### categorization_rules

- `organization_id`
- `name`
- `conditions_json`
- `target_category_id`
- `priority`
- `specificity_score`
- `source`：`manual`、`learned`、`system`
- `status`
- `hit_count`、`last_hit_at`
- `created_from_transaction_id`

#### rule_hits

记录规则、消费、匹配理由、评分、执行结果和时间，用于解释、撤销及重新分类。

### 5.5 预算

#### budget_projects

- `organization_id`
- `name`、`description`
- `amount`、`currency`
- `planned_start_date`、`planned_end_date`，可为空
- `owner_user_id`
- `status`：`draft`、`active`、`completed`、`archived`
- `version`

#### project_assignment_rules

结构与分类规则相似，目标为单个预算项目。自动归入项目使用比自动分类更高的置信度阈值。

#### monthly_budget_rules

- `organization_id`
- `category_id`
- `base_amount`、`currency`
- `effective_from_month`
- `effective_to_month`，可为空
- `rollover_policy`：首版固定 `none`
- `status`
- 同一分类的有效区间不得冲突

#### monthly_budget_overrides

- `monthly_budget_rule_id`
- `year_month`
- `amount`
- `reason`
- 唯一约束：`monthly_budget_rule_id + year_month`

#### budget_adjustments

- `organization_id`
- `budget_type`：`project`、`monthly_rule`、`monthly_override`
- `budget_reference_id`
- `before_amount`、`change_amount`、`after_amount`
- `reason`
- `changed_by`、`changed_at`
- 只追加，不更新和删除

### 5.6 审计

#### audit_logs

- `organization_id`
- `actor_user_id`，系统任务可为空
- `actor_type`：`user`、`system`、`parser`
- `action`
- `entity_type`、`entity_id`
- `before_json`、`after_json`，只保存必要且脱敏的字段
- `request_id`、`ip_hash`
- `created_at`

数据库账号层面撤销应用对审计表的 `UPDATE` 和 `DELETE` 权限；写入通过专用数据库函数或受限仓储完成。

## 6. 权限设计

权限检查分三层：

1. 会话层：用户是否已认证、账号是否有效。
2. 组织层：用户是否为当前组织的有效成员。
3. 资源层：角色、账户授权、承担主体和资源所有权是否允许当前操作。

### 6.1 权限矩阵

| 操作 | 管理员 | 普通成员 | 预算负责人（预留） |
|---|---:|---:|---:|
| 查看公共消费 | 是 | 是 | 是 |
| 查看自己的个人消费 | 是 | 是 | 是 |
| 查看他人个人消费明细 | 是 | 否 | 否 |
| 整理获授权消费 | 是 | 是 | 仅负责范围 |
| 管理邮箱和账户 | 是 | 否 | 否 |
| 管理分类、标签及规则 | 是 | 否 | 否 |
| 修改预算金额 | 是 | 否 | 仅负责项目 |
| 邀请和移除成员 | 是 | 否 | 否 |
| 恢复软删除数据 | 是 | 否 | 否 |
| 删除审计记录 | 否 | 否 | 否 |

所有仓储查询必须显式包含 `organization_id`。资源 ID 查询不得先全局读取再进行权限判断。

## 7. 认证与会话

- 密码使用 Argon2id 哈希。
- 浏览器使用 `Secure`、`HttpOnly`、`SameSite=Lax` Cookie 保存短期会话标识。
- 使用旋转刷新会话，服务端保存刷新令牌摘要和撤销状态。
- 修改密码、成员移除或账号停用后撤销相关会话。
- 登录、邀请接受和敏感操作执行速率限制。
- 生产环境只允许 HTTPS。
- 跨站请求采用 SameSite Cookie、来源检查和 CSRF 令牌组合防护。

## 8. QQ 邮箱同步设计

### 8.1 连接

用户输入 QQ 邮箱地址和独立授权凭据。后端立即测试 TLS 连接和最小读取能力；凭据使用应用主密钥派生的密钥加密后保存。

### 8.2 同步流程

```text
调度器创建同步任务
  → 获取邮箱级分布式锁
  → 使用同步游标查询新邮件
  → 先读取信封信息并筛选候选账单
  → 保存邮件元数据和内容指纹
  → 为候选邮件创建解析任务
  → 更新游标及同步结果
```

- 同一个邮箱同时只允许一个同步任务。
- 任务以 `mailbox_connection_id + provider_message_id` 作为幂等键。
- 同步游标只在本批元数据落库成功后推进。
- 网络错误采用指数退避；认证失败不无限重试，连接状态改为需要用户处理。
- 首次同步范围和频率由组织配置，服务端设置安全上下限。

## 9. 解析器架构

### 9.1 解析器协议

每个解析器实现：

- `can_handle(message) -> detection_score`
- `parse(message) -> ParsedStatement`
- `validate(parsed) -> ValidationResult`
- `parser_id` 和语义化 `version`

输出使用统一结构，不允许解析器直接写业务表。

### 9.2 注册与选择

解析器在注册表中按机构和版本登记。机构识别器先生成候选列表，再调用得分最高且超过阈值的解析器。相近得分或未达到阈值时进入待处理。

### 9.3 安全边界

- HTML 邮件只作为不可信输入处理，禁止执行脚本或加载远程资源。
- 附件限制类型和大小，解析在受限工作进程中完成。
- 日志和诊断信息必须移除邮箱授权、完整卡号和正文敏感内容。
- 解析器不得访问其他组织的数据。

### 9.4 版本与重放

解析结果保存解析器版本及结果哈希。重新解析不会覆盖旧执行记录，而是新增执行；只有经过核对的新结果才能替代当前结构化结果，并产生审计事件。

## 10. 自动确认、分类和项目推荐

### 10.1 决策管线

```text
解析置信度
  + 必填字段校验
  + 账单核对结果
  + 重复检测
  + 解析器观察状态
  = 自动确认决策
```

新解析器处于观察模式时不自动确认。阈值存储在组织设置或系统配置中，不硬编码。

### 10.2 规则匹配

规则条件使用受控 JSON DSL，只支持白名单字段和操作符，例如商户精确匹配、标准化名称包含、账户、来源机构和金额区间。禁止执行用户代码或任意正则表达式。

排序顺序：显式优先级 → 具体程度 → 最近人工确认时间 → 规则 ID。每次命中写入 `rule_hits` 并保存解释。

### 10.3 规则学习与撤销

用户修改分类或项目归属时，前端展示建议规则及影响范围，用户确认后才创建。撤销规则只阻止未来命中；历史重新分类作为独立批量任务预览变更数量后执行，并逐条审计。

## 11. 账单核对

核对器以银行账单结构为准执行：

1. 计算参与账单合计的明细金额。
2. 区分消费、退款、手续费、利息、还款和调整项。
3. 将计算结果与账单汇总字段比较。
4. 使用币种允许的最小单位作为默认容差，不使用浮点容差。
5. 产生已核对或存在差异状态，以及结构化差异原因。

存在差异不一定阻止所有交易入账，但默认禁止整张账单自动确认；经独立校验的单笔交易是否可确认由后续真实账单观察决定。

## 12. 预算核算

### 12.1 年度 Plan 编制与快捷分配

- `PlanItem.total_amount` 保存年度项目总额。前端“每月金额”是录入方式而非独立字段：提交前计算 `total_amount = monthly_amount × 12`，并生成月份 1—12、金额均为 `monthly_amount` 的 `MonthlyAllocation`。
- `POST /api/v1/plans/{plan_id}/items` 接受计划项字段及可选 `allocations` 数组，在同一数据库事务内创建 `PlanItem` 和 `MonthlyAllocation`，避免计划项已创建但月份安排失败的中间状态。
- 后端校验月份范围为 1—12、同一请求中的月份不可重复、金额不得为负，且月份安排合计不得超过 `PlanItem.total_amount`。校验失败返回 `422`，整笔创建回滚。
- 月份编辑通过 `PUT /api/v1/plan-items/{item_id}/allocations` 全量替换或更新当前安排，并执行相同的合计上限校验。
- 单月“全部”操作由前端将其他月份清空，并把 `PlanItem.total_amount` 写入目标月份；提交后仅保留目标月份的非空安排。
- “平均分配到所有月”以分为最小计算单位：先取 `floor(total_cents / 12)`，再把余数逐分分配给前面的月份，保证 12 个月合计严格等于项目总额，禁止使用二进制浮点结果直接作为提交金额。
- Plan 图表从 `AnnualPlan.items[].allocations` 派生，不新增持久化汇总字段。一级组没有子项时读取自身月份安排；有子项时只汇总直接叶子子项的月份安排，避免父子重复。
- 月份柱状图的数据为每个月跨一级组的安排金额合计，并追加第 13 个“未安排”数据列；分组饼图使用每个一级组的 `effectiveBudgetTotal`，与月份安排状态无关；年历视图按月份遍历安排聚合结果，并在底部长卡片展示未分配项目。
- 每组 `unallocated = max(effectiveBudgetTotal - scheduledTotal, 0)`。一级项有手工总额时 `effectiveBudgetTotal` 使用该总额，否则使用子项总额合计。“未安排”柱按组堆叠 `unallocated`；1—12 月与未安排柱合计、饼图全部扇区合计、年历月份卡片与未分配长卡片合计都应等于有效年度项目总额。
- 有项目总额但月份安排为零时，柱状图展示“未安排”柱，饼图正常展示年度组占比，年历月份格保持空状态且底部长卡片展示全部项目。前端通过纯派生计算重绘，不另设图表缓存或写接口。

### 12.2 统一支出口径

参与实际支出的条件：

- 状态为 `confirmed`
- 未软删除
- 类型为消费、手续费或利息时增加支出
- 类型为退款时减少支出
- 还款、转账、预授权和撤销不参与

### 12.3 项目预算

按 `budget_project_id` 汇总全部符合条件的消费，不按计划日期裁剪。项目实际、差异和使用率在查询时计算；未入账分期作为未来承诺金额单独聚合。

### 12.4 月度预算

根据组织时区将 `transaction_at` 归属到自然月，再按 `category_id` 匹配有效规则和单月覆盖。没有预算规则但存在消费时返回“未设预算”。

### 12.5 避免重复

项目和月度预算是不同分析视角。组织总支出始终从 `transactions` 事实表按记录汇总，绝不对两种预算执行结果求和。

### 12.6 计算策略

MVP 使用数据库实时聚合并配合必要索引，不提前维护容易失真的余额字段。数据量增长后可增加按月物化汇总表，但事实表始终是最终依据。

## 13. API 设计

基础路径为 `/api/v1`。使用资源式 REST、统一错误结构和游标或页码分页。

### 13.1 主要资源

- `/auth/*`：登录、登出、刷新和密码管理
- `/organizations/*`：组织、成员、邀请和权限
- `/mailboxes/*`：邮箱连接、测试、同步和状态
- `/accounts/*`：金融账户及授权
- `/mail-messages/*`：邮件处理结果
- `/statements/*`：账单、核对和差异
- `/transactions/*`：消费、批量编辑、删除和恢复
- `/categories/*`、`/tags/*`：分类和标签
- `/categorization-rules/*`：分类规则、命中和撤销
- `/budget-projects/*`：项目预算、归属规则和调整
- `/monthly-budgets/*`：月度规则、覆盖和调整
- `/budget-execution/*`：总览、月度执行、项目执行和异常
- `/plans/*`：年度 Plan、计划项创建及年度读取
- `/plan-items/{item_id}`：计划项修改、删除与月份安排
- `/audit-logs/*`：受权限保护的审计查询

### 13.2 并发控制

可编辑资源返回 `version`。更新请求必须携带当前版本；版本冲突返回 `409 Conflict`，防止多人编辑静默覆盖。

### 13.3 错误结构

```json
{
  "error": {
    "code": "BUDGET_VERSION_CONFLICT",
    "message": "预算已被其他成员修改",
    "details": {},
    "request_id": "..."
  }
}
```

## 14. 前端信息架构

主导航固定为：

1. 预算
2. 消费
3. 预算执行

设置入口包含邮箱、金融账户、组织成员、分类标签和自动规则。

### 14.1 预算

- 项目预算列表及详情
- 月度预算设置
- 预算调整历史
- 新增计划项的预算金额使用“年度总额 / 每月金额”二选一控件；每月金额模式实时预览乘以 12 后的年度总额。
- 安排月份弹窗的每个月输入框旁提供“全部”按钮；顶部或底部提供“平均分配到所有月”按钮，并持续展示月份合计与项目总额。
- Plan 编制页在汇总指标下展示月份柱状图、一级组占比饼图和 12 个月年历。年历桌面端每行 4 个月、中等宽度每行 3 个月、窄屏每行 1 个月；每个月份格的项目卡片展示一级组颜色、名称和金额，月头展示当月合计。
- 页面级工具栏只承载年份切换和年度 Plan 创建；“新增计划项”放在计划项表格标题区并作为该区域主按钮，“查看执行看板”在同一区域作为次级入口。窄屏下两个操作纵向排列，新增按钮保持视觉主级。
- 年历组件通过 `onCreateAtMonth(month)` 和 `onEditAtMonth(itemId, month)` 把月份上下文交回 Plan 页面。上下文创建时提交 `total_amount`，并附带唯一一条 `{month, amount: total_amount}` 的月份安排；上下文编辑复用月份安排弹窗，高亮并聚焦来源月份。
- 年历卡片绑定叶子 `PlanItem.id`。一级组有子项时按子项分别渲染“父项 / 子项”卡片；无子项时卡片绑定一级项自身。点击项目卡片必须停止月份格的点击冒泡，避免同时触发创建。
- 年历条目派生 `isRecurring` 与 `isAllInMonth`：12 个自然月均存在正数安排时为重复项目；仅有一个正数月份且该月份金额与 `PlanItem.total_amount` 相等时为单月全部项目。排序键依次为单月全部优先、非重复优先、当月金额降序。
- 每个月先从非重复项目中取前 4 条渲染完整卡片；剩余非重复项目与全部重复项目渲染只含名称的小标签。月份容器使用固定高度，内容区独立纵向滚动，避免单月项目数量改变全年日历网格高度。
- 图表颜色由一级计划组索引统一映射到共享调色板，并随派生的 `GroupSchedule.color` 传递给柱状图、饼图、图例和年历卡片。月份及“未安排”柱均按组生成堆叠区段，区段高度占当前柱高的比例为 `groupAmount / columnTotal`，整根柱高按 `columnTotal / maxColumnTotal` 缩放。
- 年历下方的未分配长卡片按叶子项派生 `remaining = max(item.total_amount - sum(item.allocations), 0)`，仅渲染正数条目；可编辑条目携带 `itemId` 并复用月份安排回调。父项手工总额与子项总额合计之间的正差额另建无 `itemId` 的 `children` 类型展示项，只提示“待拆分到子项”。

### 14.2 消费

- 待确认
- 消费明细
- 账单及核对差异
- 分类、标签和规则

### 14.3 预算执行

首页优先回答：本月花费、即将/已经超支、待处理事项。详细趋势和构成放入下钻页面。

所有金额同时展示币种；超支不能只依赖颜色表达，必须配合文字和图标以满足可访问性。

### 14.4 语言与主题偏好

- 工作区根组件维护 `language: zh-CN | ja-JP` 与 `theme: light | dark | system`。偏好分别写入 `localStorage` 的 `yusuan-language` 和 `yusuan-theme`，不得进入组织 API 或服务端业务模型。
- 主题解析结果写入 `document.documentElement.dataset.theme`；`system` 模式订阅 `prefers-color-scheme: dark`，系统变化时重新解析。页面同时设置 `color-scheme`，使原生表单控件匹配主题。
- 全局颜色由语义 CSS 变量提供，深色主题覆盖纸张、表面、正文、次要文字、边框、强调色和阴影。仍使用固定深色背景的图表区域须提供主题专用前景覆盖，确保卡片及图表标签可读。
- 交互控件不得直接把 `--ink`/`--white` 同时当作文字色和反相表面色。按钮使用成对令牌：`--control-primary-bg/fg`、`--control-secondary-bg/fg`、`--control-danger-bg/fg`；主题分别定义整对颜色，组件只消费语义令牌。当前导航的 active 规则必须高于通用 hover 规则，避免悬停覆盖选中态。
- 按钮视觉回归同时覆盖浅色与深色主题，并以浏览器计算样式校验普通字号文字对比度不低于 WCAG AA 的 4.5:1；至少覆盖当前导航、主按钮、计划表次按钮与危险按钮。
- 色阶采用“纸张墨色”约束：浅色 `--ink`/主控件表面使用炭绿灰而非近黑，深色 `--ink`/主控件表面使用鼠尾草灰而非近白；强调色文字统一通过 `--on-accent` 提供暖米色。禁止组件重新写入 `#000`、`#fff`、`black` 或 `white` 作为主题内容色。
- Plan 表格的父子层级不使用独立的高亮灰色面板。`.child-row` 由 `--paper-deep` 与透明色混合形成轻微层级差，并以 `--green`/`--line` 混合的左侧竖线表达归属；行内操作默认透明，仅 hover 时使用次操作或危险操作语义色，减少深色页面中的按钮色块噪声。
- 未分配项目卡片使用 `--control-secondary-bg/fg` 成对着色；hover 背景由次操作与主操作背景混合生成，并同步切换为 `--control-primary-fg`。深色主题不得再通过全局选择器把未分配项目文字固定为浅色主题专用深色。
- 子项排序使用原生 HTML Drag and Drop，仅拖动 `.drag-handle`；拖动状态保存 `{ id, parentId }`。子项行 drop 表示插入该位置，一级项目行 drop 表示追加到组末尾。前端先乐观更新 `parent_id` 与 `sort_order`，再调用 `PUT /plans/{plan_id}/items/reorder`。
- 排序接口接收一至两个受影响组及各组完整的子项 ID 有序列表；校验父项同属当前 Plan、ID 全局唯一、请求 ID 并集与受影响组当前子项并集完全一致，并校验每个目标父项预算容量。在单事务内更新 `parent_id`、连续 `sort_order`、各项版本和 `plan_item.reorder` 审计记录；任一校验失败则整体回滚。
- 拖动期间在 `window` 监听 `dragover`，以视口高度 16%（限制在 80—140px）作为上下边缘热区；滚动速度按指针到边缘的距离从 4px/frame 线性提高到 20px/frame，并由 `requestAnimationFrame` 连续执行。指针离开热区、`drop`、`dragend` 或 effect cleanup 时取消动画帧，禁止残留滚动。
- 语言切换更新 `<html lang>`、侧栏和设置页文案。业务页面后续接入统一字典时复用同一 `language` 状态；当前 MVP 不在组件内部持久化第二份语言状态。
- 首次客户端挂载后读取偏好，读取完成前不覆盖本地值；事件监听在组件卸载时清理。设置变更即时生效，无需重新加载页面。

## 15. 异步任务

| 任务 | 幂等键 | 重试策略 |
|---|---|---|
| 邮箱同步 | 邮箱 + 同步批次/游标 | 网络错误指数退避 |
| 邮件解析 | 邮件 + 解析器版本 | 确定性解析错误不自动重试 |
| 账单核对 | 账单 + 数据版本 | 数据变化后重新执行 |
| 自动分类 | 消费 + 规则集版本 | 有限重试 |
| 历史重新分类 | 规则操作 ID | 可恢复批处理 |
| 预算提醒 | 组织 + 预算对象 + 状态版本 | 状态去重 |

任务状态写入数据库，Redis 消息丢失后可由补偿扫描恢复。

## 16. 安全设计

- 邮箱授权凭据使用 AES-256-GCM 等认证加密，主密钥通过部署环境注入。
- 数据库、Redis 和备份不包含明文密码或邮箱授权凭据。
- API 响应不返回邮件完整正文、凭据或完整卡号。
- 所有列表和详情接口执行组织与资源权限检查。
- 上传或邮件附件限制大小、类型、解压层级和处理时间。
- 内容安全策略禁止邮件 HTML 触发外部资源。
- 敏感配置启动时校验，禁止在生产环境使用默认密钥。
- 备份必须加密，并记录恢复演练流程。

## 17. 可观测性

- 每个 HTTP 请求和异步任务拥有 `request_id`/`task_id`。
- 记录同步耗时、候选邮件数量、解析成功率、核对差异率、自动确认率和规则命中率。
- 日志结构化输出，但不得记录邮件正文和敏感字段。
- 健康检查分为进程存活、数据库、Redis 和任务队列状态。
- 管理界面展示最近同步、失败任务和需要用户处理的问题。

## 18. 测试策略

### 18.1 单元测试

- 金额及退款核算
- 项目预算和月度预算
- 跨月、时区边界和单月覆盖
- 特殊交易及分期
- 规则优先级和冲突
- 权限矩阵

### 18.2 解析器契约测试

每个解析器必须提供脱敏固定样例和预期结构化结果，覆盖正常账单、格式变化、缺失字段、重复明细、退款、分期和差异账单。

样例文件不得包含真实姓名、邮箱、完整卡号、地址或授权信息。

### 18.3 集成测试

- 邮件幂等同步和游标推进
- 解析到消费的完整事务
- 账单重新解析与审计
- 组织隔离和个人消费可见性
- 软删除及恢复
- 多人并发版本冲突

### 18.4 端到端测试

覆盖邀请加入、连接模拟邮箱、处理待确认、调整分类、创建两类预算、查看超支和下钻明细。

## 19. 部署设计

Docker Compose 至少包含：

- `web`：Next.js
- `api`：FastAPI
- `worker`：Celery Worker
- `scheduler`：Celery Beat
- `postgres`
- `redis`
- `proxy`：TLS 终止和同源路由

持久化卷只用于 PostgreSQL、必要备份及受控临时文件。升级流程为：备份 → 执行数据库迁移 → 更新 API/Worker → 更新前端 → 健康检查。

首次启动通过一次性引导流程创建首个组织和管理员，不提供公开注册入口。

## 20. 实施阶段建议

### 阶段 1：业务骨架

组织、认证、权限、分类、标签、手工消费、两类预算和预算执行。先用手工数据验证核心模型。

### 阶段 2：账户与账单链路

金融账户、邮箱连接、同步、邮件、账单、账单交易和核对，先使用测试邮箱或脱敏样例。

### 阶段 3：自动化

首批真实解析器、自动确认、分类规则、项目推荐、观察模式和规则解释。

### 阶段 4：家庭协作与加固

邀请、个人消费隐私、并发控制、审计查询、备份恢复和安全加固。

每个阶段都必须能够独立演示和通过自动化测试，避免先完成全部后端再一次性连接前端。

## 21. 技术验证项

1. 在真实 QQ 邮箱测试 IMAP 授权、文件夹结构、搜索能力、限流和同步游标策略。
2. 连接邮箱后识别首批银行，收集脱敏样例并确定附件类型。
3. 通过观察模式统计解析、分类和项目推荐效果，再确定自动确认阈值。
4. 验证账单总额与明细合计在不同银行中的口径及容差。
5. 评估个人消费汇总对其他成员展示时的隐私泄露风险，例如仅一笔消费导致金额可推断。

## 22. 技术设计确认门槛

进入编码前需确认：

1. 是否接受模块化单体、Next.js + FastAPI + PostgreSQL + Redis/Celery 的总体架构。
2. 是否接受组织级数据隔离和本文权限矩阵。
3. 是否接受实时聚合预算结果、后续再引入物化汇总的策略。
4. 是否接受完整邮件正文默认不长期保存的隐私策略。
5. 是否接受按四个阶段交付，并先用手工数据验证预算核心。

本文确认前不开始编码。
