#!/usr/bin/env bash
# Drop and recreate the LOCAL demo database (docker-compose instance only). Destroys demo data only.
set -euo pipefail
cd "$(dirname "$0")/.."
DB="${ODOO_DB:-acctdemo}"
docker compose up -d >/dev/null
docker compose stop odoo >/dev/null
docker compose exec -T db dropdb -U odoo --if-exists --force "$DB"
docker compose start odoo >/dev/null
docker compose exec -T odoo odoo -d "$DB" -i account,purchase,acctauto_guard --without-demo=all --stop-after-init \
  --db_host=db --db_user=odoo --db_password=odoo --log-level=warn
docker compose restart odoo >/dev/null
for i in $(seq 1 30); do curl -fs -o /dev/null http://127.0.0.1:8069/web/login && break; sleep 2; done
echo "fresh database $DB ready"
