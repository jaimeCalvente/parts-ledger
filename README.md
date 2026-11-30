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

## Tests

```bash
uv run ruff check .
uv run pytest -q
```

The four acceptance tests run the real HTTP server against a temporary database. They cover:

- field extraction from four sample PDFs (invoice number, PO, currency, and every code, quantity and unit price) and the exceptions each one should raise;
- the whole overcharge path: the variance is caught, approval and export are blocked, the invoice is held and replaced by the corrected copy, the catalogue match is confirmed, and approval produces a four-line CSV. Duplicate and re-saved uploads are recognised, a re-bill under the approved number is refused, and there is exactly one posting;
- a manual line correction that keeps the original extracted row and source text;
- the optional Ollama request, with the HTTP call mocked.

## Limits

- Text-based, unencrypted PDFs only, up to 30 pages and 5 MB. Scanned invoices need OCR first.
- One layout per supplier. Wrapped item descriptions, credit notes, fractional quantities and partial deliveries need another workflow.
- It is single-user and local, with no login and no direct link to an accounting system. The export is a plain CSV.
- The model suggestion needs a local Ollama install. Without it, the description-based matcher is used.

This is a portfolio project. The supplier, parts and orders are invented.
