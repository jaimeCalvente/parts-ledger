# Parts Ledger

[![CI](https://github.com/jaimeCalvente/parts-ledger/actions/workflows/ci.yml/badge.svg)](https://github.com/jaimeCalvente/parts-ledger/actions/workflows/ci.yml)

![Invoice AC-7188 in review: £207.10 billed against a £197.10 purchase order, with a catalogue match to confirm on line 1 and a price variance on line 2](docs/screenshots/invoice-review.png)

A supplier invoice can add up and still overcharge you on one line. Parts Ledger is a small review desk for accounts payable. It reads each line of a supplier's PDF invoice, matches it to the purchase order and the parts catalogue, and won't let anyone approve the invoice until the lines, the PO and the printed total agree.

The bundled example is an invoice from Atherton Components, a bearings and fittings supplier. Ten flange adapters are billed at £12.00 each against an agreed £11.00, so the invoice is £10.00 over before anything is posted.

## What it does

Each invoice line is extracted from a text PDF using a per-supplier layout: a few header regexes and fixed column positions. The desk lists every line in one table and keeps the extracted PDF text and page number for each row beside it, so the clerk can see where a number came from.

Every line is then checked against the purchase order for quantity, unit price and line total. The £10.00 overcharge is flagged on line 2 itself, where the clerk can act on it.

Supplier codes are matched to catalogue parts through aliases. An unfamiliar code such as `BRG 6204 sealed` gets a suggestion based on its description (`B6204-2RS`), and the clerk confirms or changes it.

When something is wrong, the clerk puts the invoice on hold with a reason and loads the supplier's corrected copy under the same invoice number. The history keeps both PDFs.

Approval writes a single posting snapshot, and every later CSV download returns that same file. Uploading the same bill again is recognised as a duplicate. A PDF that reuses an approved invoice number but bills different lines or totals is refused, with a note to ask for a credit note or a new invoice number.

If Ollama is running locally, **Ask local model** proposes a catalogue code for a line. The clerk still accepts or changes it.

![The invoice on hold with the reason shown: line 2 bills 10 × £12.00 against 10 × £11.00 on PO-1048](docs/screenshots/price-variance-on-hold.png)

## Run it

You need [uv](https://docs.astral.sh/uv/). It uses Python 3.11 or later, and installs one if you don't have it.

```bash
uv run app.py --demo
```

Open <http://127.0.0.1:8112>. On Windows, `./start.ps1 -Demo` does the same.

The demo opens invoice AC-7188 with the £10.00 variance. To walk through it:

1. Select **Confirm match** on line 1 to accept the suggested catalogue part.
2. Select **Hold invoice** and enter a reason, for example "Request supplier credit".
3. Open **Sample invoices** and load **05 Corrected supplier copy**. It replaces the held invoice and all four lines reconcile.
4. Select **Approve**, then **Export CSV**.

![The corrected copy loaded: all four lines reconcile and the variance is £0.00](docs/screenshots/corrected-copy.png)

The demo ledger is stored in `instance/ledger.sqlite3`, which Git ignores. Delete that folder to start again. `uv run make_samples.py` rebuilds the sample PDFs in `samples/`.

![Invoice AC-7188 approved, with the CSV ready to export](docs/screenshots/approved-invoice.png)

There is a 48-second walkthrough in [docs/walkthrough.mp4](docs/walkthrough.mp4).

### Use your own supplier

Run without `--demo` and point the desk at a workspace settings file kept outside the repository:

```bash
uv run app.py --config /path/to/SupplierA/workspace.json
```

The default location is `%LOCALAPPDATA%\Parts Ledger\workspace.json` on Windows and `~/.local/share/Parts Ledger/workspace.json` elsewhere. The ledger database is created next to that file with a `.ledger.sqlite3` suffix. Use one settings file per supplier and currency.

The workspace points to two files, by absolute path or relative to the workspace file:

- a catalogue CSV (UTF-8) with `part,description,aliases`, where aliases are separated by semicolons and each one identifies a single part;
- an orders JSON file mapping PO references to parts as `[whole quantity, "unit price"]`, for example `{"P-512": {"MA-220": [2, "48.75"]}}`.

`data/demo.json` is a complete working example of the layout section. For a live supplier, also set `net_total` (the printed sum of line extensions before tax and shipping) and, if the supplier prints one, `line_count`. To find the column positions, print the PDF's extracted text under a character ruler:

```bash
uv run inspect_pdf.py /path/to/supplier-invoice.pdf          # add --mode plain to compare
```

To enable **Ask local model**, set `PARTS_LEDGER_OLLAMA_MODEL` to an installed Ollama model tag before starting the server.

## How it works

```mermaid
flowchart LR
    pdf(["Supplier PDF"]) --> text["pypdf text<br/>plain or layout mode"]
    text --> layout["Layout profile<br/>regexes, column slices"]
    layout --> lines["Extracted lines<br/>code, qty, unit, row"]
    po[("Orders JSON")] --> check
    cat[("Catalogue CSV")] --> check
    lines --> check{"Lines match<br/>PO and total?"}
    check -- no --> clerk(["Clerk reviews<br/>hold, replace, edit"])
    clerk --> check
    check -- yes --> approve["Approve"]
    subgraph db ["SQLite ledger"]
        inv[("invoices")]
        src[("sources")]
        post[("postings")]
    end
    pdf -. "stored by SHA-256" .-> src
    clerk -.-> inv
    approve --> post
    post --> csv(["CSV snapshot"])

    classDef actor fill:#e3ecf7,stroke:#3d6599,color:#1d2a3a
    classDef step fill:#eef1f4,stroke:#6b7a8c,color:#1d2a3a
    classDef store fill:#e6f1ea,stroke:#4f7a5c,color:#1d2a3a
    classDef gate fill:#fbefd9,stroke:#b07a2a,color:#3a2a10
    class pdf,clerk,csv actor
    class text,layout,lines,approve step
    class po,cat,inv,src,post store
    class check gate
```

`app.py` is one Python process: a standard-library `ThreadingHTTPServer` that serves a plain JavaScript desk from `static/` and a small JSON API. The only dependency is `pypdf`.

The SQLite ledger has three tables. `invoices` holds each invoice's review state and history. `sources` stores every uploaded PDF by its SHA-256 digest, so the original stays viewable. `postings` holds one CSV snapshot per approved invoice, keyed by invoice id, so an invoice cannot be posted twice. Writes run inside `BEGIN IMMEDIATE` transactions.

An invoice moves through three states:

```mermaid
stateDiagram-v2
    direction LR
    [*] --> InReview: PDF uploaded
    InReview --> OnHold: hold with reason
    OnHold --> InReview: resume
    OnHold --> InReview: corrected copy, same number
    InReview --> InReview: edit line or header
    InReview --> Approved: every line reconciled
    Approved --> Approved: same bill again, duplicate
    Approved --> [*]: CSV export
    state "In review" as InReview
    state "On hold" as OnHold
    note right of Approved
        Locked. A different bill under
        this number is refused (409).
    end note

    classDef review fill:#e3ecf7,stroke:#3d6599,color:#1d2a3a
    classDef hold fill:#fbefd9,stroke:#b07a2a,color:#3a2a10
    classDef done fill:#e6f1ea,stroke:#4f7a5c,color:#1d2a3a
    class InReview review
    class OnHold hold
    class Approved done
```

A replacement copy is only accepted while the invoice is on hold. I made that a hard rule so a corrected PDF can't quietly overwrite an invoice someone is halfway through reviewing. For the same reason, every review action carries the digest of the source the clerk is looking at. If a newer copy has replaced it, the action is rejected and the clerk reloads.

Approval needs a known PO, every line reconciled, the invoice currency equal to the workspace currency, and recomputed lines equal to the printed net total. Outside demo mode the clerk also types in the number of item rows on the original PDF, which must match the extraction. Once approved, an invoice is locked and keeps the PO it was posted against.

Duplicates are decided in two steps. Identical bytes are always a duplicate. For an invoice number that is already approved, the billed content (PO, currency, total, and code, description, quantity and price per line) is compared: the same bill is a duplicate, a different one is refused with HTTP 409.

The server binds to `127.0.0.1` and rejects requests whose `Host` or `Origin` is not the local address. Live workspace settings must live outside the repository.

## Industrial version: MRO spare parts in a plant

The same desk has an industrial profile for a manufacturing plant buying maintenance spare parts: bearings, shaft seals, geared motors, sensors and PLC modules. The bundled demo is a fictional packaging plant, Talbach Verpackungswerke GmbH, billed by a fictional supplier, Brennwald Industrietechnik GmbH, in EUR with German invoices and German ERP exports. The plan and the decisions behind it are in [docs/industrial-version.md](docs/industrial-version.md).

The rule is the same as for the small business, taken one step further: **a clean invoice posts itself, and anything uncertain goes to a named person with the reason.** An invoice is approved automatically only when every line matches the purchase order, the goods receipt and the catalogue, the VAT and totals add up, and the document vouches for its own extraction (printed line count and net total, or a structured e-invoice). Everything else waits in the queue, labelled with who has to clear it.

```mermaid
flowchart LR
    inbox(["Inbox folder<br/>or upload"]) --> read["Read invoice<br/>PDF layout or e-invoice XML"]
    read --> check{"All checks<br/>pass?"}
    erp[("ERP exports<br/>POs, goods receipts")] -.-> check
    cat[("Catalogue<br/>+ saved rules")] -.-> check
    check -- "clean" --> auto["Approved<br/>automatically"]
    check -- "only goods<br/>not received yet" --> wait["Waiting for<br/>goods receipt"]
    check -- "anything else" --> route["Routed to a person<br/>with reason and role"]
    wait -. "new receipts export" .-> check
    wait -- "after 5 days" --> route
    route --> people(["AP clerk, Buyer,<br/>Maintenance planner"])
    people -- "fix, confirm match,<br/>or hold + corrected copy" --> approve["Approved<br/>by a person"]
    auto --> csv(["CSV posting<br/>snapshot"])
    approve --> csv

    classDef actor fill:#e3ecf7,stroke:#3d6599,color:#1d2a3a
    classDef step  fill:#eef1f4,stroke:#6b7a8c,color:#1d2a3a
    classDef store fill:#e6f1ea,stroke:#4f7a5c,color:#1d2a3a
    classDef gate  fill:#fbefd9,stroke:#b07a2a,color:#3a2a10
    class inbox,people,csv actor
    class read,route step
    class erp,cat,auto,approve store
    class check,wait gate
```

Solid arrows are the invoice's path; dotted arrows are the data the checks read, and the re-check when a new goods-receipt export arrives. Who clears what:

- **Buyer:** prices and contract prices, surcharges, units of measure, wrong part numbers. **Draft supplier request** writes the credit-note request.
- **Maintenance planner:** goods billed but not received after the wait, superseded part numbers.
- **AP clerk:** VAT and totals, possible duplicates, catalogue matches to confirm, and the final approval of anything a person touched.

An invoice moves through four states:

```mermaid
stateDiagram-v2
    direction LR
    state "In review" as review
    state "Waiting for goods receipt" as waiting
    state "On hold" as hold
    state "Approved" as approved
    [*] --> approved: clean, auto-approved
    [*] --> waiting: goods not received yet
    [*] --> review: issue found
    waiting --> approved: receipts export arrives, now clean
    waiting --> review: still missing after 5 days
    review --> review: fix line or confirm match
    review --> hold: hold with reason
    hold --> review: corrected supplier copy
    review --> approved: person approves
    approved --> [*]: CSV export
    note right of approved
        Locked. A different bill under
        this number is refused.
    end note

    classDef review fill:#e3ecf7,stroke:#3d6599,color:#1d2a3a
    classDef held fill:#fbefd9,stroke:#b07a2a,color:#3a2a10
    classDef done fill:#e6f1ea,stroke:#4f7a5c,color:#1d2a3a
    class review review
    class waiting,hold held
    class approved done
```

```bash
uv run app.py --demo industrial
```

On Windows, `./start.ps1 -Demo -Industrial`. The demo opens with two invoices: one already approved automatically, and one where 20 ball bearings are billed at 18,90 EUR against the agreed 17,40 EUR, waiting on the buyer. **Sample invoices** has the rest:

| Sample | What happens | Who clears it |
|---|---|---|
| i01 Clean three-way match | Approved automatically | Nobody |
| i02 Price above PO | 30,00 EUR over on one line; a second line 0,20 EUR over passes within the 1 % / 5,00 EUR tolerance | Buyer |
| i03 Corrected supplier copy | Replaces the held i02 under the same number; a person approves it because a person held it | AP clerk |
| i04 Billed above received | 12 sensors billed, 10 received: waits for the goods receipt for 5 days, then goes to maintenance | Maintenance planner |
| i05 Superseded part number | The old PLC input module number is billed; the successor is on the PO and is suggested | Maintenance planner |
| i06 Unit of measure mismatch | 50 seals billed in pieces at the price of a box of 10 | Buyer |
| i07 Freight and alloy surcharge | Freight within the PO allowance passes; the alloy surcharge is not on the PO | Buyer |
| i08 Same bill, new number | Flagged as a possible duplicate of i01 | AP clerk |
| i09, i10 Partial deliveries | The first is approved automatically; the second waits until **ERP export: goods receipt for i10** is loaded, then approves itself | Nobody |
| i11 VAT error | The printed VAT is not 19 % of the net | AP clerk |
| i12 XRechnung e-invoice | Read from its UBL XML, 3 % Skonto, approved automatically | Nobody |
| i13 ZUGFeRD e-invoice | Read from the XML embedded in the PDF; alloy surcharge not on the PO | Buyer |

For an invoice with supplier-side problems, **Draft supplier request** writes a German request for a credit note or a corrected invoice, listing each difference. The desk never sends it; a person copies it into their own mail. Open invoices are sorted by their early-payment discount deadline, and the amount at stake is shown.

When someone confirms which catalogue part a supplier code means, or accepts the successor of a superseded part, the desk saves that as a rule and the next invoice with that code matches on its own. The history records each rule.

### What the industrial workspace reads

Invoices arrive by themselves: every PDF or XML dropped into the workspace's `inbox` folder is loaded, then moved to `processed/`, or to `rejected/` next to a text file with the reason. A mail rule or scanning service fills the folder; the desk never needs mail passwords. In the demo the folder is `instance/industrial/inbox`.

Master data comes from the plant's own exports instead of hand-made files. The workspace maps the columns of a semicolon-separated purchase-order export and of one or more goods-receipt exports (German headers, decimal commas, `dd.mm.yyyy` dates). The desk reloads them when a file changes and re-checks every invoice that is waiting for goods. The same goods receipt appearing in two overlapping daily exports counts once, and a broken export is reported while the previous data stays in use. See `data/industrial/` for a complete example: `demo.json` (the workspace), `catalogue.csv` (parts with units such as `PCE=1;BX=10`, superseded parts and contract prices), `po-lines.csv` and `goods-receipts.csv`.

The settings that matter are `"profile": "industrial"`, `vat_rate`, `price_tolerance`, `accept_underbilling`, `auto_approve`, `gr_wait_days`, `learn_aliases`, `charges` (supplier codes of freight and surcharges) and `unit_codes` (UN/ECE codes such as `H87` to your units). Run a live workspace exactly like the small-business one, with `--config`.

### Running it in a plant

Plants run Parts Ledger as a Docker image, built and updated the same way as every agency project:

- **CI** (`.github/workflows/ci.yml`) runs ruff, the tests and a `docker build` on every push.
- **Release** (`release.yml`): only a commit that passed CI on `main` becomes an image. It goes to GitHub's container registry, tagged with its full commit hash.
- **The server never builds.** `compose.prod.yml` runs that image by hash. The plant's IT installs once with `server/first-start.sh` and updates or rolls back with `server/deploy.sh <hash>`. Nothing outside the plant connects in.
- **People reach the desk through the plant's own reverse proxy.** The proxy handles TLS and sign-in; with `PARTS_LEDGER_USER_HEADER` set, the history and the posting record the signed-in person. The app's port stays on `127.0.0.1`.
- **Data:** everything lives in one `data/` folder (workspace, catalogue, ledger, `inbox`, `exports`, `backups`), and `server/backup.sh` backs it up every night.

Every setting is an environment variable, listed in `deploy/env.example`. Every deployment file has a test (`tests/test_deploy_files.py`, `tests/test_server_scripts.py`). [docs/plant-install.md](docs/plant-install.md) is the install guide, with the go-live checklist (shadow mode with `auto_approve` off first), restore, updates and rollback. It also has a Windows-only alternative without Docker (`deploy/install-plant.ps1`, scheduled tasks), which sits outside that flow.

To try the image locally:

```bash
docker compose up -d --build --wait
```

This runs the industrial demo on <http://127.0.0.1:8112>, from the same Dockerfile the release uses.

A backup can also be taken by hand while the desk runs. It uses SQLite's online backup and keeps the newest `--keep` dated folders:

```bash
uv run app.py --config /path/to/workspace.json --backup /path/to/backups --keep 30
```

Not in this version: role logins and approval limits, a live ERP connection, reading a mailbox directly, credit notes, allowances in e-invoices, price units (per 100), fractional quantities and multi-currency conversion. XML with a DOCTYPE is refused, and e-invoice XML is only ever shown as plain text.

## Tests

```bash
uv run ruff check .
uv run pytest -q
```

The tests run the real HTTP server against a temporary database. The four small-business acceptance tests cover:

- field extraction from four sample PDFs (invoice number, PO, currency, and every code, quantity and unit price) and the exceptions each one should raise;
- the whole overcharge path: the variance is caught, approval and export are blocked, the invoice is held and replaced by the corrected copy, the catalogue match is confirmed, and approval produces a four-line CSV. Duplicate and re-saved uploads are recognised, a re-bill under the approved number is refused, and there is exactly one posting;
- a manual line correction that keeps the original extracted row and source text;
- the optional Ollama request, with the HTTP call mocked.

The twelve industrial tests cover:

- each industrial sample raising exactly its issue and role, with the tolerance note and the unit conversion;
- the clean invoice posting itself with goods-receipt numbers in the CSV, the buyer's variance, the supplier request draft, hold and corrected copy;
- the duplicate under a new number, the partial delivery waiting for the goods-receipt export, and the wait expiring to the maintenance planner (with the clock fixed);
- a confirmed match and a superseded part becoming rules, and the next invoice matching on its own;
- XRechnung and ZUGFeRD reading, and refusing XML with a DOCTYPE, another seller or a credit note;
- the inbox folder filing every document, a broken ERP export keeping the previous data, overlapping exports counting a receipt once, and the contract-price and currency checks;
- a backup taken while the desk holds the ledger, and old backups pruned down to the number kept.

The access and deployment tests cover:

- `/health`, unknown host names and cross-site requests refused, and forwarded headers and the sign-in header trusted only from the configured proxy, with the signed-in name recorded in the history;
- the desk starting from environment variables alone, as it does in the container;
- the Dockerfile (pinned base, locked dependencies, non-root user, health check), `.dockerignore`, both compose files, `deploy/env.example` naming every setting the app and the server compose file read, and the CI and release workflows;
- `first-start.sh`, `deploy.sh` and `backup.sh`: valid bash, a full commit hash only, a backup before every deploy, and the registry token kept out of every file.

## Limits

- Text-based, unencrypted PDFs only, up to 30 pages and 5 MB. Scanned invoices need OCR first.
- One layout per supplier. Wrapped item descriptions, credit notes and fractional quantities need another workflow. Partial deliveries are handled in the industrial profile only.
- It has no logins of its own and no direct link to an accounting system; the export is a plain CSV. In a plant, the plant's proxy signs people in and the desk records who did what, but there are no roles or approval limits.
- The model suggestion needs a local Ollama install. Without it, the description-based matcher is used.

This is a portfolio project. The suppliers, plant, parts and orders are invented.
