# Deploy the IT service desk on Amazon EC2

For the Chinese version, see [EC2_DEPLOYMENT.zh-CN.md](EC2_DEPLOYMENT.zh-CN.md).

This runbook deploys the application with Docker Compose on a regular Amazon EC2 Linux instance. It follows the server deployment in [DEPLOYMENT.md](DEPLOYMENT.md) and adds AWS-specific setup, networking, TLS, persistence, and operations notes.

The deployment uses:

- Ubuntu Server 24.04 LTS or Amazon Linux 2023
- Docker Engine and Docker Compose
- An Elastic IP or DNS record for a stable public address
- HTTPS with a host-level reverse proxy
- MySQL and Redis volumes on the EC2 data disk

Do not expose MySQL or Redis ports. The application web container binds only to `127.0.0.1:8080` on the EC2 host.

## 1. Launch the instance

Use a regular EC2 instance, not an AWS container service. A `t3.small` or similar instance is suitable for initial use; a `t3.medium` is preferable if there are several concurrent users or mail and import jobs.

Add at least 30 GB of gp3 storage. Choose Ubuntu Server 24.04 LTS or Amazon Linux 2023.

Create or use a security group with these inbound rules:

| Port | Source | Purpose |
|---|---|---|
| 22 | A restricted administrator IP or trusted VPN | SSH only |
| 80 | `0.0.0.0/0` and `::/0` if IPv6 is used | HTTP challenge and redirect |
| 443 | `0.0.0.0/0` and `::/0` if IPv6 is used | Public HTTPS |

Do not add inbound rules for 3306, 6379, 8000, or 8080. Use an Elastic IP or configure a stable DNS hostname before continuing. Create DNS `A` and optional `AAAA` records for the public hostname, and wait until they resolve to the instance.

## 2. Install Docker

For Ubuntu 24.04:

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

Sign out and back in, then verify:

```sh
docker version
docker compose version
```

For Amazon Linux 2023, use:

```sh
sudo dnf install -y docker git openssl
sudo systemctl enable --now docker
sudo usermod -aG docker "$USER"
sudo mkdir -p /usr/libexec/docker/cli-plugins
sudo curl -SL https://github.com/docker/compose/releases/latest/download/docker-compose-linux-x86_64 \
  -o /usr/libexec/docker/cli-plugins/docker-compose
sudo chmod +x /usr/libexec/docker/cli-plugins/docker-compose
```

Sign out and back in, then verify `docker compose version`. Confirm that outbound access to Docker Hub, Debian or Amazon package repositories, PyPI, and npm is allowed.

## 3. Copy the deployment files

Clone or copy the repository on the EC2 instance. The `compose.server.yaml` file and `backend/` and `frontend/` directories must remain together.

```sh
cd ~
git clone <repository-url> gongdan
cd gongdan/site
```

If git access is unavailable, copy the repository with `scp` or an approved deployment pipeline, then enter `gongdan/site`.

## 4. Configure secrets

Create an independent secret configuration in the `site` directory:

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

Replace `https://ticketdesk.example.com` with the final public HTTPS hostname. Keep the file backed up in an approved secrets store. Never commit it to git. Changing `DJANGO_SECRET_KEY` invalidates existing login tokens. If a database password is changed later, update MySQL and `.env.server` together.

Optional SMTP and IMAP variables are described in [DEPLOYMENT.md](DEPLOYMENT.md). Leave mail variables empty until they have been validated.

Define `dc` for the shell:

```sh
dc() { docker compose --env-file .env.server -f compose.server.yaml "$@"; }
```

## 5. Build and start

```sh
dc config --quiet
dc pull db redis
dc build --pull api web
dc up -d --wait --wait-timeout 180
dc ps
```

Verify the loopback endpoint:

```sh
curl -fsS http://127.0.0.1:8080/api/v1/health
dc exec api python manage.py showmigrations workdesk
dc exec worker celery -A workdesk.celery inspect ping
```

The health response should contain `"database":"ok"`. The worker must be running and Redis/MySQL must be healthy.

## 6. Configure HTTPS

The application listens on loopback port 8080, so it is not directly reachable from the EC2 security group. Install Nginx and Certbot on Ubuntu:

```sh
sudo apt-get install -y nginx certbot python3-certbot-nginx
sudo systemctl enable --now nginx
```

Create `/etc/nginx/sites-available/gongdan`:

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

Replace the hostname, enable the site, test Nginx, then request the certificate:

