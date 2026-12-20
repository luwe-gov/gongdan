# 在 Amazon EC2 上部署 IT 服务台

本文档说明如何在普通 Amazon EC2 Linux 实例上使用 Docker Compose 部署应用。通用部署步骤见 [DEPLOYMENT.md](DEPLOYMENT.md)，本文补充 AWS 实例、网络、TLS、持久化和运维相关配置。

部署组件包括：

- Ubuntu Server 24.04 LTS 或 Amazon Linux 2023
- Docker Engine 和 Docker Compose
- 弹性 IP 或稳定的 DNS 记录
- 主机上的反向代理提供 HTTPS
- 使用 EC2 数据盘保存 MySQL 和 Redis 的命名卷

不要向公网开放 MySQL 或 Redis 端口。应用的 Web 容器只在 EC2 主机上绑定 `127.0.0.1:8080`。

## 1. 创建实例

使用普通 EC2 实例，不使用 AWS 容器托管服务。初次部署可选择 `t3.small` 或同等级实例；如果并发用户较多，或者需要处理邮件和导入任务，建议使用 `t3.medium`。

数据盘至少配置 30 GB gp3。操作系统可选择 Ubuntu Server 24.04 LTS 或 Amazon Linux 2023。

创建安全组，并配置以下入站规则：

| 端口 | 来源 | 用途 |
|---|---|---|
| 22 | 限定的管理员 IP 或可信 VPN | 仅用于 SSH |
| 80 | `0.0.0.0/0`；使用 IPv6 时也可配置 `::/0` | HTTP 证书验证和跳转 |
| 443 | `0.0.0.0/0`；使用 IPv6 时也可配置 `::/0` | 公网 HTTPS |

不要开放 3306、6379、8000 或 8080 入站规则。继续操作前，应配置弹性 IP 或稳定的 DNS 主机名，并为公网主机名创建 DNS `A` 记录以及可选的 `AAAA` 记录，确认记录已解析到实例。

## 2. 安装 Docker

在 Ubuntu 24.04 上使用以下命令：

```sh
sudo apt-get update
sudo apt-get install -y ca-certificates curl openssl git
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
sudo chmod a+r /etc/apt/keyrings/docker.asc

printf 'deb [arch=%s signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu noble stable\n' "$(dpkg --print-architecture)" | \
  sudo tee /etc/apt/sources.list.d/docker.list >/dev/null

sudo apt-get update
sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
sudo systemctl enable --now docker
sudo usermod -aG docker "$USER"
```

退出并重新登录终端，然后验证安装：

```sh
docker version
docker compose version
```

Amazon Linux 2023 使用以下命令：

```sh
sudo dnf install -y docker git openssl
sudo systemctl enable --now docker
sudo usermod -aG docker "$USER"
sudo mkdir -p /usr/libexec/docker/cli-plugins
sudo curl -SL https://github.com/docker/compose/releases/latest/download/docker-compose-linux-x86_64 \
  -o /usr/libexec/docker/cli-plugins/docker-compose
sudo chmod +x /usr/libexec/docker/cli-plugins/docker-compose
```

退出并重新登录终端，然后执行 `docker compose version` 验证。确认实例可以访问 Docker Hub、Debian 或 Amazon 软件包仓库、PyPI 和 npm。

## 3. 复制部署文件

在 EC2 实例上克隆或复制仓库。`compose.server.yaml`、`backend/` 和 `frontend/` 必须放在同一目录结构中。

```sh
cd ~
git clone <repository-url> gongdan
cd gongdan/site
```

如果无法使用 Git，可以通过 `scp` 或组织批准的部署流水线复制仓库，然后进入 `gongdan/site`。

## 4. 配置密钥

在 `site` 目录中创建独立的密钥配置：

```sh
if [ ! -f .env.server ]; then
  (
    set -eu
    umask 077
    django_key=$(openssl rand -hex 32)
    db_password=$(openssl rand -hex 32)
    mysql_root_password=$(openssl rand -hex 32)
    printf 'WEB_PORT=8080\nDJANGO_SECRET_KEY=%s\nDB_PASSWORD=%s\nMYSQL_ROOT_PASSWORD=%s\nPASSWORD_RESET_BASE_URL=https://ticketdesk.example.com\n' \
      "$django_key" "$db_password" "$mysql_root_password" > .env.server
  )
fi
chmod 600 .env.server
```

将 `https://ticketdesk.example.com` 替换为最终使用的公网 HTTPS 主机名。请把该文件存入组织批准的密钥库，并妥善保管备份，不要提交到 Git。修改 `DJANGO_SECRET_KEY` 会使现有登录令牌失效；如果之后修改数据库密码，需要同时更新 MySQL 和 `.env.server`。

可选的 SMTP 和 IMAP 配置见 [DEPLOYMENT.md](DEPLOYMENT.md)。在邮件配置经过验证前，请保持邮件变量为空。

在当前 Shell 中定义 `dc` 命令：

```sh
dc() { docker compose --env-file .env.server -f compose.server.yaml "$@"; }
```

## 5. 构建并启动

```sh
dc config --quiet
dc pull db redis
dc build --pull api web
dc up -d --wait --wait-timeout 180
dc ps
```

验证主机回环地址上的服务：

```sh
curl -fsS http://127.0.0.1:8080/api/v1/health
dc exec api python manage.py showmigrations workdesk
dc exec worker celery -A workdesk.celery inspect ping
```

健康检查响应应包含 `"database":"ok"`。Worker 应处于运行状态，Redis 和 MySQL 应处于健康状态。

## 6. 配置 HTTPS

应用只监听主机回环地址的 8080 端口，因此不能直接从 EC2 安全组访问。在 Ubuntu 上安装 Nginx 和 Certbot：

