# Deploy the IT service desk on a server

[EC2_DEPLOYMENT.md](EC2_DEPLOYMENT.md) is the AWS EC2-specific runbook for Ubuntu 24.04 or Amazon Linux 2023. It covers instance sizing, security groups, Docker installation, HTTPS, backups, updates, and EC2 operations.

[compose.server.yaml](compose.server.yaml) builds the Vue/Nginx frontend and the Django/Gunicorn API on the target server. It pulls MySQL 8 and Redis 7. MySQL data and the Redis job queue each use a named volume. The Celery worker runs scheduled reminders and historical import jobs. The API applies Django migrations at startup. This deployment starts with an empty database and demo seeding disabled.

## 1. Prepare the server

Use a Linux server with a current Docker Engine release, the Docker Compose plugin, OpenSSL, and curl. Your account needs access to Docker. The build needs access to Docker Hub, Debian package mirrors, PyPI, and the npm registry. Check Docker and Compose on the server. [Docker Engine installation](https://docs.docker.com/engine/install/)

```sh
docker version
docker compose version
```

Copy the repository to the server and enter `dind-nginx-test/site`. If you transfer only the deployment files, keep `compose.server.yaml`, `backend/`, and `frontend/` together so Compose can find both Dockerfiles and their source.

## 2. Configure the deployment

Run this once from the `site` directory. The command creates three independent secrets and keeps an existing configuration on subsequent runs. Change `WEB_PORT` if the server already uses port 8080.

```sh
if [ ! -f .env.server ]; then
  (
    set -eu
    umask 077
    django_key=$(openssl rand -hex 32)
    db_password=$(openssl rand -hex 32)
    mysql_root_password=$(openssl rand -hex 32)
    printf 'WEB_PORT=8080\nDJANGO_SECRET_KEY=%s\nDB_PASSWORD=%s\nMYSQL_ROOT_PASSWORD=%s\n' \
      "$django_key" "$db_password" "$mysql_root_password" > .env.server
  )
fi
```

Keep `.env.server` with the deployment and store a restricted backup of it. Changing the Django secret invalidates existing login tokens. Rotate MySQL passwords in MySQL and update this file together. The MySQL image uses its initialization credentials when creating the database on a new volume. [MySQL image configuration](https://hub.docker.com/_/mysql)

## 3. Build and start

Run the following in the same directory. Define the `dc` function again when you open a new shell.

```sh
dc() { docker compose --env-file .env.server -f compose.server.yaml "$@"; }

dc config --quiet
dc pull db redis
dc build --pull api web
dc up -d --wait --wait-timeout 180
dc ps
```

The frontend build runs `npm ci`, TypeScript checks, and Vite. The backend build installs Python dependencies and packages the Django code. Compose starts the API after MySQL is healthy and starts the frontend after the API passes its database health check. The Celery worker starts after Redis and the API are ready. [Compose build](https://docs.docker.com/reference/cli/docker/compose/build/) · [Compose up](https://docs.docker.com/reference/cli/docker/compose/up/)

Verify from the server, using the configured port if you changed it. The API response should include `"database":"ok"`, and `dc ps` should show Nginx, Django, MySQL, and Redis as healthy and the worker running.

```sh
curl -fsS http://127.0.0.1:8080/api/v1/health
dc exec api python manage.py showmigrations workdesk
dc exec worker celery -A workdesk.celery inspect ping
```

## 4. Create the first accounts and store

On a fresh database, run this once in an interactive SSH session. Replace the email addresses, names, and store details first. Enter a different password at each prompt. The service desk, engineer, and warehouse reviewer share a skill group for the store. The administrator can maintain organization and SLA settings and run historical imports. The email addresses are the web login identifiers.

```sh
dc exec api python manage.py shell -c '
from getpass import getpass
from django.contrib.auth.password_validation import MinimumLengthValidator
from django.db import transaction
from workdesk.models import CustomerGroup, SkillGroup, Store, User

accounts = [
    ("desk", "desk@example.com", "Service desk", User.Role.DESK, "A"),
    ("engineer", "engineer@example.com", "Engineer", User.Role.ENGINEER, "A"),
    ("warehouse", "warehouse@example.com", "Warehouse", User.Role.WAREHOUSE, "A"),
    ("admin", "admin@example.com", "Administrator", User.Role.ADMIN, "ANY"),
]
passwords = [getpass(f"Password for {username}: ") for username, *_ in accounts]
validator = MinimumLengthValidator(min_length=14)
for password in passwords:
    validator.validate(password)
if len(set(passwords)) != len(passwords):
    raise SystemExit("Use a different password for every account.")

with transaction.atomic():
    team = SkillGroup.objects.create(name="A-zone support")
    group = CustomerGroup.objects.create(name="A-zone stores", project="A")
    group.skill_groups.add(team)
    Store.objects.create(number="STORE-001", name="First store", group=group, zone="A")
    for (username, email, name, role, zone), password in zip(accounts, passwords):
        user = User.objects.create_user(
            username=username, email=email, first_name=name, role=role, zone=zone, password=password,
        )
        if role != User.Role.ADMIN:
            user.skill_groups.add(team)
'
```

## 5. Open the app from another machine

Compose binds the web port to the server loopback interface. Django and MySQL stay on the Compose network. For individual access, run this from your workstation and open [http://localhost:8080/](http://localhost:8080/). If you changed `WEB_PORT`, update the destination port on the right side of the forwarding argument. [Docker port publishing](https://docs.docker.com/engine/network/port-publishing/)

```sh
ssh -N -L 8080:127.0.0.1:8080 deploy@your-server
```

For shared access, point your domain at the server and route it through an HTTPS reverse proxy on the server. Forward all paths, including `/api/`, to `127.0.0.1:8080`. Use the resulting HTTPS URL in the browser. Ticket creation uses a browser API that requires a secure context. [MDN secure context requirement](https://developer.mozilla.org/en-US/docs/Web/API/Crypto/randomUUID)

Sign in as the service desk, create a ticket for the store, and assign it to the engineer. In a separate browser session, sign in as the engineer, open **待接单**, accept the ticket, and complete it with a solution.

## 6. Enable a mailbox when ready

Mail polling is disabled when `MAIL_IMAP_HOST` is empty. To test without a mailbox, upload `.eml` files from the browser as a service desk user. The [fixture guide](tests/fixtures/README.md) describes the synthetic samples that ship with the repository.

For live ingestion, add the following variables to `.env.server` using a dedicated IMAP-over-TLS mailbox. Set `MAIL_ACTOR` to the username of a service desk or coordination account with access to that mailbox's stores. Configure store aliases and contact addresses under **设置**. Set the allowed senders for your mailbox using comma-separated addresses or `@domain` entries.

```dotenv
MAIL_IMAP_HOST=imap.example.com
MAIL_IMAP_PORT=993
MAIL_IMAP_USER=helpdesk@example.com
MAIL_IMAP_PASSWORD=replace-with-mailbox-password
MAIL_IMAP_FOLDER=INBOX
MAIL_ACTOR=desk
MAIL_ALLOW_SENDERS=@stores.example.com
```

Run `dc up -d --wait` after editing the file, then check `dc logs --tail=50 worker`. The worker polls unread mail every minute. Ask users who can administer the app to validate classification and updated scope with their own samples before enabling a shared mailbox.

Self-service password recovery also needs an SMTP relay. Set `SMTP_HOST`, `SMTP_PORT` (default 587 with STARTTLS), `SMTP_USER`, `SMTP_PASSWORD`, and `SMTP_FROM_EMAIL`. Set `PASSWORD_RESET_BASE_URL` to the app's public HTTPS URL. The administrator can reset a user's password from **设置 → 用户** before SMTP is configured.

## 7. Back up and update

From the same project directory, take a MySQL dump before deploying a new release and keep a copy off-server. In this command the application's database credentials stay inside the database container. The dump includes ticket and account records, so keep access restricted.

```sh
(
  umask 077
  dc exec -T db sh -c 'MYSQL_PWD="$MYSQL_PASSWORD" mysqldump --single-transaction --no-tablespaces -u "$MYSQL_USER" "$MYSQL_DATABASE"' \
    > "gongdan-$(date +%Y%m%d-%H%M%S).sql"
)
```

After transferring the new source, rebuild and start the services with the same Compose project and configuration. Restart the web service to refresh its upstream connection if only the API image changed.

```sh
dc build --pull api web
dc up -d --wait --wait-timeout 180
dc restart web
curl -fsS --retry 5 --retry-connrefused http://127.0.0.1:8080/api/v1/health
```

Use `dc logs --tail=100 db redis api worker web` if startup fails. Use `dc stop` to stop the deployment while retaining the MySQL volume. Retain the volume when replacing containers. The `dc down --volumes` command removes the database volume.

The app stores attachments and original emails in MySQL in this deployment. Keep them in the database backup. The seeded SLA calendars follow the project service hours from the design. The P1–P5 response and resolution limits are sample values. Review them under **设置 → SLA 规则** before using the app for live service commitments.

Before production acceptance, validate IMAP and SMTP with your test accounts, reconcile imported counts and assets against a sanitized legacy export, and run your organization's load and security checks.
