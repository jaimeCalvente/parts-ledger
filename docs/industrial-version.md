# Industrial version: plan

Status: **approved on 2026-12-07, with the additions in "More realistic, less manual" below. Built on branch
`claude/industrial-version-22d5b8` (not committed yet); see the README section "Industrial version".**

## Goal

Parts Ledger today is a review desk for a small business: it reads each line of a supplier PDF, matches it to the
purchase order (PO) and the parts catalogue, and blocks approval until lines, PO and printed total agree.

The industrial version is the same desk for a manufacturing plant buying MRO spare parts (bearings, shaft seals,
geared motors, sensors, PLC I/O modules). It adds the checks a plant's accounts-payable team actually needs:
the goods receipt (three-way match), units of measure, superseded part numbers, surcharges, VAT, partial
deliveries and duplicates under a new invoice number.

The agency rule stays the core design rule: **clean cases go through automatically, anything uncertain goes to a
named person with the reason, and the tests prove both paths before go-live.**

## Who uses it in a plant

| Role | What they decide in the desk | Issues routed to them |
|---|---|---|
| AP clerk (Kreditorenbuchhaltung) | Owns the queue; posts or holds the invoice | Unreadable fields, totals and VAT, currency, duplicates, catalogue matches to confirm |
| Buyer (Einkauf) | Prices, contracts, extra charges | Price above PO or contract price, surcharges not on the PO, wrong part number, unit-of-measure mismatch |
| Maintenance planner (Instandhaltung) | Whether the parts arrived and are the right ones | Quantity billed above quantity received, superseded part numbers (does the replacement fit?) |

Each issue carries the role that has to clear it, so the clerk sees "waiting on buyer" instead of a bare red flag.
There is still one user and no login (see Limits): the role is a routing label, not a permission.

## Failure cases the industrial profile catches

Each one gets a sample PDF and a test.

1. **Price above the agreed price.** Unit price compared with the PO price. A configurable tolerance
   (default 0.00) decides what counts as a variance. If the PO price itself is above the frame-contract price
   in the catalogue, that is flagged to the buyer as well.
2. **Quantity billed above quantity received (three-way match).** Billed quantity is checked against goods
   receipts for that PO, minus what earlier approved invoices already billed. More than the open received
   quantity goes to the maintenance planner.
3. **Wrong or superseded part number.** A code that maps to a part not on the PO is a wrong part (buyer). A code
   that maps to a part marked `superseded_by` in the catalogue is flagged with the successor suggested; a person
   confirms (maintenance planner).
4. **Unit-of-measure mismatch.** The invoice line carries a unit (PCE, BX10, M …). The catalogue defines the
   conversions per part (for example a shaft seal: `PCE=1;BX10=10`). A known conversion is applied and shown,
   and the line stays clean if the converted numbers match. An unknown unit for that part, or a price billed per
   box on a quantity in pieces (the classic 10× overcharge), is flagged.
5. **Surcharges not on the PO.** Freight, express and alloy/metal surcharge lines are recognised by supplier code.
   A charge the PO allows up to a cap passes; anything else, or above the cap, goes to the buyer.
6. **Duplicate invoice.** Already handled: identical bytes are a duplicate, and a different bill under an
   approved invoice number is refused. New: the same PO and the same billed lines under a **different** invoice
   number is flagged as a possible duplicate of the earlier one and cannot be auto-approved.
7. **Partial deliveries across several invoices.** A PO delivered in two goods receipts and billed in two
   invoices reconciles per invoice against what is received and not yet billed. The second invoice fails if it
   bills more than is left.
8. **Currency and VAT.** Invoice currency must equal the PO and workspace currency (already checked). New: the
   printed VAT must equal the configured rate on the net total (19 % in the samples, rounded half-up to the
   cent), and the printed gross must equal net + VAT. Reverse-charge suppliers from other EU states get their own
   workspace with rate 0.

Unchanged checks still apply: unreadable quantity or price, missing code or description, a PO item never billed,
the recomputed lines not matching the printed net total.

