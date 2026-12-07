#!/usr/bin/env bash
# Nightly backup on the plant server, from the deploy user's crontab:
#   30 2 * * * /srv/parts-ledger/backup.sh >> /srv/parts-ledger/backup.log 2>&1
# It copies the ledger with SQLite's online backup (safe while people work), plus workspace.json and the
# catalogue, into data/backups/<date-time>/ and keeps the newest BACKUP_KEEP folders (default 30).
# Taking data/backups off this server is the plant's own backup system's job: client data stays in the plant.
set -euo pipefail
cd /srv/parts-ledger

keep="${BACKUP_KEEP:-30}"
case "$keep" in '' | *[!0-9]*) echo "backup: BACKUP_KEEP must be a number" >&2; exit 2 ;; esac
echo "backup: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
docker compose -f compose.prod.yml exec -T parts-ledger python app.py --backup /data/backups --keep "$keep"
