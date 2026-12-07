# Parts Ledger on the agency's deployment flow: proposal

Status: built on branch `claude/industrial-version-22d5b8`; not yet pushed, merged or released. It follows
`briefs/deployment-flow.md` and copies the shape of Ringbook's `guide/ship-it-part1` branch. The install
guide is `docs/plant-install.md`.

Changed while building:

- The plant's data is one bind-mounted folder (`/srv/parts-ledger/data` → `/data`) rather than a named volume,
  because the mail rule, the ERP job and the plant's IT write into it. A deploy still never touches it.
- The compose network is `10.231.0.0/24` (gateway `10.231.0.1`, the default trusted proxy), set by
  `PARTS_LEDGER_SUBNET`. The 172.x range first planned collides with networks Docker creates by itself.
- The image sets `PARTS_LEDGER_DATA_DIR=/data` only; the live workspace defaults to `/data/workspace.json`
  and the demo to `/data/demo-<name>`, so one image runs both.
- `server/backup.sh` (cron) calls the app's `--backup`; there is no separate encrypted off-site step, since
  client data stays with the plant's own backup system.

## What changes, file by file

| File | Copied from Ringbook | Parts Ledger specifics |
|---|---|---|
| `Dockerfile` | `python:3.14.6-slim`, uv 0.13.7 copied in, `uv sync --locked --no-dev --no-install-project` before the code, user `uid 10001`, `/data`, `HEALTHCHECK` | Port 8112. `CMD ["python", "app.py"]`; every setting comes from the environment. Copies `app.py`, `industrial.py`, `static/`, and the synthetic `data/` and `samples/` so the demo runs from the same image |
| `.dockerignore` | `.git`, `.github`, `.venv`, `tests`, `docs`, `.env`, caches | Also `instance/`, `*.sqlite3*`, `.python/`, `deploy/*.ps1` |
| `compose.yml` | Builds the image, port on `127.0.0.1` only, named volume, `no-new-privileges` | `PARTS_LEDGER_DEMO=industrial`; no mail service needed |
| `compose.prod.yml` | `image: ${PARTS_LEDGER_IMAGE}:${PARTS_LEDGER_TAG}`, `env_file: .env`, port on `127.0.0.1` | `/data` holds workspace, ledger, catalogue, backups. `inbox` and `exports` are bind-mounted from host folders so the mail rule and ERP job can drop files there. Caddy depends on decision 3 |
| `deploy/env.example` | Names only, no values; a test checks it against `compose.prod.yml` | `PARTS_LEDGER_IMAGE`, `_TAG`, `_CONFIG=/data/workspace.json`, `_POLL`, `_ALLOWED_HOSTS`, and the domain/TLS values if Caddy is used |
| `deploy/Caddyfile` | Not used (decision 3): the plant's own proxy terminates TLS | |
| `server/first-start.sh` | Refuses a second run, pins a full commit hash, `umask 077`, `.env` mode 600 | Copies the workspace template and an empty catalogue into `/data` instead of generating keys: Parts Ledger has no keys today (see below) |
| `server/deploy.sh` | `deploy.sh <40-char hash>`, never builds, `up -d --wait`, shows what runs | Same, for `/srv/parts-ledger` |
| `deploy/backup.sh` | Ringbook's backup script shape | Calls the existing `app.py --backup` inside the container, on a systemd timer |
| `.github/workflows/ci.yml` | Every push to every branch; `python` and `docker` jobs | Ruff, pytest, `docker build`. Today's CI runs on `main` and pull requests only |
| `.github/workflows/release.yml` | `workflow_run` after green CI on `main`, checkout of `head_sha`, GHCR tags `<full hash>` and `main`, one at a time | **No `deploy` job**: plants are client-run, nothing calls in |
| `tests/test_deploy_files.py`, `tests/test_server_start.py`, `tests/test_server_deploy.py` | Same assertions as Ringbook's | Parts Ledger names, port and paths |

## Changes to the app itself

- **Settings from the environment.** `PARTS_LEDGER_CONFIG`, `_DEMO`, `_PORT`, `_POLL`, `_HOST`, `_ALLOWED_HOSTS`,
  with the CLI flags kept for local use. The supplier layout and ERP column names stay in `workspace.json`
  in `/data`: they are per-supplier data with regexes, not deployment settings.
