#!/usr/bin/env bash
# ==============================================================================
# InventoryPro ERP — Central + Per-Tenant MySQL Backup Script
# Schedule via cron: 0 2 * * * /srv/inventorypro/deploy/backup_mysql.sh
# Requires MYSQL_BACKUP_DEFAULTS=/root/.my.cnf with chmod 600.
# ==============================================================================
set -euo pipefail

BACKUP_ROOT="${BACKUP_ROOT:-/var/backups/inventorypro}"
DEFAULTS_FILE="${MYSQL_BACKUP_DEFAULTS:-/root/.my.cnf}"
CENTRAL_DB="${CENTRAL_DB_NAME:-inventorypro_central}"
TENANT_PREFIX="${TENANT_DB_PREFIX:-erp_tenant_}"
RETENTION_DAYS="${RETENTION_DAYS:-30}"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
DEST="${BACKUP_ROOT}/${STAMP}"

mkdir -p "${DEST}"
chmod 700 "${DEST}"

echo "[$(date -u)] Backing up central database: ${CENTRAL_DB}"
mysqldump --defaults-extra-file="${DEFAULTS_FILE}" \
    --single-transaction --routines --triggers "${CENTRAL_DB}" \
    | gzip > "${DEST}/${CENTRAL_DB}.sql.gz"

echo "[$(date -u)] Discovering tenant databases with prefix: ${TENANT_PREFIX}"
TENANT_DBS="$(mysql --defaults-extra-file="${DEFAULTS_FILE}" -N -e \
    "SELECT schema_name FROM information_schema.schemata WHERE schema_name LIKE '${TENANT_PREFIX}%';")"

for DB in ${TENANT_DBS}; do
    echo "[$(date -u)] Backing up tenant DB: ${DB}"
    mysqldump --defaults-extra-file="${DEFAULTS_FILE}" \
        --single-transaction --routines --triggers "${DB}" \
        | gzip > "${DEST}/${DB}.sql.gz"
done

echo "[$(date -u)] Pruning backups older than ${RETENTION_DAYS} days"
find "${BACKUP_ROOT}" -mindepth 1 -maxdepth 1 -type d -mtime "+${RETENTION_DAYS}" -exec rm -rf {} +

echo "[$(date -u)] Backup complete: ${DEST}"
