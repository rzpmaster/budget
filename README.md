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
    Browser[浏览器] -->|HTTPS| Nginx[Nginx]
    Nginx -->|页面和 API| Web[Next.js web:3000]
    Web -->|/api/v1/*| API[FastAPI api:8000]
    API --> DB[(SQLite)]
    API --> Mail[QQ IMAP]
```

**Nginx 只需代理到前端。** [Next.js 转发规则](frontend/next.config.ts)将 `/api/v1/*` 转到 `http://api:8000/api/v1/*`。这个地址在构建镜像时写入，`api` 是 Compose 服务名。保留 `web` 和 `api` 的共享网络，无需向宿主机发布 8000 端口。

## Docker 部署

先按 Nginx 的运行位置选择方案。完整步骤见 **[Docker 部署与 Nginx 配置](docs/DEPLOYMENT.md)**。

| 场景 | Budget 配置文件 | Nginx 转发目标 | 数据位置 |
| --- | --- | --- | --- |
| [Nginx 运行在 Docker 中](docs/DEPLOYMENT.md#edge) | [独立部署模板](docs/examples/budget/docker-compose.yaml) + `.env` | `http://budget-web:3000` | 部署目录的 `data/` 和 `config/` |
| [宿主机 Nginx](docs/DEPLOYMENT.md#host)，拉取发布镜像 | [docker-compose.yaml](docker-compose.yaml) + `.env.docker` | `http://127.0.0.1:3000` | Docker 命名卷 |
| [宿主机 Nginx](docs/DEPLOYMENT.md#host)，从源码构建 | [docker-compose.source.yaml](docker-compose.source.yaml) + `.env.docker` | `http://127.0.0.1:3000` | Docker 命名卷 |

已有 `edge` 网络和多站点网关时，按[已有网关接入方法](docs/DEPLOYMENT.md#existing-nginx)添加域名即可。更新已有实例时沿用原来的 Compose 文件、项目名、数据挂载和密钥，避免应用连接到空库。

<a id="host-compose"></a>

## 仓库根目录部署（宿主机 Nginx）

以下两种启动方式共用 `.env.docker` 和命名卷，选择其中一种执行。准备好 Docker 和 `docker compose`，在仓库根目录操作。

### 准备环境变量

复制模板：

```sh
cp -n .env.docker.example .env.docker
chmod 600 .env.docker
```

编辑 `.env.docker`：

- `ALLOWED_ORIGINS`：填写浏览器访问的 HTTPS 来源，保留 JSON 双引号，例如 `ALLOWED_ORIGINS='["https://budget.example.com"]'`，末尾不加斜线。
- `MAILBOX_ENCRYPTION_KEY`：填写一个固定 Fernet 密钥，用于加密已保存的 QQ 邮箱授权码。
- `APP_PORT`：默认 `3000`。同机 Nginx 建议填写 `127.0.0.1:3000`，使前端仅监听主机回环地址。
- `UPDATER_TOKEN`：仅仓库根目录的发布镜像方案必填，可用 `openssl rand -hex 32` 生成。

首次部署时用下列命令生成 `MAILBOX_ENCRYPTION_KEY`：

```sh
docker run --rm python:3.12-slim python -c "import base64, os; print(base64.urlsafe_b64encode(os.urandom(32)).decode())"
```

请妥善保存该密钥。更换或丢失它会导致已保存的邮箱授权码无法解密，需要重新配置邮箱。

### 方式一：拉取发布镜像

GitHub Actions 成功发布前后端镜像后即可使用。若镜像为私有包，先执行 `docker login ghcr.io`，使用具有 `read:packages` 权限的令牌。

```sh
docker compose --env-file .env.docker pull
docker compose --env-file .env.docker up -d
docker compose --env-file .env.docker ps
```

更新时重复上述命令。`IMAGE_TAG=latest` 跟随 main 的最新成功构建，也可以填写已发布的完整提交 SHA 固定版本。使用 `latest` 时，组织管理员还可在「偏好设置」中检查并更新。内部更新器通过 Docker 套接字重建带标签的容器，期间服务会短暂重启。请妥善保存 `UPDATER_TOKEN`。详见[镜像发布与更新](docs/GITHUB_DELIVERY.md)。

### 方式二：从源码构建

```sh
docker compose --env-file .env.docker -f docker-compose.source.yaml up -d --build
```

首次启动时，API 会自动创建或升级数据库表。通过以下命令确认服务状态：

```sh
docker compose --env-file .env.docker -f docker-compose.source.yaml ps
docker compose --env-file .env.docker -f docker-compose.source.yaml logs -f
```

更新源码后重新执行上面的 `up -d --build` 命令。源码构建不启用应用内更新。

### 接入 HTTPS

两种方式均启用 `Secure` 登录 Cookie。启动后按[宿主机 Nginx 配置](docs/DEPLOYMENT.md#host)设置 HTTPS，再通过 `https://budget.example.com/api/v1/health` 检查完整链路。正常返回 `{"status":"ok"}`。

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

## 文档

- [Docker 部署与 Nginx 配置](docs/DEPLOYMENT.md)：共享网络、域名映射、证书、更新与故障排查
- [开发与运行指南](docs/DEVELOPMENT_GUIDE.md)：开发进度、接口说明、本地运行和测试方式
- [需求文档](docs/REQUIREMENTS.md)：产品范围与业务规则
- [技术设计](docs/TECHNICAL_DESIGN.md)：模块边界和实现设计
- [GitHub 交付与更新](docs/GITHUB_DELIVERY.md)：CI、分支保护、镜像发布和应用内更新的工作方式
