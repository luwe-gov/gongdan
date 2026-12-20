# IT service desk in Docker-in-Docker

For a standalone Linux server, use the [server deployment guide](site/DEPLOYMENT.md).

From this directory, start Docker Desktop and deploy the ticket workspace:

```sh
docker compose up -d --wait
docker compose exec -T dind docker compose -f /site/compose.yaml up -d --build --wait --remove-orphans
```

Open [http://127.0.0.1:8080/](http://127.0.0.1:8080/). The inner Compose stack runs Nginx, Django/DRF, MySQL 8, Redis, and a Celery worker with scheduled jobs. The API applies migrations and seeds demo accounts on first startup. MySQL data persists in the inner `mysql-data` volume.

| Role | Demo login |
| --- | --- |
| Service desk, A zone | `desk@gongdan.test` |
| Engineer, A zone | `engineer@gongdan.test` |
| Service desk, B zone | `desk-b@gongdan.test` |
| Store user, A zone | `SH-001` |
| Warehouse reviewer, A zone | `warehouse` |
| Administrator | `admin` |

The local demo password is `Gongdan-Demo-2026`. Use the service desk account to create and assign a ticket to **陈明 · 工程师**. Sign in as the engineer, open **待接单**, and accept the ticket. You can pause, resume, and finish it with a solution. The detail page shows its audit history.

## Try the synthetic data

The [fixture guide](site/tests/fixtures/README.md) lists fictional email, Excel, and legacy files with their expected results. Upload the mail files from **邮件** and the Excel file from **批量建单**. Use the administrator account for **历史导入**. These uploads go through the same parsing, validation, and database paths used for normal inputs.

To practice equipment replacement, select service **现场更换设备**, enable **更换设备**, and select an installed asset such as `DEMO-OLD-001`. Assign the ticket to the engineer. Use the replacement card to check out a spare such as `DEMO-NEW-001`, register the old and new serial numbers, and record the defective unit's return. Add the four required photos and register the onsite arrival before completion. The warehouse account can approve or reject stock moves separately in **资产 → 出入库与审核**.

## Run acceptance tests in pure Docker

For a regular Docker deployment on EC2, run the Django suite directly in the server API container:

```sh
cd ~/gongdan/site
dc() { docker compose --env-file .env.server -f compose.server.yaml "$@"; }
dc exec -T api python manage.py test workdesk
```

Run the browser and API acceptance scripts only on a disposable EC2 acceptance instance or an isolated stack. They create demo accounts and records and expect the DinD demo credentials. Do not run them against a live service desk database.

On the acceptance instance, seed the demo records in the server stack:

```sh
dc exec -T api sh -c 'DEMO_PASSWORD=Gongdan-Demo-2026 python manage.py seed'
```

Then run Playwright in a container on the EC2 host network. The scripts read `APP_URL` and `DEMO_PASSWORD` from the environment:

```sh
docker run --rm --ipc=host --network host \
  -e APP_URL=http://127.0.0.1:8080 \
  -e DEMO_PASSWORD=Gongdan-Demo-2026 \
  -v "$PWD/tests:/tests:ro" \
  mcr.microsoft.com/playwright:v1.56.1-noble sh -ec \
  'mkdir -p /tmp/e2e && cp -R /tests/. /tmp/e2e/ && npm install --prefix /tmp/e2e --no-audit --no-fund playwright@1.56.1 && node /tmp/e2e/phase-one.cjs && node /tmp/e2e/ticket-flow.cjs'
```

The scripts check the service calendar, ticket and asset workflows, access boundaries, stock audit rollback, synthetic mail intake, bulk and historical import, reports, and concurrent ticket acceptance.

For HTTPS, set `APP_URL=https://ticketdesk.example.com` and ensure the Playwright container resolves and trusts the public certificate. For production-like testing, do not use the fixed demo password; stop the acceptance stack or replace the database volume before the test instance is brought into service.

Useful EC2 stack checks:

```sh
dc ps
dc logs --tail=100 api worker web db redis
curl -fsS http://127.0.0.1:8080/api/v1/health
```
