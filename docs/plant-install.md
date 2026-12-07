# Installing Parts Ledger in a plant

This guide puts the industrial version on a server in a plant. The desk picks up invoices and ERP exports from folders, is backed up every night, and is updated to an exact, tested version with one command. One installation serves one supplier.

The standard way is the agency's deployment flow (`briefs/deployment-flow.md`) in its **client-run** mode: the server belongs to the plant, the plant's IT runs every update, and nothing outside the plant ever connects in. GitHub builds one image per tested commit on `main`; the server only pulls that image by its commit hash and never builds anything. For plants that can only run Windows there is a second way, [without Docker](#windows-without-docker), which sits outside that flow.

```mermaid
flowchart LR
    gh([GitHub release]) -. "image by commit hash" .-> desk
    mail([Mail rule or scanner]) --> inbox[(data/inbox)]
    erp([ERP export job]) --> exports[(data/exports)]
    inbox --> desk[Parts Ledger container]
    exports --> desk
    desk --> ledger[(data/workspace.ledger.sqlite3)]
    people([AP, buyer, planner]) --> proxy[Plant's reverse proxy<br/>TLS and sign-in]
    proxy -->|"127.0.0.1:8112"| desk
    ledger -. nightly .-> backups[(data/backups)]
    classDef actor fill:#e3ecf7,stroke:#3d6599,color:#1d2a3a
    classDef step  fill:#eef1f4,stroke:#6b7a8c,color:#1d2a3a
    classDef store fill:#e6f1ea,stroke:#4f7a5c,color:#1d2a3a
    classDef ext   fill:#efe7f5,stroke:#7a5a92,color:#2b1f33
    class mail,erp,people actor
    class desk step
    class inbox,exports,ledger,backups store
    class gh,proxy ext
```

Solid arrows run every day; dotted ones run on an update or at night.

## Requirements

- A Linux server or VM in the plant (any current distribution), with Docker Engine and the Compose plugin from Docker's own repository, and a `deploy` user in the `docker` group. About 1 GB of disk for the image, plus room for the ledger, processed invoices and 30 nightly backups.
- The plant's reverse proxy (or one installed for this) in front of it, with the plant's TLS certificate. The desk has no logins of its own; the proxy is where people sign in.
- Outbound HTTPS to `ghcr.io` during installation and updates, to pull the image. Nothing needs to reach the server from outside the plant.
- A read-only registry token. The image is private, so the agency hands the plant a token that can only read packages (`read:packages`). The plant's IT types it in once; it is never written into a file of ours.

Docker on Windows Server cannot run this Linux image natively, and Docker Desktop needs a paid licence at a company of a plant's size, so the Docker path assumes Linux.

## Install

On the server, as `deploy`:

1. Create `/srv/parts-ledger` and copy three files from the repository into it: `compose.prod.yml`, `server/first-start.sh` and `server/deploy.sh`, plus `server/backup.sh` for the nightly backup. No other part of the repository goes on the server.
2. Take the full 40-character commit hash of the release to install (from the repository's commit list, after its Release run succeeded) and run:

   ```bash
   cd /srv/parts-ledger
   bash first-start.sh ghcr.io/<owner>/parts-ledger <full commit hash> <github user the token belongs to>
   ```

`first-start.sh` runs once and refuses a second run. It:

1. Asks for the registry token without echoing it and logs Docker in with it. Docker keeps the login in the `deploy` user's `~/.docker/config.json`; the token is never printed or written to `.env`.
2. Pulls exactly that commit's image and writes `.env` with mode 600: the image, the commit, where the desk is published, and the proxy settings left for you to fill in. Parts Ledger holds no keys or passwords, so nothing secret is generated.
3. Creates `data/` with `inbox`, `exports` and `backups`, copies the workspace template to `workspace.json` and writes an empty `catalogue.csv`. Existing files are never replaced. The folder belongs to the image's user (uid 10001); `inbox` and `exports` are also writable by group 10001.
4. Starts the desk and waits until Docker reports it healthy. Until the workspace is filled in, the desk shows the setup error and `/health` reports `"setup_error": true`.

### The mail rule and the ERP export

The mail rule (or scanning service) and the ERP's scheduled export write into `data/inbox` and `data/exports`. Give the account they write as membership in a group with gid 10001, for example:

```bash
sudo groupadd --gid 10001 partsledger
sudo usermod --append --groups partsledger <account that writes the files>
```

If they write over the network, share only those two folders, writable only by those jobs. The desk reads a file once it has not changed for two seconds, so slow writes are safe, and it never needs mail passwords.

### The plant's proxy

The desk is published on `127.0.0.1:8112`. The proxy forwards to it, ends TLS with the plant's certificate and signs people in. In `.env`:

| Setting | What to put there |
|---|---|
| `PARTS_LEDGER_ALLOWED_HOSTS` | The name people type, for example `ledger.plant.example`. Requests for other names are refused. |
| `PARTS_LEDGER_TRUSTED_PROXIES` | Where the proxy connects from. A proxy on this server arrives from the compose network's gateway, `10.231.0.1` (the default). A proxy on another machine arrives from its own address. |
| `PARTS_LEDGER_PUBLISH` | `127.0.0.1:8112` when the proxy runs on this server. If it runs elsewhere, this server's address on the network the proxy uses, for example `10.40.2.15:8112`, and a firewall rule that lets only the proxy reach that port. Never `0.0.0.0`. |
| `PARTS_LEDGER_USER_HEADER` | Optional but recommended: the header in which the proxy names the signed-in person, for example `X-Remote-User`. Every change then needs it, and the history and the accounting posting record that name instead of "clerk". The header is trusted only from the addresses above. |
| `PARTS_LEDGER_SUBNET` | Only if `10.231.0.0/24` is already used on the server or the plant network; then set `PARTS_LEDGER_TRUSTED_PROXIES` to the new range's first address. |

The proxy must set `X-Forwarded-Host` and `X-Forwarded-Proto` (most do by default) and must remove any copy of the user header that a browser sends. Apply changes with:

```bash
docker compose -f compose.prod.yml up -d --wait
```

Every setting is listed in `deploy/env.example` in the repository.

## The data folder

```text
/srv/parts-ledger/
  compose.prod.yml, deploy.sh, first-start.sh, backup.sh
  .env                         settings, mode 600 (no secrets: the registry login is Docker's own)
  data/                        mounted into the container at /data
    workspace.json             the settings for this supplier (you fill it in)
    catalogue.csv              the parts list (you fill it in)
    workspace.ledger.sqlite3   the ledger; created on first start, never edit it by hand
    inbox/                     invoices arrive here (PDF, XRechnung or ZUGFeRD XML)
      processed/               every loaded document, with a timestamp prefix
      rejected/                documents that could not be loaded, each with a .reason.txt
    exports/                   the ERP's purchase-order and goods-receipt exports
    backups/                   one dated folder per night, the newest 30 kept
```

The container's own files are read-only; it can write only to `data/`, and a deploy never touches `data/`.

## Fill in the workspace

`workspace.json` starts from a template with German ERP column names and a placeholder supplier. Edit it in `data/` (as root or a member of group 10001). Before go-live:

1. **Supplier and layout.** Set `supplier` to the seller's name exactly as it appears on its e-invoices, and adjust `layout` so its patterns match the supplier's PDF: the marker line, invoice number, date, PO number, the table rule and the column positions. The demo workspace in `data/industrial/demo.json` and its sample PDFs in `samples/industrial/` show a complete, working example. Drop one real PDF into the inbox and adjust the patterns until every field and line reads correctly.
2. **ERP exports.** Set the column names under `erp.orders` and `erp.receipts` to the headers of your export, and the delimiter, decimal and thousands separators and date format to match. The ERP job writes one purchase-order file (`exports/po-lines.csv` by default) and any number of goods-receipt files matching `exports/goods-receipts*.csv`. Overlapping daily goods-receipt files are fine; a receipt counted twice is counted once.
3. **Catalogue.** Fill `catalogue.csv` with one row per part: the part number, a description, supplier aliases separated by `;`, units such as `PCE=1;BX=10`, the successor of a superseded part, and the contract price if there is one.
4. **Checks.** Set `vat_rate`, `price_tolerance`, `accept_underbilling`, `gr_wait_days`, `charges` (the supplier's codes for freight and surcharges) and `unit_codes`. Leave `auto_approve` set to `false` for now.

The desk reads `workspace.json` only when it starts. After changing it:

```bash
docker compose -f compose.prod.yml restart
```

Changes to the ERP exports and the catalogue's rows are picked up on their own. If an export is broken, the desk shows the error and keeps using the last good data.

## Go-live checklist

1. The supplier's last ten real invoices all load with every line, and none lands in `rejected`.
2. Each invoice's PO lines and goods receipts appear in the desk; an invoice for goods not yet received shows "Waiting for GR".
3. People reach the desk only through the proxy, signed in. A change made without the proxy is refused, and the history shows who made each change.
4. **Shadow mode, for two to four weeks.** With `auto_approve` still `false`, every invoice goes to a person. Keep the existing process running and compare: every invoice the desk marks "Ready for approval" should be one the team approved anyway, and every exception it raises should be a real one.
5. Agree who is the AP clerk, the buyer and the maintenance planner for each kind of exception, and that the accounting CSV is imported into the ERP the way it expects.
6. A nightly backup exists, it reaches the plant's own backup system, and one practice restore (below) has been done on a copy.
7. Only then set `auto_approve` to `true` and restart the desk. Even then, only invoices whose printed line count and net total match (or e-invoices) and that nobody has touched are approved automatically.

## Daily operation

- What runs, and whether it is healthy: `docker compose -f compose.prod.yml ps`. The image column shows the exact commit.
- The health report: `curl -s http://127.0.0.1:8112/health`. It shows `"status": "ok"` while the ledger can be read, and flags a workspace error, a broken ERP export, and how many files are waiting in the inbox. A data problem does not make the container unhealthy.
- The log, including every upload and decision and the address it came from: `docker compose -f compose.prod.yml logs --since 24h`.
- Look at `data/inbox/rejected/` from time to time: each document there has a `.reason.txt` file next to it.

## Backups and restore

`backup.sh` runs the app's own backup inside the container. It uses SQLite's online backup, so the copy is consistent while people work, and it saves the ledger, `workspace.json` and the catalogue into `data/backups/<date-time>/`, keeping the newest 30 (`BACKUP_KEEP`). Run it every night from the `deploy` user's crontab:

```text
30 2 * * * /srv/parts-ledger/backup.sh >> /srv/parts-ledger/backup.log 2>&1
```

Taking `data/backups` off this server, encrypted, is the job of the plant's own backup system. Client data never leaves the plant, and the agency has no copy.

To restore:

1. Stop the desk: `docker compose -f compose.prod.yml stop`.
2. Rename the current `data/workspace.ledger.sqlite3` (keep it until the restore is confirmed). Move any `workspace.ledger.sqlite3-journal`, `-wal` or `-shm` file next to it out of the folder with it, so SQLite cannot apply it to the restored copy.
3. Copy `workspace.ledger.sqlite3` from the chosen backup folder into `data/`, keeping owner 10001 (`cp --preserve=ownership` as root, or `chown 10001:10001` afterwards). Copy `workspace.json` and `catalogue.csv` back too if they were the problem.
4. Start the desk: `docker compose -f compose.prod.yml up -d --wait`, and check the queue.

Invoices that arrived after that backup are in `data/inbox/processed/`. To load them again, move them back into `data/inbox`; the desk recognises any it already holds.

## Updates and rollback

Every commit on `main` that passed CI becomes an image tagged with its full commit hash. To update:

```bash
cd /srv/parts-ledger
./deploy.sh <full commit hash>
```

`deploy.sh` accepts only a full 40-character hash. It:

1. Takes a backup if the desk is running.
2. Writes the hash into `.env` and pulls that image.
3. Starts it, and waits until it reports healthy. If it never does, the script fails and says so.
4. Shows what runs, and prints the previous hash.

To go back, run `./deploy.sh <previous hash>`. Nothing is rebuilt. If the newer version had changed the ledger, restore the backup that `deploy.sh` took before the update as well. The server never runs the `main` tag; it exists for convenience only.

When the agency rotates the registry token, log in again: `docker login ghcr.io --username <github user>`, then paste the new token when asked.

## Uninstall

```bash
cd /srv/parts-ledger
docker compose -f compose.prod.yml down
docker logout ghcr.io
```

This stops and removes the container and its network. `data/`, the ledger and the backups stay where they are; delete them yourself once they are no longer needed for audit.

## Limits and security

- The desk has no logins of its own. Without `PARTS_LEDGER_USER_HEADER`, anyone who can reach it through the proxy can approve. With it, the proxy decides who can sign in, and the desk records who did what. It does not yet know roles or approval limits.
- Anyone with a shell on the server can reach `127.0.0.1:8112` from the proxy's address and send any user header. Treat shell access to the server as access to the ledger.
- Treat `data/` as finance data: limit who can read it, and include it in the plant's backup and retention rules.
- One installation serves one supplier layout. A second supplier needs its own folder, another published port, another `PARTS_LEDGER_SUBNET` (and its gateway as trusted proxy) and another compose project name (`docker compose -p parts-ledger-<supplier>`).
- `first-start.sh`, `deploy.sh` and `backup.sh` are tested as files and checked for valid bash. The compose file and the image were run locally against a scratch data folder, but not yet on a real plant server.

## Windows without Docker

For a plant that can only run Windows, `deploy/install-plant.ps1` installs the desk as two Windows scheduled tasks under a low-privilege account. This path is **outside the deployment flow**: it installs Python and the dependencies on the plant PC from the source folder, instead of running the tested image, so the running version is a source folder rather than a commit's image. Use it only where Docker on Linux is not possible.

Here the desk listens on `127.0.0.1` only and has no sign-in: people use it on that PC, or through Remote Desktop into it.

### Requirements and install

- Windows 10 or 11, or Windows Server 2019 or later, with Windows PowerShell 5.1.
- [uv](https://docs.astral.sh/uv/getting-started/installation/) on the PATH of the administrator who installs, administrator rights, about 200 MB of disk, and internet access during installation.

Put the app in its own folder, for example `C:\PartsLedger\app`, at the commit to install, and keep the data in a separate folder; the installer refuses a data folder inside the app folder. In Windows PowerShell **as administrator**, in the app folder:

```powershell
.\deploy\install-plant.ps1 -DataDir C:\PartsLedger\data -WhatIf
```

```powershell
.\deploy\install-plant.ps1 -DataDir C:\PartsLedger\data
```

If PowerShell refuses to run scripts, use `powershell -ExecutionPolicy Bypass -File .\deploy\install-plant.ps1 -DataDir C:\PartsLedger\data` instead of changing the machine's policy.

| Option | Default | What it sets |
|---|---|---|
| `-DataDir` | `C:\PartsLedger\data` | Where the workspace, ledger, folders and backups live |
| `-RunAsUser` | `NT AUTHORITY\LOCAL SERVICE` | The account the tasks run as |
| `-Port` | `8112` | The desk's address, `http://127.0.0.1:<port>` |
| `-Poll` | `10` | Seconds between checks of the inbox and the ERP exports |
| `-BackupTime` | `02:30` | When the nightly backup runs |
| `-KeepBackups` | `30` | How many dated backups are kept |
| `-Uninstall` | | Removes the two tasks and nothing else |

The installer:

1. Creates the same data folder as above, plus `logs\`. Files that already exist are never replaced.
2. Runs `uv sync --no-dev --locked --managed-python`, with Python installed under `app\.python`.
3. Gives the task account read rights on the app folder and modify rights on the data folder.
4. Registers **Parts Ledger**, which starts at boot and restarts every minute if it stops, logging to `logs\parts-ledger-YYYY-MM.log`. It also registers **Parts Ledger backup**, which runs daily.

A named account (`-RunAsUser PLANT\svc-partsledger`) needs the "Log on as a batch job" right. Neither it nor LOCAL SERVICE can read network shares, so keep `inbox` and `exports` on that PC.

### Operating it

- After changing `workspace.json`: `Stop-ScheduledTask -TaskName 'Parts Ledger'; Start-ScheduledTask -TaskName 'Parts Ledger'`.
- Status: `Get-ScheduledTaskInfo -TaskName 'Parts Ledger'`.
- A backup by hand: `C:\PartsLedger\app\.venv\Scripts\python.exe C:\PartsLedger\app\app.py --config C:\PartsLedger\data\workspace.json --backup C:\PartsLedger\data\backups --keep 30`.
- To restore, stop the task, then follow the same steps as above, and start the task again.
- To update, stop the task and take a backup. Then check out the new commit in a new app folder, and run the installer from it with the same options. To roll back, run the installer from the previous folder.
- To uninstall: `.\deploy\install-plant.ps1 -Uninstall` removes the tasks and leaves the data in place.
