# 予算

按组织管理年度预算与实际消费，重建需求见 [REQUIREMENTS.md](REQUIREMENTS.md)，模块边界见 [TECHNICAL_DESIGN.md](TECHNICAL_DESIGN.md)。

## 当前开发进度

已建立五模块目录，首个增量实现账号注册登录、组织创建切换、管理员逐成员消费权限，以及独立的手工消费新增、列表、修改、软删除和恢复 API。消费不要求有预算、金融账户或用途，日期默认组织时区的今天。

预算编制定档、分发、分析、前端、邀请邮件、邮箱同步、招商银行解析和 AI 尚未实现，不能将当前增量视为完整 MVP。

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

测试：在 `backend` 执行 `python -m pytest -q -p no:cacheprovider`。
