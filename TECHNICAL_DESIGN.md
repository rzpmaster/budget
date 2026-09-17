# 个人预算管理系统技术设计文档

版本：v0.1（技术评审稿）  
状态：已确认  
关联需求：[REQUIREMENTS.md](./REQUIREMENTS.md) v0.7  
更新日期：2026-09-17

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

### 12.1 统一支出口径

参与实际支出的条件：

- 状态为 `confirmed`
- 未软删除
- 类型为消费、手续费或利息时增加支出
- 类型为退款时减少支出
- 还款、转账、预授权和撤销不参与

### 12.2 项目预算

按 `budget_project_id` 汇总全部符合条件的消费，不按计划日期裁剪。项目实际、差异和使用率在查询时计算；未入账分期作为未来承诺金额单独聚合。

### 12.3 月度预算

根据组织时区将 `transaction_at` 归属到自然月，再按 `category_id` 匹配有效规则和单月覆盖。没有预算规则但存在消费时返回“未设预算”。

### 12.4 避免重复

项目和月度预算是不同分析视角。组织总支出始终从 `transactions` 事实表按记录汇总，绝不对两种预算执行结果求和。

### 12.5 计算策略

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

### 14.2 消费

- 待确认
- 消费明细
- 账单及核对差异
- 分类、标签和规则

### 14.3 预算执行

首页优先回答：本月花费、即将/已经超支、待处理事项。详细趋势和构成放入下钻页面。

所有金额同时展示币种；超支不能只依赖颜色表达，必须配合文字和图标以满足可访问性。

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