- **Bind address.** Today the server binds `127.0.0.1` in the code. In a container it must bind `0.0.0.0`;
  compose still publishes it on `127.0.0.1` only.
- **Allowed hosts.** Today only `localhost` and `127.0.0.1` are accepted. `PARTS_LEDGER_ALLOWED_HOSTS` adds
  the plant's host name when Caddy is used; `127.0.0.1` stays for the health check.
- **`/health`.** 200 with `{"status", "setup_error", "data_error", "inbox_waiting"}` while the server and
  ledger work; 503 only if the ledger cannot be opened. A broken ERP export shows up in the body but does
  not fail a deploy.
- **Keys.** Parts Ledger stores no secrets and has no logins, so there is nothing to generate. The
  first-start script keeps the same shape so a session secret can be added there when logins arrive.

## The plant case (client-run mode)

- The server is the plant's: in practice a small Linux VM in their virtualisation. Docker on Windows
  Server does not run Linux containers natively, and Docker Desktop needs a paid licence at a company of a
  plant's size, so the Docker path assumes Linux.
- The plant's IT updates with `deploy.sh <hash>`, taking the hash from the release. A pull-based timer can
  follow later; it needs a source for the approved hash, because servers never run `main`.
- Rollback is `deploy.sh <previous hash>`. The ledger is never touched by a deploy.
- Backups: the nightly `--backup` copy into `/data/backups`, then the plant's own backup system takes it
  off the server. Client data never leaves the plant.

## What replaces what

- `app.py --backup` and its test stay and are used by both paths.
- `docs/plant-install.md` is rewritten around the Docker path. Its go-live checklist, workspace and
  catalogue sections, restore steps and limits carry over unchanged.
- `deploy/install-plant.ps1` and `run-plant.ps1`: depends on decision 2.

## Decisions for the user

1. **Image visibility.** The repository and the pushed branch are public, so a GHCR image from it is public
   unless the package is set to private. Public: plants pull without a token. Private: each plant needs a
   read-only token, and token rotation becomes part of the handover.
2. **The Windows, no-Docker path.** Keep `install-plant.ps1` as a documented exception for Windows-only
   plants (it builds on the server, which the flow forbids), or remove it and support Docker on Linux only.
3. **How people reach the desk.** The desk has no logins, so anyone who can open it can approve.
   - a. `127.0.0.1` only, reached through an SSH tunnel or a desktop on that machine (no Caddy).
   - b. Caddy with HTTPS on the plant network, one Caddy sign-in per person (passed to the app as the
     approver's name), using the plant's certificate.
   - c. Behind the plant's own reverse proxy or SSO; the app trusts forwarded headers from it only.

### Decided

1. **Private image.** The release workflow cannot set visibility, so right after the first release the
   package's visibility is checked on GitHub and set to private by hand if needed (until then it is not
   handed to any plant). Each plant gets a read-only token (`read:packages` only); `first-start.sh` runs
   `docker login ghcr.io` with it on the server, the token is read from the terminal and never written to
   `.env` or printed. The guide covers rotating it.
2. **Windows path kept as an exception.** `install-plant.ps1` stays, documented in its own section as
   outside the flow (it builds on the plant PC and updates from source), for Windows-only plants.
3. **Behind the plant's own proxy.** No Caddy and no Caddyfile in `compose.prod.yml`. The app's port is
   published on `PARTS_LEDGER_PUBLISH` (default `127.0.0.1:8112`; the plant sets the proxy-facing address if
   the proxy is on another host). `PARTS_LEDGER_TRUSTED_PROXIES` lists the proxy's addresses: only from
   those are forwarded headers trusted, and only from those is the signed-in user header
   (`PARTS_LEDGER_USER_HEADER`, optional) taken as the approver's name. The plant's proxy takes the role the
   brief gives Caddy, including TLS. A test checks the port is never published on every interface by
   default.

## Verification

Docker 29.9.3 runs on the build machine, so the image, the health check and the compose demo can be tested
locally. CI and the release only run after a push, and a release only after a merge to `main`; each of
those needs the user's yes. The server scripts are tested as files and in a local container, not on a
real plant server, and will be reported as such.
