# 予算

面向个人、家庭与小型组织的预算管理系统。

当前实现阶段：阶段 1，包含预算、消费和预算执行的可运行前端，以及 FastAPI 核心 API 骨架。

## 前端

```bash
cd frontend
npm install
npm run dev
```

访问 `http://localhost:3000`。

## 后端

需要 Python 3.12+：

```bash
cd backend
python -m venv .venv
.venv/Scripts/activate
pip install -e ".[dev]"
uvicorn app.main:app --reload
```

默认使用 SQLite 便于本地启动；生产环境通过 `DATABASE_URL` 使用 PostgreSQL。