```sh
sudo apt-get install -y nginx certbot python3-certbot-nginx
sudo systemctl enable --now nginx
```

创建 `/etc/nginx/sites-available/gongdan`：

```nginx
server {
    listen 80;
    listen [::]:80;
    server_name ticketdesk.example.com;

    location / {
        proxy_pass http://127.0.0.1:8080;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-Host $host;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        client_max_body_size 16m;
    }
}
```

替换为实际主机名，启用站点并测试 Nginx，然后申请证书：

```sh
sudo ln -s /etc/nginx/sites-available/gongdan /etc/nginx/sites-enabled/gongdan
sudo nginx -t
sudo certbot --nginx -d ticketdesk.example.com
sudo systemctl reload nginx
```

访问 `https://ticketdesk.example.com/`。浏览器应显示有效证书，健康检查接口应可通过 `/api/v1/health` 访问。

使用 Certbot 安装的定时任务或 systemd 定时任务自动续期证书。Amazon Linux 2023 实例也可以改用组织批准的 Nginx、Caddy、Traefik 或其他主机级代理方案。

## 7. 创建初始账号

按照 [DEPLOYMENT.md](DEPLOYMENT.md) 第 4 节中的 Shell 命令创建账号和门店。每个账号使用不同且不少于 14 位的密码，只创建部署实际需要的账号。

通过 HTTPS 验证完整流程：

1. 使用服务台账号登录。
2. 为门店创建工单。
3. 将工单指派给工程师。
4. 使用该工程师账号登录、接单并完成工单。
5. 使用管理员账号登录，检查设置和审计历史。

## 8. 备份和 EC2 数据保护

EC2 部署将 MySQL 和 Redis 数据保存在 Docker 命名卷中。首要运维要求是创建受限且可恢复的 MySQL 备份：

```sh
cd ~/gongdan/site
(
  umask 077
  dc exec -T db sh -c 'MYSQL_PWD="$MYSQL_PASSWORD" mysqldump --single-transaction --no-tablespaces -u "$MYSQL_USER" "$MYSQL_DATABASE"' \
    > "gongdan-$(date +%Y%m%d-%H%M%S).sql"
)
```

备份包含账号、工单、附件和原始邮件。备份应保存在实例之外，并限制访问。本部署中的附件不是独立磁盘文件，而是保存在数据库备份中。

若需要实例级恢复，可以按照组织批准的计划为数据卷创建 EBS 快照。创建快照前，应停止写入或停止应用栈，使备份点保持一致：

```sh
dc stop
```

无论实例处于停止状态还是正在运行，都可以通过 EBS 快照恢复 Docker 卷和 `.env.server`；但 SQL 转储仍然是与应用状态一致的主要恢复格式，应定期测试恢复。

除非明确要销毁数据库，否则不要执行 `dc down --volumes`。

## 9. 更新版本

更新前，应先创建 MySQL 转储；如果变更流程要求，也应创建实例快照：

```sh
cd ~/gongdan/site
git pull --ff-only
dc build --pull api web
dc up -d --wait --wait-timeout 180
dc restart web
curl -fsS --retry 5 --retry-connrefused http://127.0.0.1:8080/api/v1/health
```

修改邮件、SMTP、密码或数据卷前，请先阅读 [DEPLOYMENT.md](DEPLOYMENT.md)。更新时应保留现有 Compose 项目名和命名卷。

## 10. 监控和运维

常用检查命令：

```sh
cd ~/gongdan/site
dc ps
dc logs --tail=100 db redis api worker web
curl -fsS https://ticketdesk.example.com/api/v1/health
sudo systemctl status nginx docker --no-pager
df -h
docker system df
```

可使用以下指标作为运维基线：

- API 的数据库状态为 `ok`。
- `worker` 正在运行，并能响应 Celery `inspect ping`。
- MySQL 和 Redis 处于健康状态。
- HTTPS 证书续期成功。
- 根磁盘使用量保持在组织规定阈值以下。
- SQL 转储和配置备份至少保存在两个恢复位置中。

AWS 环控可启用 CloudWatch Agent 或组织批准的监控集成，监控 CPU、内存、磁盘使用量、Docker 容器健康、证书到期时间和应用健康状态。安全组及操作系统访问日志应按照组织策略保留。

## 11. EC2 故障排查

**无法从外部访问 8080 端口：**这是预期行为。Web 容器只发布到主机回环地址，应通过 Nginx 使用 HTTPS 访问，并确认安全组已开放 80 和 443 端口。

**Certbot 报告 DNS 或验证失败：**确认 DNS 记录指向 EC2 公网地址，安全组已开放 80 和 443 端口，并检查是否存在旧的 A 记录、代理或 CDN 干扰验证。

**Docker 构建在软件包或 npm 步骤失败：**检查 DNS、NAT 网关或公网出口、软件包仓库、Docker Hub、PyPI 和 npm 仓库的访问权限。

**API 健康检查失败：**运行 `dc logs api db`，确认 `.env.server` 中的密钥和数据库凭据有效。不要在共享日志中公开密钥或密码。

**Worker 不轮询邮件：**检查 `dc logs worker`、邮箱凭据、允许发送者配置、`MAIL_ACTOR` 和实例到 IMAP/TLS 的网络访问。

**实例重启后服务未恢复：**Docker 服务配置为 `restart: unless-stopped`，并应设置为开机启动。实例恢复后运行 `dc ps` 检查容器状态。

**EC2 公网 IP 发生变化：**更新 DNS；如果已配置 HTTPS，则重新申请或重新配置证书。只要公网主机名不变，通常无需修改 Nginx 和 Docker 配置。
