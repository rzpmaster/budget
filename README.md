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

项目提供两种部署方式：

- 源码构建：服务器从当前工作区构建镜像，适合开发、内网部署或需要自行修改代码的场景。
- 镜像部署：服务器直接拉取 GitHub Actions 在 main 分支发布到 GitHub Container Registry 的镜像，适合生产部署；应用内可以检查并更新容器。

两种方式都使用同一份 `.env.docker` 环境文件，分别用 `budget-data` 和 `budget-config` Docker 命名卷保存数据库和消费归属默认规则。

### 方式一：源码构建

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
docker compose --env-file .env.docker -f docker-compose.source.yaml up -d --build
```

首次启动时，API 会自动创建或升级数据库表。通过以下命令确认服务状态：

```sh
docker compose --env-file .env.docker -f docker-compose.source.yaml ps
docker compose --env-file .env.docker -f docker-compose.source.yaml logs -f
```

应用默认监听 `http://服务器地址:3000`。生产环境请使用 Nginx、Caddy 或云负载均衡器为该端口配置 HTTPS 反向代理；登录 Cookie 已启用 `Secure` 属性，必须通过 HTTPS 使用。

### 3. 更新与备份

更新镜像时再次运行：

```sh
docker compose --env-file .env.docker -f docker-compose.source.yaml up -d --build
```

业务数据位于 `budget-data` 命名卷。备份时同时保存该卷和 `.env.docker` 中的 `MAILBOX_ENCRYPTION_KEY`；恢复数据时必须使用原密钥。

### 持久化目录与消费归属配置

| Docker 命名卷 | 容器路径 | 内容 |
| --- | --- | --- |
| `budget-data` | `/data` | `budget.db` 和 SQLite 的 WAL/SHM 文件 |
| `budget-config` | `/config` | `default_rules.json` 消费归属默认规则 |

实际卷名默认带 Compose 项目前缀。首次创建配置卷时，Docker 自动从镜像复制内置规则；后续重建或升级镜像不会覆盖卷中的文件。API 以只读方式挂载配置卷。

如需直接在宿主机编辑配置，可将 API 的 `budget-config:/config:ro` 挂载替换为以下文件挂载。先把仓库中的 `backend/app/distribution/default_rules.json` 复制到宿主机目标路径，确保它是有效文件：

```yaml
volumes:
  - budget-data:/data
  - ./config/default_rules.json:/config/default_rules.json:ro
```

配置路径由 `DEFAULT_RULES_PATH` 指定。未设置时，本地开发继续读取内置规则。指定文件不存在或格式无效时会报错，请在启动前检查文件。

默认规则只在账本尚无有效商户规则时导入。已有账本在界面中编辑的标签、规则、预算归属均保存在数据库里；修改此文件不会覆盖这些设置。已有账本需要更新规则时，使用界面的规则导入功能。

备份时同时保存两个卷和 `.env.docker`；数据库请使用 SQLite 在线备份工具，或先停止 API 再复制整个 `/data` 目录，避免遗漏 WAL 中的数据。不要运行 `docker compose down -v`，该命令会删除命名卷。

### 方式二：使用发布镜像

此方式要求仓库 main 分支已经由 GitHub Actions 成功构建镜像。首次部署仍先复制并填写 .env.docker，其中还必须填写 UPDATER_TOKEN。可用任意密码管理器生成一个长随机值。

如果 GitHub Container Registry 包是私有的，先使用具有 read:packages 权限的 GitHub token 登录：

    docker login ghcr.io

拉取并启动最新 main 镜像：

    docker compose --env-file .env.docker pull
    docker compose --env-file .env.docker up -d

默认 IMAGE_TAG=latest，始终指向 main 的最新成功构建。需要可复现部署时，将 IMAGE_TAG 改成某次 main 合并提交的完整 SHA；CI 同时发布这个不可变标签。

镜像部署的“偏好设置”页面会显示前端构建版本。组织管理员点击“检查并更新”后，后端会通知内部更新器拉取 latest 并重建 web 和 API 容器。更新期间服务会短暂重启；检测到新的前端构建后，页面会自动刷新。更新器没有对外暴露端口，UPDATER_TOKEN 不能泄露。

## 文档

- [开发与运行指南](docs/DEVELOPMENT_GUIDE.md)：开发进度、接口说明、本地运行和测试方式
- [需求文档](docs/REQUIREMENTS.md)：产品范围与业务规则
- [技术设计](docs/TECHNICAL_DESIGN.md)：模块边界和实现设计
- [GitHub 交付与更新](docs/GITHUB_DELIVERY.md)：CI、分支保护、镜像发布和应用内更新的工作方式