## How uncertain cases go to a person

- **Auto-approval only for clean invoices.** With `auto_approve` on (industrial demo default), an invoice whose
  every line and header check passes is approved on upload, with the history entry "Approved automatically:
  clean three-way match" and `approved_by: system`. Everything else stays in review with its issues and roles.
- **What counts as uncertain, not clean:** a catalogue match proposed by the description matcher or the local
  model, a superseded part, an unknown unit, any variance outside tolerance, a surcharge not covered by the PO, a
  possible duplicate, a VAT or total mismatch, a header field that was corrected by hand.
- **Extraction must vouch for itself.** Auto-approval needs the PDF's printed line count and net total to match
  the extraction (industrial layouts must configure both). Without them, the human row count stays required, as
  it is in the small-business live mode today.
- **Manual approval of a flagged invoice** stays possible only after each issue is cleared (fix the line, confirm
  the match, or hold and load the supplier's corrected copy), as today.

## Data model and samples

What changes (industrial profile only; existing files keep working):

- **Workspace JSON:** `"profile": "industrial"`, plus `receipts` (path), `vat_rate`, `price_tolerance`,
  `auto_approve`, `charges` (supplier code → charge type), and layout entries for a `uom` column and the
  `vat_amount` / `gross_total` / `line_count` fields. German number format (`1.234,56`) is already supported.
- **Catalogue CSV:** optional columns `units` (`PCE=1;BX10=10`), `superseded_by` and `contract_price`.
- **Orders JSON:** a PO may be the old `{part: [qty, price]}` or `{"lines": {part: [qty, price, unit]},
  "charges": {"FREIGHT": "max amount"}}`.
- **Goods receipts JSON (new):** `{"GR-…": {"po": "…", "date": "…", "lines": {part: qty in base unit}}}`.
- **Ledger:** no new table. Previously billed quantities are summed from approved invoices for the same PO.
  The approved invoice keeps the GR numbers and conversions it was matched against. The CSV export adds unit,
  base quantity, line type (part or charge), VAT and gross for the industrial profile.

Samples (deterministic, built by `make_samples.py`, EUR, German number format), from the fictional supplier
**Brennwald Industrietechnik GmbH** to the fictional plant **Talbach Verpackungswerke GmbH** (packaging):

| Sample | What it shows | Expected result |
|---|---|---|
| i01 clean | Lines match PO and goods receipt, VAT correct | Auto-approved |
| i02 price above PO | Ball bearings billed 18,90 vs 17,40 agreed | Buyer |
| i03 corrected copy | Supplier's credit-corrected i02 | Clean after hold and replace |
| i04 above received | 12 sensors billed, 10 received | Maintenance planner |
| i05 superseded part | Old PLC input module number billed | Maintenance planner confirms successor |
| i06 unit mismatch | 50 PCE seals billed at the box price | Buyer |
| i07 surcharges | Freight within the PO cap, alloy surcharge not on PO | Buyer (alloy only) |
| i08 duplicate | Same bill as i01 under a new number | AP clerk, possible duplicate |
| i09/i10 partial | Geared motors: 2 received and billed, then 1 received but 2 billed | First auto-approved, second to maintenance |
| i11 VAT error | VAT printed at the wrong amount | AP clerk |

What stays the same: PDF extraction by supplier layout, the SQLite ledger and its three states, hold and replace
under the same invoice number, the source-digest guard on every action, the posting snapshot, the local-only
server, the optional Ollama suggestion, and the small-business demo with its existing tests (they must still pass
unchanged).

## One codebase, profile switch

One codebase (preferred). The profile comes from the workspace JSON (`"profile": "industrial"`; missing means
`small-business`). The demo takes it on the command line: `uv run app.py --demo industrial`, with its own demo
database. The industrial checks live in a separate module (`industrial.py`) called from `review()`, so the
small-business path stays as it is and a client kit can ship either profile. The desk shows the extra columns
(unit, received, open to bill) and role labels only when the profile is industrial.

## More realistic, less manual (added 2026-12-07)

Agreed with the user before building. These change where invoices and data come from, and how often a person is
asked.

1. **Invoices arrive by themselves.** A watched inbox folder (`inbox` in the workspace): every PDF or XML dropped
   there is loaded, then moved to `processed/`, or to `rejected/` with a text file giving the reason. A mail rule or
   scanning service on the client side fills the folder; the desk never needs mail passwords.
2. **E-invoices.** XRechnung and ZUGFeRD/Factur-X are read from their structured XML (CII or UBL syntax), either
   as a plain `.xml` upload or embedded in a ZUGFeRD PDF. No layout setup and no text extraction for those
   suppliers. The seller must be the workspace supplier. XML with a DOCTYPE is refused.
3. **The plant's own ERP exports.** Purchase-order lines and goods receipts come from semicolon-separated CSV
   exports with German headers and decimal commas; a column mapping in the workspace says which column is which.
   Goods receipts can be several files (a glob), so a daily export simply adds a file. The desk reloads when a
   file changes.
4. **Invoice before goods receipt.** If the only problem is that the goods have not been received yet (and the
   order covers the quantity), the invoice gets the status **Waiting for goods receipt**. It is checked again
   whenever a new receipts export arrives and is approved automatically if it is then clean. After `gr_wait_days`
   (5 in the demo) it goes to the maintenance planner.
5. **Remembered decisions.** When a person confirms which catalogue part a supplier code means (including the
   successor of a superseded part), that is saved as a rule for this workspace and applied to later invoices.
   The history records the rule.
6. **Tolerances.** Per line, a price difference within `price_tolerance` (demo: 1 % and at most 5,00 EUR) passes
   with a note; billing below the PO price passes with a note when `accept_underbilling` is on. Values come from
   the client's AP policy.
7. **Supplier request draft.** For an invoice with supplier-side issues, the desk drafts a German request for a
   credit note or corrected invoice, listing each difference. A person copies and sends it; the desk sends nothing.
8. **Early-payment discount (Skonto).** The discount rate and deadline are read from the PDF payment terms or the
   XRechnung `#SKONTO#` convention. Open invoices are sorted by discount deadline, and the amount at stake is shown.

Changes to the sample set: i04 now shows the wait (12 billed, 10 received, 12 ordered: it waits, then goes to the
maintenance planner after 5 days); i10 waits until the bundled goods-receipt export "arrives" and is then approved
automatically; added i12 (XRechnung UBL `.xml`, clean, with Skonto) and i13 (ZUGFeRD PDF with embedded CII XML,
alloy surcharge not on the PO). The learned-rule case is covered by a test.

Still later: role work lists and logins, approval limits, a live ERP connection, reading a mailbox directly, and
export formats for a specific accounting system.

## Tests

In the existing style (real HTTP server, temporary database, `uv run ruff check .` and `uv run pytest -q`):
extraction of every industrial sample; each failure case above raises exactly its issue and role and is not
auto-approved; the clean sample is auto-approved and exports once; partial invoices reconcile in sequence;
hold-and-replace works in the industrial profile; the small-business tests unchanged.

## Limits (not in this version)

- No ERP connection: orders, receipts and catalogue are files, as now. An SAP/ERP export adapter is a separate job.
- Single user, no login or approval limits per role; the role is a label, not an access control.
- No credit notes, no price units (per 100), no fractional quantities, no multi-currency conversion,
  no scanned PDFs (OCR).
- The tolerance and VAT rules are configuration; their values must come from the client's AP policy.

## Decision for the user: public or private

The GitHub repo `jaimeCalvente/parts-ledger` is **public under MIT**, while the agency's commercial kits are
private and proprietary. If this branch is merged and pushed, the industrial version becomes public under MIT too.
Options: keep it public as a portfolio showcase, or keep the industrial profile in a private repo or kit and leave
only the small-business version public. Nothing here changes visibility or the licence, and nothing is pushed.
