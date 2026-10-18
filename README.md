# 予算

予算是一个面向组织的年度预算与消费管理系统。它将预算编制、日常消费、预算归属和年度执行分析放在同一套工作流中，帮助团队或家庭了解资金实际流向，并在超支前发现问题。

## 核心能力

- 多组织、成员与管理员权限管理
- 年度预算、两级项目、月度分配、定档和管理员例外更正
- 手工消费记录、消费编辑、软删除与恢复
- 消费归入预算项目、标记预算外支出或保留未归类状态
- 年度和月度执行分析，包含预算使用率、超支提示与明细下钻
- QQ 邮箱 IMAP 账单拉取、招商银行账单解析、退款审核与自动记账
- 中文和英文界面，支持亮色、暗色和跟随系统主题

## 架构

```mermaid
flowchart LR
    Browser[浏览器] --> Web[Next.js 前端]
    Web -->|/api/v1| API[FastAPI API]
    API --> DB[(SQLite 数据卷)]
    API --> Mail[QQ IMAP]
```

前端只对外提供 HTTP 服务，并在 Docker 网络中把 `/api/v1` 请求转发给 API。数据库保存在 Docker 命名卷中，容器重建不会丢失业务数据。

## Docker 部署

### 1. 准备环境变量

复制模板：

```sh
cp .env.docker.example .env.docker
```

编辑 `.env.docker`：

- `ALLOWED_ORIGINS`：填写实际访问地址，例如 `["https://budget.example.com"]`。
- `MAILBOX_ENCRYPTION_KEY`：填写一个固定 Fernet 密钥，用于加密已保存的 QQ 邮箱授权码。
- `APP_PORT`：前端映射到主机的端口，默认 `3000`。

可用下列命令生成密钥：

```sh
docker run --rm python:3.12-slim python -c "import base64, os; print(base64.urlsafe_b64encode(os.urandom(32)).decode())"
```

请妥善保存该密钥。更换或丢失它会导致已保存的邮箱授权码无法解密，需要重新配置邮箱。

### 2. 构建并启动

```sh
docker compose --env-file .env.docker up -d --build
```

首次启动时，API 会自动创建或升级数据库表。通过以下命令确认服务状态：

```sh
docker compose --env-file .env.docker ps
docker compose --env-file .env.docker logs -f
```

应用默认监听 `http://服务器地址:3000`。生产环境请使用 Nginx、Caddy 或云负载均衡器为该端口配置 HTTPS 反向代理；登录 Cookie 已启用 `Secure` 属性，必须通过 HTTPS 使用。

### 3. 更新与备份

更新镜像时再次运行：

```sh
docker compose --env-file .env.docker up -d --build
```

业务数据位于 `budget-data` 命名卷。备份时同时保存该卷和 `.env.docker` 中的 `MAILBOX_ENCRYPTION_KEY`；恢复数据时必须使用原密钥。

## 文档

- [开发与运行指南](docs/DEVELOPMENT_GUIDE.md)：开发进度、接口说明、本地运行和测试方式
- [需求文档](docs/REQUIREMENTS.md)：产品范围与业务规则
- [技术设计](docs/TECHNICAL_DESIGN.md)：模块边界和实现设计
