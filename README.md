# 予算

按组织管理年度预算与实际消费，重建需求见 [REQUIREMENTS.md](REQUIREMENTS.md)，模块边界见 [TECHNICAL_DESIGN.md](TECHNICAL_DESIGN.md)。

## 当前开发进度

已建立五模块目录，实现账号注册登录、组织创建切换、管理员逐成员消费权限，以及独立的手工消费新增、列表、修改、软删除和恢复 API。消费不要求有预算、金融账户或用途，日期默认组织时区的今天。

预算模块现已支持年度预算创建、两层项目、父子金额约束、月份安排与快捷分配、排序及跨组移动、软删除草稿项目、复制和定档。空金额或零金额阻止定档；定档后普通修改被拒绝，管理员可确认并填写原因，对已有项目字段、金额及月份安排例外更正，保留完整审计。

分发、分析、前端、邀请邮件、邮箱同步、招商银行解析和 AI 尚未实现。定档后的结构调整与消费迁移将在分发模块建立关联后实现，当前不提供这类入口。当前增量尚非完整 MVP。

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

## 本地运行

需要 Python 3.12+，在 `backend` 目录执行：

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -e ".[dev]"
Copy-Item .env.example .env
.\.venv\Scripts\python -m app.migrate
.\.venv\Scripts\python -m uvicorn app.main:app --reload
```

默认使用本地 SQLite；通过 `DATABASE_URL` 配置 PostgreSQL。生产环境必须启用 HTTPS 和 `SECURE_COOKIES=true`。交互接口文档位于 `/docs`。

此前已初始化数据库时，再运行 `python -m app.migrate` 创建新增预算表，不会删除现有账号或消费表。

测试：在 `backend` 执行 `python -m pytest -q -p no:cacheprovider`。
