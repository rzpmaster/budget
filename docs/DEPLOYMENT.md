# Budget 部署与 Nginx 配置

| 你的环境 | 从哪里开始 |
| --- | --- |
| 已有 Docker 版 Nginx，或希望只对外开放 80、443 | [部署 Budget 到共享网络](#edge)，再选[已有网关](#existing-nginx)或[新建网关](#new-nginx) |
| Nginx 直接安装在服务器上 | [启动仓库根目录的 Compose](../README.md#host-compose)，再配[宿主机 Nginx](#host) |
| 已有实例，只想升级 | [备份和更新](#update) |

以下示例使用 Linux、Docker Compose 和域名 `budget.example.com`。将域名解析到服务器，开放 TCP 80、443，并准备覆盖该域名的证书链 `fullchain.pem` 和私钥 `privkey.pem`。请在所有示例中替换域名。登录 Cookie 启用了 `Secure`，浏览器应通过 HTTPS 访问。

在服务器上使用有权运行 Docker 和写入部署目录的账号。首次获取仓库后，下面的「仓库根目录」指包含 `README.md`、`backend/` 和 `docs/` 的目录。

```sh
git clone https://github.com/rzpmaster/budget.git budget-src
cd budget-src
```

## 请求如何到达后端

```text
浏览器 ──HTTPS──> Nginx ──HTTP──> web:3000 (Next.js)
                                    ├─ /             → 页面
                                    └─ /api/v1/*     → http://api:8000/api/v1/*
```

Nginx 把完整路径交给前端。[前端请求代码](../frontend/src/shared/api.ts)使用同域的 `/api/v1`，由 [Next.js](../frontend/next.config.ts) 转发。发布镜像的 [构建流程](../.github/workflows/ci.yml) 和[源码构建配置](../docker-compose.source.yaml) 都把 `BACKEND_URL` 设为 `http://api:8000`。如果要改这个地址，需要重新构建前端镜像。

共享网关方案中的 `web` 同时加入两个网络：

- `edge` 让 Nginx 通过别名 `budget-web:3000` 访问前端。别名在共享网络中应当唯一。
- `budget_default` 让 `web` 通过服务名 `api:8000` 访问后端。Compose 自动创建这个网络，API 只连接它。给 `web` 添加 `edge` 时要保留 `default: {}`。

<a id="edge"></a>
## 一、部署 Budget 到共享网络

这套[独立 Compose 模板](examples/budget/docker-compose.yaml)使用发布镜像、宿主机目录和手动更新。以下命令用于**新实例**，在仓库根目录开始。示例把应用部署到 `/opt/budget`，把新网关放在 `/opt/nginx`。已有实例请沿用原目录。

### 1. 准备目录和网络

```sh
docker compose version
docker network inspect edge >/dev/null 2>&1 || docker network create edge
install -d -m 700 /opt/budget /opt/budget/data /opt/budget/config
cp -n docs/examples/budget/docker-compose.yaml /opt/budget/
cp -n backend/app/distribution/default_rules.json /opt/budget/config/
```

模板使用 `external: true` 引用已存在的 `edge` 网络。如果已有 Nginx 管理这个网络，直接沿用它。只在首次安装时复制规则文件，空的宿主机目录会遮住镜像内的 `/config/default_rules.json`。

### 2. 设置环境变量

在 `/opt/budget/.env` 写入以下三项，文件权限设为 `600`。用下面的命令生成密钥，替换占位文本。

```sh
openssl rand -base64 32 | tr '+/' '-_'
```

```dotenv
IMAGE_TAG=latest
ALLOWED_ORIGINS='["https://budget.example.com"]'
MAILBOX_ENCRYPTION_KEY=替换为上一步的完整输出
```

- `IMAGE_TAG` 同时用于前后端。指定已发布的完整提交 SHA 可以固定版本。
- `ALLOWED_ORIGINS` 填浏览器使用的来源，含协议和非标准端口，不含路径或结尾斜线。若域名不同，登录或写入可能被拒绝。
- `MAILBOX_ENCRYPTION_KEY` 只生成一次。迁移或恢复时使用原密钥，否则无法解密已保存的邮箱授权码。

### 3. 启动服务

Budget 的两个 GHCR 镜像均为公开镜像，无需登录。

```sh
cd /opt/budget
chmod 600 .env
docker compose config --quiet
docker compose pull
docker compose up -d
docker compose ps
```

API 在启动时创建或升级 SQLite 数据库。等 `api` 和 `web` 都显示 `healthy` 后，再配置 Nginx。这里没有发布主机端口，直接访问服务器的 3000 端口无法检查这套部署。

<a id="existing-nginx"></a>
## 二、接入已有 Docker 网关

已有网关和新建网关二选一。先用 `docker network inspect edge` 确认 Nginx 和 Budget 的 `web` 都在该网络中。若网关尚未加入，把 `edge` 加到 Nginx 服务的现有 `networks` 列表，在顶层声明 `networks: {edge: {external: true}}`，然后在网关目录执行 `docker compose up -d`。

### 已有多站点 maps.conf

如果网关已有 `$frontend_proxy` 和 `$backend_proxy`，且后端默认使用 `$frontend_proxy`，只需在前端映射中增加一行：

```nginx
budget.example.com  http://budget-web:3000;
```

完整结构如下。保留原有站点条目，合并到现有的 `map` 块中。以下指令放在 `http` 上下文，例如 `/etc/nginx/conf.d/maps.conf`。同一上下文只声明一次 `resolver`。

```nginx
resolver 127.0.0.11 valid=10s ipv6=off;

map $host $frontend_proxy {
    hostnames;
    default "";
    budget.example.com  http://budget-web:3000;
}

map $host $backend_proxy {
    hostnames;
    default $frontend_proxy;
    # 需要独立后端的其他站点在这里保留自己的映射
}
```

在现有 HTTPS `server` 中确认 `server_name` 和证书覆盖新域名。`location /api/` 使用 `proxy_pass $backend_proxy;`，`location /` 使用 `proxy_pass $frontend_proxy;`。两者都保留原请求路径，见 [edge.conf](examples/nginx/conf.d/edge.conf)。

如果现有网关要求未配置后端的其他域名对 `/api/` 返回 404，保留原有的 `default "";`，仅在后端映射中也添加 Budget 的同一条前端地址。全局修改默认值会影响所有站点。

### 只有一个 Budget 站点

可以直接使用下方[宿主机示例](#host)的两个 `server` 块，证书路径改成容器内的路径。在 HTTPS 的 `server` 中声明 `resolver 127.0.0.11 valid=10s ipv6=off;`，将原来的 `location /` 整块换成：

```nginx
location / {
    set $budget_web http://budget-web:3000;
    proxy_pass $budget_web;
    proxy_http_version 1.1;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
}
```

使用变量和 Docker 内置 DNS，可在容器重建、IP 变化后重新解析 `budget-web`。完成修改后执行[检查与重载](#verify)。

<a id="new-nginx"></a>
## 三、新建 Docker 网关

仓库提供 [Nginx Compose](examples/nginx/docker-compose.yml)、[maps.conf](examples/nginx/conf.d/maps.conf) 和 [edge.conf](examples/nginx/conf.d/edge.conf)。确保 80 和 443 端口空闲，将下面的 `domain` 改成实际域名，在仓库根目录执行：

```sh
install -d -m 700 /opt/nginx
cp -r docs/examples/nginx/. /opt/nginx/
cd /opt/nginx
domain=budget.example.com
sed -i "s/budget\.example\.com/${domain}/g" conf.d/maps.conf conf.d/edge.conf
install -d -m 700 "ssl/$domain"
```

把证书链和私钥放到 `/opt/nginx/ssl/实际域名/` 下，文件名分别为 `fullchain.pem`、`privkey.pem`。模板把整个 `ssl/` 目录只读挂载到容器的 `/etc/nginx/ssl/`。如果证书是符号链接，确保链接目标也可在容器内读取。

```sh
docker compose run --rm --no-deps nginx nginx -t
docker compose up -d
```

<a id="host"></a>
## 四、宿主机 Nginx

使用[仓库根目录的启动步骤](../README.md#host-compose)，在 `.env.docker` 中设置 `APP_PORT=127.0.0.1:3000`。宿主机通过回环地址访问前端，无需 `edge` 网络或 Docker DNS。

把以下配置保存到 Nginx 的 `http` 块已包含的目录，例如 `/etc/nginx/conf.d/budget.conf`。替换域名和证书路径，若修改了主机端口，同步调整 `proxy_pass`。

```nginx
server {
    listen 80;
    server_name budget.example.com;
    return 301 https://$host$request_uri;
}

server {
    listen 443 ssl;
    server_name budget.example.com;
    ssl_certificate     /etc/nginx/ssl/budget.example.com/fullchain.pem;
    ssl_certificate_key /etc/nginx/ssl/budget.example.com/privkey.pem;

    location / {
        proxy_pass http://127.0.0.1:3000;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

<a id="verify"></a>
## 五、检查与重载

修改配置或续签证书后，语法检查通过再重载。Docker 网关按实际容器名替换 `edge-nginx`：

```sh
docker exec edge-nginx nginx -t && docker exec edge-nginx nginx -s reload
```

宿主机 Nginx 使用：

```sh
sudo nginx -t && sudo nginx -s reload
```

用实际域名检查页面和 API：

```sh
curl -fsS -o /dev/null -w '首页 HTTP %{http_code}\n' https://budget.example.com/
curl -fsS https://budget.example.com/api/v1/health
```

预期首页返回 HTTP 200，健康接口返回 `{"status":"ok"}`。后者同时经过 Nginx、Next.js 和 FastAPI。最后在浏览器登录并刷新页面，确认仍处于登录状态。

| 现象 | 优先检查 |
| --- | --- |
| 首页 502 | Docker 网关用 `docker network inspect edge` 确认两个容器都在，检查别名和 3000 端口。宿主机网关用 `curl http://127.0.0.1:3000/api/v1/health` 检查端口映射。 |
| 首页正常，API 返回 404 | 检查 `$backend_proxy` 是否为空，是否有其他 `location /api/` 截获请求。保留 `/api/v1/` 前缀，使用 `proxy_pass $backend_proxy;`。 |
| 前端正常，健康接口返回 5xx | 检查 `web` 和 `api` 是否共享项目网络、后端服务名是否为 `api`，以及 `docker compose logs --tail=100 api web` 中的报错。 |
| API 启动失败 | 检查 `data/` 是否可写、`config/default_rules.json` 是否存在且有效，以及邮箱密钥格式。 |
| 登录后无法保持会话或写入被拒绝 | 核对 HTTPS、`Host`、`X-Forwarded-Proto` 和 `ALLOWED_ORIGINS`。修改环境文件后重新执行对应的 `up -d`。 |

<a id="update"></a>
## 六、备份和更新

**共享网关模板**使用绑定目录。进入部署目录，先备份数据库、规则、密钥和部署配置。以下命令会短暂停止 API，确保 SQLite 数据库与 WAL 文件一起备份。请把生成的归档另存到安全位置。

```sh
cd /opt/budget
umask 077
docker compose stop api
tar -czf "../budget-$(date +%Y%m%d-%H%M%S).tar.gz" data config .env docker-compose.yaml
docker compose start api
```

确认备份成功后，使用 `latest` 或在 `.env` 中将 `IMAGE_TAG` 改成目标版本的完整 SHA，再执行：

```sh
docker compose pull api web
docker compose up -d
docker compose ps
```

如果旧部署包含 `pull_policy: never`，先用 `docker pull ghcr.io/rzpmaster/budget-api:目标标签` 和 `docker pull ghcr.io/rzpmaster/budget-web:目标标签` 拉取同一版本，或用 `docker load` 导入已准备好的镜像，再执行 `up -d`。保留旧部署的域名配置和原始密钥。共享网关模板默认手动更新，也可按下节启用自助更新。

更新后重复[访问检查](#verify)。需要回退时使用原来的镜像版本。如果数据库已迁移且旧版无法读取，先停止服务，保留当前数据，再一起恢复升级前的数据库、规则和密钥。恢复旧备份会丢失备份之后的写入。

**仓库根目录方案**使用命名卷，按 [README](../README.md#持久化目录与消费归属配置) 备份 `budget-data`、`budget-config` 和 `.env.docker`。上述 `tar` 命令不包含 Docker 命名卷。运行 Compose 命令时加 `--env-file .env.docker`，源码构建还要加 `-f docker-compose.source.yaml`。

<a id="self-update"></a>
## 七、仅允许超级管理员自助更新

首次启用前先手动部署支持超级管理员校验的版本。旧版 API 使用账本管理员权限，不能直接给它配置更新器。自助更新只支持公开的 GHCR 发布镜像和 `IMAGE_TAG=latest`，固定 SHA 或源码构建请手动更新。

1. 登录目标账号，在浏览器打开同域的 `/api/v1/auth/me`，核对邮箱并复制 `id`。这是用户 ID，不是账本 ID。
2. 在 Compose 的 `services.api.environment` 中填写 `SUPER_ADMIN_IDS: "用户ID"`。模板也支持通过环境文件传入 `SUPER_ADMIN_IDS`。多个 ID 用英文逗号分隔，留空则无人可更新。注册账号、创建账本或成为账本管理员均不授予部署权限。
3. 在部署环境文件中设置 `IMAGE_TAG=latest` 和 `UPDATER_TOKEN`（用 `openssl rand -hex 32` 生成），确保已移除旧的 `pull_policy: never`。仅更新器需要挂载 Docker 套接字。不要将它的 8080 端口发布到宿主机或代理到公网。
4. 仓库根目录镜像方案已包含更新器，执行 `docker compose --env-file .env.docker up -d`。共享网关方案将 [docker-compose.updates.yaml](examples/budget/docker-compose.updates.yaml) 复制到部署目录并命名为 `docker-compose.override.yaml`（已有覆盖文件时合并内容），在该目录执行 `docker compose config --quiet` 和 `docker compose up -d`。如有覆盖文件，备份时也一起保存。

重新登录后，进入「偏好设置 → 应用更新」。先点「检查更新」，有新版本再点「立即更新」。服务会短暂重启，前后端版本均匹配后页面自动刷新。检查不会触发部署。若两份镜像还未发布完，请稍后重试。

更新器只处理当前 Compose 项目范围内带启用标签的容器。若更新未确认，执行 `docker compose ps` 和 `docker compose logs --tail=100 updater api web`，检查网络、镜像版本与 Docker API 兼容性。默认 `UPDATER_DOCKER_API_VERSION=1.44`，可根据 `docker version` 调整。变更 Compose 或密钥后要在服务器上重新执行 `up -d`。
