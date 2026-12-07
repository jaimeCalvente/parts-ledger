# Installing Parts Ledger in a plant

This guide sets up the industrial version on one Windows PC or server in a plant, so that it starts with the machine, picks up invoices and ERP exports from folders, and is backed up every night. It covers one supplier per installation, used by people sitting at that PC (or connected to it with Remote Desktop). Access from other PCs needs logins first and is not covered here; see [Limits](#limits-and-security).

Everything runs as two Windows scheduled tasks under a low-privilege account. There is no Windows service wrapper, web server or database server to install.

```mermaid
flowchart LR
    mail([Mail rule or scanner]) --> inbox[(inbox folder)]
    erp([ERP export job]) --> exports[(exports folder)]
    inbox --> desk[Parts Ledger desk<br/>scheduled task]
    exports --> desk
    desk --> ledger[(workspace.ledger.sqlite3)]
    people([AP, buyer, planner]) -->|"http://127.0.0.1:8112"| desk
    ledger -. nightly .-> backup[Backup task]
    backup -.-> backups[(backups folder)]
    classDef actor fill:#e3ecf7,stroke:#3d6599,color:#1d2a3a
    classDef step  fill:#eef1f4,stroke:#6b7a8c,color:#1d2a3a
    classDef store fill:#e6f1ea,stroke:#4f7a5c,color:#1d2a3a
    class mail,erp,people actor
    class desk,backup step
    class inbox,exports,ledger,backups store
```

## Requirements

- Windows 10 or 11, or Windows Server 2019 or later, with Windows PowerShell 5.1 (built in).
- [uv](https://docs.astral.sh/uv/getting-started/installation/) on the PATH of the administrator who installs. The scheduled tasks do not need it: the installer puts Python and the dependencies inside the app folder.
- Administrator rights for the installation and for updates.
- About 200 MB of disk for the app and its Python, plus room for the ledger, the processed invoices and 30 nightly backups.
- Internet access once, during installation, so uv can fetch Python and the one pinned package in `uv.lock` (pypdf). After that the desk works offline.

## Install

1. Put the app in its own folder, for example `C:\PartsLedger\app`, by cloning the repository or unpacking a release. Keep the data in a separate folder, for example `C:\PartsLedger\data`. The installer refuses a data folder inside the app folder, so that an update can never overwrite the ledger.
2. Open Windows PowerShell **as administrator** in the app folder.
3. See what would happen, without changing anything:

   ```powershell
   .\deploy\install-plant.ps1 -DataDir C:\PartsLedger\data -WhatIf
   ```

4. Install:

   ```powershell
   .\deploy\install-plant.ps1 -DataDir C:\PartsLedger\data
   ```

If PowerShell refuses to run scripts on that PC, run the same command with `powershell -ExecutionPolicy Bypass -File .\deploy\install-plant.ps1 -DataDir C:\PartsLedger\data` instead of changing the machine's policy.

The installer's options, all optional:

| Option | Default | What it sets |
|---|---|---|
| `-DataDir` | `C:\PartsLedger\data` | Where the workspace, ledger, folders and backups live |
| `-RunAsUser` | `NT AUTHORITY\LOCAL SERVICE` | The account the tasks run as |
| `-Port` | `8112` | The desk's address, `http://127.0.0.1:<port>` |
| `-Poll` | `10` | Seconds between checks of the inbox and the ERP exports |
| `-BackupTime` | `02:30` | When the nightly backup runs |
| `-KeepBackups` | `30` | How many dated backups are kept |
| `-Uninstall` | | Removes the two tasks and nothing else |

### What the installer does

1. Creates the data folder with `inbox`, `exports`, `backups` and `logs`, copies `deploy/workspace.industrial.example.json` to `workspace.json`, and writes an empty `catalogue.csv` with its header. A file that already exists is never replaced, so running the installer again is safe.
2. Runs `uv sync --no-dev --locked --managed-python`, which creates `.venv` in the app folder with a Python that uv installs under `app\.python`. The tasks run that Python directly.
3. Gives the task account read and execute rights on the app folder and modify rights on the data folder, nothing more.
4. Registers two scheduled tasks:
   - **Parts Ledger** starts at boot, runs without a time limit, and is restarted every minute if it stops (up to 999 times). It runs `deploy\run-plant.ps1`, which starts the desk and appends its output to `logs\parts-ledger-YYYY-MM.log`.
   - **Parts Ledger backup** runs daily at the backup time and copies the ledger, `workspace.json` and the catalogue into a dated folder.
5. Restarts the desk so it uses the new settings.

The built-in LOCAL SERVICE account needs no password and cannot log on interactively. To use a named account instead (for example a domain service account), pass `-RunAsUser PLANT\svc-partsledger`; that account needs the "Log on as a batch job" right, and the task runs without a stored password, which is enough for local folders.

## The data folder

```text
C:\PartsLedger\data\
  workspace.json               the settings for this supplier (you fill it in)
  catalogue.csv                the parts list (you fill it in)
  workspace.ledger.sqlite3     the ledger; created on first start, never edit it by hand
  inbox\                       invoices arrive here (PDF, XRechnung or ZUGFeRD XML)
    processed\                 every loaded document, with a timestamp prefix
    rejected\                  documents that could not be loaded, each with a .reason.txt
  exports\                     the ERP's purchase-order and goods-receipt exports
  backups\                     one dated folder per night, the newest 30 kept
  logs\                        one log file per month
```

## Fill in the workspace

`workspace.json` starts from a template with German ERP column names and a placeholder supplier. Before go-live:

1. **Supplier and layout.** Set `supplier` to the seller's name exactly as it appears on its e-invoices, and adjust `layout` so its patterns match the supplier's PDF: the marker line, invoice number, date, PO number, the table rule and the column positions. The demo workspace in `data/industrial/demo.json` and its sample PDFs in `samples/industrial/` show a complete, working example. Start the desk, drop one real PDF into the inbox, and adjust the patterns until every field and line reads correctly.
2. **ERP exports.** Set the column names under `erp.orders` and `erp.receipts` to the headers of your export, and the delimiter, decimal and thousands separators and date format to match. Point the ERP's scheduled export job at the `exports` folder: one purchase-order file (`exports/po-lines.csv` by default) and any number of goods-receipt files matching `exports/goods-receipts*.csv`. Overlapping daily goods-receipt files are fine; a receipt counted twice is counted once.
3. **Catalogue.** Fill `catalogue.csv` with one row per part: the part number, a description, supplier aliases separated by `;`, units such as `PCE=1;BX=10`, the successor of a superseded part, and the contract price if there is one.
4. **Checks.** Set `vat_rate`, `price_tolerance`, `accept_underbilling`, `gr_wait_days`, `charges` (the supplier's codes for freight and surcharges) and `unit_codes`. Leave `auto_approve` set to `false` for now.
5. **Inbox.** Have a mail rule (for example a Power Automate flow or an Exchange transport rule that saves attachments) or the scanning service save invoice attachments into `inbox`. The desk waits until a file has not changed for two seconds before reading it, so slow writes are safe. It never needs mail passwords.

The desk reads `workspace.json` only when it starts. After changing it, restart the desk:

```powershell
Stop-ScheduledTask -TaskName 'Parts Ledger'; Start-ScheduledTask -TaskName 'Parts Ledger'
```

Changes to the ERP exports and the catalogue's rows are picked up on their own; if an export is broken, the desk shows the error and keeps using the last good data.

## Go-live checklist

1. The supplier's last ten real invoices all load with every line, and none lands in `rejected`.
2. Each invoice's PO lines and goods receipts appear in the desk; an invoice for goods not yet received shows "Waiting for GR".
3. **Shadow mode, for two to four weeks.** With `auto_approve` still `false`, every invoice goes to a person. Keep the existing process running and compare: every invoice the desk marks "Ready for approval" should be one the team approved anyway, and every exception it raises should be a real one.
4. Agree who is the AP clerk, the buyer and the maintenance planner for each kind of exception, and that the accounting CSV is imported into the ERP the way it expects.
5. Check that a nightly backup exists and do one practice restore (below) on a copy.
6. Only then set `auto_approve` to `true` and restart the desk. Even then, only invoices whose printed line count and net total match (or e-invoices) and that nobody has touched are approved automatically.

## Daily operation

- Open <http://127.0.0.1:8112> on that PC, or on Remote Desktop into it.
- See whether the desk is running and when it last started:

  ```powershell
  Get-ScheduledTaskInfo -TaskName 'Parts Ledger'
  ```

- The month's log is in `logs\`; each start, each stop with its exit code, every upload and decision, and any error are written there.
- Look at `inbox\rejected\` from time to time: each document there has a `.reason.txt` file next to it.
- A back-up by hand at any time, while the desk is running:

  ```powershell
  C:\PartsLedger\app\.venv\Scripts\python.exe C:\PartsLedger\app\app.py --config C:\PartsLedger\data\workspace.json --backup C:\PartsLedger\data\backups --keep 30
  ```

## Backups and restore

The backup uses SQLite's online backup, so it is consistent even while people are working. Each night's folder holds the ledger, `workspace.json` and the catalogue. Folders beyond `-KeepBackups` are deleted, oldest first. Copy the `backups` folder to the plant's normal backup system as well; the scheduled task alone does not protect against a failed disk.

To restore:

1. Stop the desk: `Stop-ScheduledTask -TaskName 'Parts Ledger'`.
2. Rename the current `workspace.ledger.sqlite3` (keep it until the restore is confirmed) and move any `workspace.ledger.sqlite3-journal`, `-wal` or `-shm` file next to it out of the folder with it, so SQLite cannot apply it to the restored copy.
3. Copy `workspace.ledger.sqlite3` from the chosen backup folder into the data folder. Copy `workspace.json` and `catalogue.csv` back too if they were the problem.
4. Start the desk: `Start-ScheduledTask -TaskName 'Parts Ledger'`, and check the queue.

Invoices that arrived after that backup are in `inbox\processed\`. To load them again, move them back into `inbox`; the desk recognises any it already holds.

## Updates and rollback

To update:

1. `Stop-ScheduledTask -TaskName 'Parts Ledger'`, and take a backup by hand (above).
2. Either `git pull` in the app folder, or unpack the new version into a new folder such as `C:\PartsLedger\app-2027-01`.
3. Run the installer again from the new version's folder, with the same `-DataDir` and options. It updates the Python environment, re-points both tasks at that folder and restarts the desk. The data folder is left as it is.

To roll back, run the installer from the previous app folder (or `git checkout` the previous version and run it again). If the newer version had changed the ledger, restore the backup taken before the update as well.

## Uninstall

```powershell
.\deploy\install-plant.ps1 -Uninstall
```

This stops and removes both scheduled tasks. The app and data folders, the ledger and the backups stay where they are; delete them yourself once they are no longer needed for audit.

## Limits and security

- The desk listens on `127.0.0.1` only and refuses requests whose host is anything else, so it cannot be reached from the network. People use it on that PC, or through Remote Desktop into it.
- There are no logins: anyone who can open the desk on that PC can approve. Access from several PCs, per-person roles and approval limits need logins, and that is a separate change.
- The LOCAL SERVICE account and named accounts without a stored password cannot read network shares. Keep `inbox` and `exports` on that PC, and have the mail rule and ERP job write to them (for example through a share of the data folder that only those jobs can write to).
- The task account can write only the data folder. Treat that folder as finance data: limit who can read it, and include it in the plant's backup and retention rules.
- One installation serves one supplier layout. A second supplier needs its own data folder, a different `-Port`, and task names that do not clash; the installer does not do that yet.
