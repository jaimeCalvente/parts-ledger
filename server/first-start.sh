#!/usr/bin/env bash
# Writes the server's .env, prepares the data folder and starts Parts Ledger for the first time. Run it once,
# as deploy, in /srv/parts-ledger (next to compose.prod.yml):
#   bash first-start.sh ghcr.io/<owner>/parts-ledger <full commit hash> [registry user]
# With a registry user, it asks for a read-only registry token (read:packages) and logs Docker in with it;
# the token is read from the terminal, never printed and never written to .env.
# Parts Ledger holds no keys or passwords, so nothing else secret is created here.
set -euo pipefail
cd /srv/parts-ledger

usage="usage: first-start.sh <image> <full commit hash> [registry user]"
image="${1:?$usage}"
tag="${2:?$usage}"
if [[ ! "$tag" =~ ^[0-9a-f]{40}$ ]]; then
    echo "$usage" >&2
    exit 2
fi
if [ -e .env ]; then
    echo ".env already exists; first-start.sh runs only once. Use deploy.sh to change the version." >&2
    exit 1
fi

if [ -n "${3:-}" ]; then
    read -rsp "Read-only registry token for $3: " token
    echo
    printf '%s' "$token" | docker login "${image%%/*}" --username "$3" --password-stdin
    unset token
fi

umask 077
docker pull --quiet "$image:$tag" >/dev/null
{
    echo "# Written by first-start.sh on $(date -u +%Y-%m-%d). Mode 600: only deploy can read it."
    echo "PARTS_LEDGER_IMAGE=$image"
    echo "PARTS_LEDGER_TAG=$tag"
    echo "PARTS_LEDGER_PUBLISH=127.0.0.1:8112"
    # Fill in the name people use and the proxy's address before the plant's proxy points here.
    echo "PARTS_LEDGER_ALLOWED_HOSTS="
    echo "PARTS_LEDGER_SUBNET=10.231.0.0/24"
    echo "PARTS_LEDGER_TRUSTED_PROXIES=10.231.0.1"
    echo "PARTS_LEDGER_USER_HEADER="
    echo "PARTS_LEDGER_POLL=10"
} > .env
chmod 600 .env

# The data folder belongs to the app's user inside the image (uid 10001). inbox/ and exports/ are also
# writable by group 10001, for the mail rule and the ERP export job. Existing files are never replaced.
mkdir -p data
docker run --rm --user 0 --volume "$PWD/data:/data" "$image:$tag" sh -c '
    set -e
    mkdir -p /data/inbox /data/exports /data/backups
    [ -e /data/workspace.json ] || cp /app/deploy/workspace.industrial.example.json /data/workspace.json
    [ -e /data/catalogue.csv ] || echo "part,description,aliases,units,superseded_by,contract_price" > /data/catalogue.csv
    chown -R 10001:10001 /data
    chmod 750 /data
    chmod 2770 /data/inbox /data/exports'

docker compose -f compose.prod.yml up -d --wait
docker compose -f compose.prod.yml ps --format '{{.Service}}  {{.Status}}'
echo "Next: fill in data/workspace.json and data/catalogue.csv, then restart: docker compose -f compose.prod.yml restart"