```sh
sudo ln -s /etc/nginx/sites-available/gongdan /etc/nginx/sites-enabled/gongdan
sudo nginx -t
sudo certbot --nginx -d ticketdesk.example.com
sudo systemctl reload nginx
```

Open `https://ticketdesk.example.com/`. The browser should show a valid certificate and the health API should be available under `/api/v1/health`.

Use Certbot's installed timer or systemd timer to renew certificates. A host managed by Amazon Linux 2023 can instead use a supported Nginx/Caddy/Traefik package or a system-level proxy approved by the organization.

## 7. Create initial accounts

Follow the account and store shell command in [DEPLOYMENT.md](DEPLOYMENT.md), section 4. Use unique passwords of at least 14 characters and create only the accounts needed for the deployment.

Verify one flow on HTTPS:

1. Sign in as the service desk account.
2. Create a ticket for the store.
3. Assign the ticket to an engineer.
4. Sign in as that engineer and accept and finish the ticket.
5. Sign in as an administrator and review settings and audit history.

## 8. Backups and EC2 data protection

The EC2 deployment stores MySQL and Redis data in Docker named volumes. The first operational requirement is a restricted, tested MySQL backup:

```sh
cd ~/gongdan/site
(
  umask 077
  dc exec -T db sh -c 'MYSQL_PWD="$MYSQL_PASSWORD" mysqldump --single-transaction --no-tablespaces -u "$MYSQL_USER" "$MYSQL_DATABASE"' \
    > "gongdan-$(date +%Y%m%d-%H%M%S).sql"
)
```

Backups include accounts, tickets, attachments, and original mail. Store off the instance and restrict access. Attachments are not separate objects on disk in this deployment.

For additional instance-level recovery, create EBS snapshots of the volume at a schedule approved by the organization. Before the first snapshot, stop writes or stop the stack to make the backup point consistent:

```sh
dc stop
```

A snapshot of the stopped instance or running EBS volume can recover Docker volumes and `.env.server`, but the SQL dump remains the application-consistent recovery format. Test restores regularly.

Do not use `dc down --volumes` unless the database is intentionally being destroyed.

## 9. Updates

Before updating, take a MySQL dump and an instance snapshot if required by the change process:

```sh
cd ~/gongdan/site
git pull --ff-only
dc build --pull api web
dc up -d --wait --wait-timeout 180
dc restart web
curl -fsS --retry 5 --retry-connrefused http://127.0.0.1:8080/api/v1/health
```

Review [DEPLOYMENT.md](DEPLOYMENT.md) before changing mail, SMTP, passwords, or the data volume. Retain the existing Compose project name and named volumes across updates.

## 10. Monitoring and operations

Useful checks:

```sh
cd ~/gongdan/site
dc ps
dc logs --tail=100 db redis api worker web
curl -fsS https://ticketdesk.example.com/api/v1/health
sudo systemctl status nginx docker --no-pager
df -h
docker system df
```

Use these as an operational baseline:

- The API database status is `ok`.
- `worker` is running and Celery responds to `inspect ping`.
- MySQL and Redis are healthy.
- HTTPS certificate renewal succeeds.
- Root disk usage remains below the organization's threshold.
- At least two restore locations exist for SQL dumps and configuration backups.

For AWS monitoring, enable CloudWatch agent or a supported monitoring integration for CPU, memory, disk usage, Docker/container health, certificate expiry, and application health. Security group and OS access logs should be retained according to policy.

## 11. EC2 troubleshooting

**Port 8080 cannot be reached from outside:** This is intentional. The web container publishes only to the host loopback. Check HTTPS through Nginx and confirm port 80/443 in the security group.

**Certbot reports DNS or challenge failure:** Verify the DNS record points to the EC2 public address and security group ports 80 and 443 are open. Ensure no stale A record or proxy/CDN is intercepting validation.

**Docker build fails on a package or npm step:** Confirm DNS, NAT gateway or public egress, package repositories, Docker Hub, PyPI, and npm registry access.

**The API is unhealthy:** Run `dc logs api db` and confirm `.env.server` contains valid secrets and database credentials. Do not inspect credentials in shared logs.

**The worker does not poll mail:** Check `dc logs worker`, mailbox credentials, allowed sender configuration, `MAIL_ACTOR`, and IMAP/TLS access from the instance.

**The instance restarts:** Docker services use `restart: unless-stopped`, and Docker should start on boot. Verify both and run `dc ps` after the instance is online.

**A new EC2 IP is used:** Update DNS and, if HTTPS is configured, issue or reconfigure the certificate. Nginx and Docker do not need to change if the public hostname remains stable.
