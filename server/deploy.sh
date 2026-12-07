#!/usr/bin/env bash
# Runs one commit's image on the plant server: deploy.sh <full commit hash>
# The plant's IT runs it by hand (nothing outside the plant calls in). Going back is the same command with
# the previous hash, which this script prints. It never builds anything: it only pulls the image GitHub
# built and tested, and it never touches the data folder except to take a backup first.
set -euo pipefail
cd /srv/parts-ledger
compose=(docker compose -f compose.prod.yml)

tag="${1:-}"
if [[ ! "$tag" =~ ^[0-9a-f]{40}$ ]]; then
    echo "usage: deploy.sh <full 40-character commit hash>" >&2
    exit 2
fi
previous="$(sed -n 's/^PARTS_LEDGER_TAG=//p' .env)"

if [ -n "$("${compose[@]}" ps --status running --quiet parts-ledger)" ]; then
    "${compose[@]}" exec -T parts-ledger python app.py --backup /data/backups --keep 30
fi

echo "Deploying $tag"
sed -i "s/^PARTS_LEDGER_TAG=.*/PARTS_LEDGER_TAG=$tag/" .env
"${compose[@]}" pull --quiet parts-ledger
# --wait returns only when the new container reports healthy, and fails if it does not.
"${compose[@]}" up -d --wait parts-ledger
"${compose[@]}" ps --format '{{.Service}}  {{.Image}}  {{.Status}}' parts-ledger
echo "Previous version: $previous (to go back: deploy.sh $previous)"
