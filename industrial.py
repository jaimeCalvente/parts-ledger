"""Industrial profile: ERP exports, e-invoices and the three-way match for MRO spare parts.

The functions here are pure: app.py passes in the workspace profile, the loaded master data and the
ledger context (what earlier approved invoices already billed), and gets back plain dicts.
"""
import csv
import glob
import re
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path
from xml.etree import ElementTree

from pypdf.errors import PyPdfError

CENT = Decimal("0.01")
AP, BUYER, MAINTENANCE = "AP clerk", "Buyer", "Maintenance planner"
ROUTES = (
    ("Superseded part number", MAINTENANCE),
    ("Billed above quantity received", MAINTENANCE),
    ("Billed above quantity ordered", BUYER),
    ("Part not on PO", BUYER),
    ("Unit price", BUYER),
    ("Unit of measure", BUYER),
    ("PO price above contract price", BUYER),
    ("Surcharge", BUYER),
)
EINVOICE_ATTACHMENTS = {"factur-x.xml", "zugferd-invoice.xml", "xrechnung.xml"}
SKONTO = re.compile(r"#SKONTO#TAGE=([0-9]{1,3})#PROZENT=([0-9]{1,2}(?:\.[0-9]{1,2})?)#")


class InvoiceError(ValueError):
    """The document cannot be read as an invoice for this workspace."""


def route(issue):
    return next((role for prefix, role in ROUTES if issue.startswith(prefix)), AP)


def money(value):
    return str(Decimal(value).quantize(CENT, ROUND_HALF_UP))


# --- Master data ---------------------------------------------------------------------------------------------

def erp_number(text, erp, decimal=False, signed=False):
    """Parse a number from a German ERP export: '1.234,50', '12', '-2'."""
    value = (text or "").strip().replace(erp.get("thousands_separator", "."), "")
    value = value.replace(erp.get("decimal_separator", ","), ".")
    pattern = r"-?[0-9]{1,9}(?:\.[0-9]{1,4})?" if signed else r"[0-9]{1,9}(?:\.[0-9]{1,4})?"
    if not re.fullmatch(pattern, value):
        return None
    number = Decimal(value)
    if decimal:
        return number
    return int(number) if number == number.to_integral_value() else None


def read_export(path, erp, columns):
    with Path(path).open(encoding=erp.get("encoding", "utf-8-sig"), newline="") as file:
        reader = csv.DictReader(file, delimiter=erp.get("delimiter", ";"))
        missing = [column for column in columns.values() if column not in (reader.fieldnames or [])]
        if missing:
            raise ValueError(f"{Path(path).name} lacks the columns {', '.join(missing)}.")
        for number, row in enumerate(reader, 2):
            yield number, {key: (row[column] or "").strip() for key, column in columns.items()}


def load_catalogue(path):
    catalogue, aliases = {}, {}
    with Path(path).open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        if not {"part", "description", "units"}.issubset(reader.fieldnames or []):
            raise ValueError("The industrial catalogue needs part, description and units columns.")
        for index, row in enumerate(reader, 2):
            part = (row["part"] or "").strip()
            description = (row["description"] or "").strip()
            if not part or not description or part in catalogue:
                raise ValueError(f"Catalogue row {index} has an empty or duplicate part or no description.")
            units = {}
            for item in (row["units"] or "").split(";"):
                unit, _, factor = item.partition("=")
                if not re.fullmatch(r"[A-Z0-9]{1,6}", unit.strip()) or not factor.strip().isdigit() or int(factor) < 1:
                    raise ValueError(f"Catalogue row {index}: write units as PCE=1;BX=10.")
                units[unit.strip()] = int(factor)
            base = [unit for unit, factor in units.items() if factor == 1]
            if len(base) != 1:
                raise ValueError(f"Catalogue row {index} needs exactly one base unit with factor 1.")
            contract = (row.get("contract_price") or "").strip()
            try:
                contract_price = Decimal(contract) if contract else None
            except InvalidOperation:
                raise ValueError(f"Catalogue row {index} has an invalid contract price.") from None
            catalogue[part] = {
                "part": part, "description": description, "units": units, "base": base[0],
                "superseded_by": (row.get("superseded_by") or "").strip() or None, "contract_price": contract_price,
            }
            for label in [part, *(row.get("aliases") or "").split(";")]:
                alias = label.strip().casefold()
                if alias and aliases.setdefault(alias, part) != part:
                    raise ValueError(f"Catalogue alias {label!r} maps to more than one part.")
    for part, entry in catalogue.items():
        if entry["superseded_by"] and entry["superseded_by"] not in catalogue:
            raise ValueError(f"{part} is superseded by {entry['superseded_by']}, which is not in the catalogue.")
    if not catalogue:
        raise ValueError("The catalogue must have at least one part.")
    return catalogue, aliases


def load_orders(path, erp, catalogue, charge_types, currency):
    orders = {}
    for number, row in read_export(path, erp, erp["orders"]):
        po = row["po"].upper()
        if not po:
            raise ValueError(f"PO export row {number} has no purchase order number.")
        order = orders.setdefault(po, {"currency": row.get("currency") or currency, "lines": {}, "charges": {}})
        if (row.get("currency") or currency) != order["currency"]:
            raise ValueError(f"PO {po} mixes currencies.")
        price = erp_number(row["price"], erp, decimal=True)
        if price is None or price != price.quantize(CENT):
            raise ValueError(f"PO export row {number} needs a price with up to two decimals.")
        if row["part"] in charge_types:
            order["charges"][row["part"]] = price
            continue
        entry = catalogue.get(row["part"])
        quantity = erp_number(row["quantity"], erp)
        unit = row["unit"].upper()
        if not entry or quantity is None or unit not in entry["units"]:
            raise ValueError(f"PO export row {number} uses an unknown part, quantity or unit for {row['part']!r}.")
        if row["part"] in order["lines"]:
            raise ValueError(f"PO {po} lists {row['part']} twice. Merge the lines in the export.")
        order["lines"][row["part"]] = {"qty": quantity, "unit": unit, "price": price}
    if not orders:
        raise ValueError("The purchase order export has no lines.")
    return orders


def load_receipts(paths, erp, catalogue, orders, date_format):
    receipts, seen = {}, {}
    for path in paths:
        for number, row in read_export(path, erp, erp["receipts"]):
            po, part = row["po"].upper(), row["part"]
            if po not in orders or part not in catalogue:
                continue  # A plant-wide export also lists other suppliers' orders.
            quantity = erp_number(row["quantity"], erp, signed=True)
            unit = (row.get("unit") or catalogue[part]["base"]).upper()
            if quantity is None or unit not in catalogue[part]["units"]:
                raise ValueError(f"{Path(path).name} row {number} has an unreadable quantity or unit.")
            key = (row["document"], po, part)
            qty_base = quantity * catalogue[part]["units"][unit]
            if key in seen:
                if seen[key] != qty_base:
                    raise ValueError(f"Goods receipt {row['document']} appears twice with different quantities.")
                continue  # The same receipt in two overlapping daily exports counts once.
            seen[key] = qty_base
            try:
                posted = parse_date(row["date"], date_format)
            except ValueError:
                raise ValueError(f"{Path(path).name} row {number} has an unreadable date.") from None
            receipts.setdefault(po, {}).setdefault(part, []).append(
                {"document": row["document"], "date": posted, "qty": qty_base})
    return receipts


def receipt_paths(base, patterns):
    found = set()
    for pattern in patterns:
        found.update(Path(path) for path in glob.glob(str(Path(base) / pattern)))
    return sorted(found)


def sources(profile, base, extra_receipts=()):
    patterns = profile["receipts"] if isinstance(profile["receipts"], list) else [profile["receipts"]]
    return [Path(base) / profile["catalogue"], Path(base) / profile["orders"],
            *receipt_paths(base, [*patterns, *extra_receipts])]


def signature(paths):
    result = []
    for path in paths:
        try:
            stat = Path(path).stat()
            result.append((str(path), stat.st_mtime_ns, stat.st_size))
        except OSError:
            result.append((str(path), None, None))
    return tuple(result)


def load(profile, base, extra_receipts=()):
    for key in ("erp", "receipts", "vat_rate"):
        if key not in profile:
            raise ValueError(f"Set {key} in the industrial workspace.")
    erp = profile["erp"]
    for table, keys in (("orders", ("po", "part", "quantity", "unit", "price")),
                        ("receipts", ("document", "po", "part", "quantity", "date"))):
        if not isinstance(erp.get(table), dict) or not set(keys).issubset(erp[table]):
            raise ValueError(f"Map the columns {', '.join(keys)} under erp.{table}.")
    Decimal(str(profile["vat_rate"]))
    paths = sources(profile, base, extra_receipts)
    catalogue, aliases = load_catalogue(paths[0])
    charge_types = set(profile.get("charges", {}).values())
    orders = load_orders(paths[1], erp, catalogue, charge_types, profile["currency"])
    receipts = load_receipts(paths[2:], erp, catalogue, orders, erp.get("date_format", "%d.%m.%Y"))
    return {"catalogue": catalogue, "aliases": aliases, "orders": orders, "receipts": receipts,
            "signature": signature(paths)}


def parse_date(text, date_format):
    return datetime.strptime(text.strip(), date_format).date().isoformat()


# --- E-invoices (XRechnung, ZUGFeRD / Factur-X) ----------------------------------------------------------------

def _local(tag):
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _child(element, *names):
    for name in names:
        if element is None:
            return None
        element = next((item for item in element if _local(item.tag) == name), None)
    return element


def _children(element, name):
    return [] if element is None else [item for item in element if _local(item.tag) == name]


def _text(element, *names):
    node = _child(element, *names) if names else element
    return node.text.strip() if node is not None and node.text and node.text.strip() else None


def _amount(text):
    """An XML amount as a two-decimal string, or None if it needs more precision."""
    try:
        value = Decimal(text)
    except (InvalidOperation, TypeError):
        return None
    if not value.is_finite() or value < 0 or value != value.quantize(CENT) or value >= 10 ** 9:
        return None
    return str(value.quantize(CENT))


def _quantity(text):
    try:
        value = Decimal(text)
    except (InvalidOperation, TypeError):
        return None
    if not value.is_finite() or value < 0 or value != value.to_integral_value() or value >= 10 ** 9:
        return None
    return int(value)


def _unit_price(price, basis):
    try:
        value = Decimal(price) / Decimal(basis or "1")
    except (InvalidOperation, TypeError, ZeroDivisionError):
        return None
    return _amount(value)


def find_attachment(reader):
    """The e-invoice XML embedded in a ZUGFeRD / Factur-X PDF, if there is one."""
    try:
        attachments = reader.attachments
        for name in attachments:
            if name.casefold() in EINVOICE_ATTACHMENTS:
                return attachments[name][0]
    except (PyPdfError, ValueError, KeyError, TypeError, AttributeError, IndexError):  # Damaged name tree: plain PDF.
        return None
    return None


def parse_einvoice(blob, profile):
    head = blob[:4096].lower()
    if b"<!doctype" in head or b"<!entity" in blob.lower():
        raise InvoiceError("XML with a DOCTYPE or entities is not accepted.")
    try:
        root = ElementTree.fromstring(blob)
    except ElementTree.ParseError as error:
        raise InvoiceError("The e-invoice XML could not be read.") from error
    kind = _local(root.tag)
    if kind == "CrossIndustryInvoice":
        fields = _cii(root)
    elif kind == "Invoice":
        fields = _ubl(root)
    elif kind == "CreditNote":
        raise InvoiceError("Credit notes are not handled by the desk yet. Book them in the ERP.")
    else:
        raise InvoiceError("This XML is not an XRechnung or ZUGFeRD invoice.")
    if (fields.pop("seller") or "").casefold() != profile["supplier"].casefold():
        raise InvoiceError(f"This e-invoice is not from {profile['supplier']}.")
    if fields.pop("type") not in (None, "380"):
        raise InvoiceError("Only commercial invoices (type 380) are handled. Book other documents in the ERP.")
    if not fields["number"]:
        raise InvoiceError("An invoice number is required to identify the document.")
    codes = {key.upper(): value for key, value in profile.get("unit_codes", {}).items()}
    for line in fields["lines"]:
        if line.get("uom"):
            line["uom"] = codes.get(line["uom"].upper(), line["uom"].upper())
    terms = fields.pop("terms") or ""
    match = SKONTO.search(terms)
    if match and fields["invoice_date"]:
        until = date.fromisoformat(fields["invoice_date"]) + timedelta(days=int(match[1]))
        fields["discount"] = {"percent": str(Decimal(match[2]).quantize(CENT)), "until": until.isoformat()}
    fields["po"] = (fields["po"] or "").upper() or None
    fields["verified"] = True
    if not fields["lines"]:
        raise InvoiceError("The e-invoice has no lines.")
    return fields


def _iso(text):
    text = (text or "").strip()
    if re.fullmatch(r"[0-9]{8}", text):
        return f"{text[:4]}-{text[4:6]}-{text[6:]}"
    return text if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", text) else None


def _charge_line(code, reason, amount, number):
    return {"code": code or reason or "", "description": reason or code or "", "qty": 1, "unit": _amount(amount),
            "uom": None, "page": 1, "source": f"Document charge {number}: {code or ''} | {reason or ''} | {amount}"}


def _cii(root):
    document = _child(root, "ExchangedDocument")
    transaction = _child(root, "SupplyChainTradeTransaction")
    agreement = _child(transaction, "ApplicableHeaderTradeAgreement")
    settlement = _child(transaction, "ApplicableHeaderTradeSettlement")
    guideline = _text(root, "ExchangedDocumentContext", "GuidelineSpecifiedDocumentContextParameter", "ID") or ""
    currency = _text(settlement, "InvoiceCurrencyCode")
    lines = []
    for item in _children(transaction, "IncludedSupplyChainTradeLineItem"):
        price = _child(item, "SpecifiedLineTradeAgreement", "NetPriceProductTradePrice")
        quantity = _child(item, "SpecifiedLineTradeDelivery", "BilledQuantity")
        code = _text(item, "SpecifiedTradeProduct", "SellerAssignedID") or ""
        name = _text(item, "SpecifiedTradeProduct", "Name") or ""
        line_id = _text(item, "AssociatedDocumentLineDocument", "LineID") or str(len(lines) + 1)
        lines.append({
            "code": code, "description": name, "qty": _quantity(_text(quantity)),
            "unit": _unit_price(_text(price, "ChargeAmount"), _text(price, "BasisQuantity")),
            "uom": quantity.get("unitCode") if quantity is not None else None, "page": 1,
            "source": f"Line {line_id}: {code} | {name} | {_text(quantity)} {quantity.get('unitCode') if quantity is not None else ''}"
                      f" x {_text(price, 'ChargeAmount')} {currency or ''}",
        })
    for number, charge in enumerate(_children(settlement, "SpecifiedTradeAllowanceCharge"), 1):
        if (_text(charge, "ChargeIndicator", "Indicator") or "").lower() != "true":
            raise InvoiceError("Allowances (discounts) in e-invoices are not handled yet. Review this invoice in the ERP.")
        lines.append(_charge_line(_text(charge, "ReasonCode"), _text(charge, "Reason"),
                                  _text(charge, "ActualAmount"), number))
    summary = _child(settlement, "SpecifiedTradeSettlementHeaderMonetarySummation")
    vat = next((_text(node) for node in _children(summary, "TaxTotalAmount")
                if node.get("currencyID") in (None, currency)), None)
    return {
        "number": _text(document, "ID"), "type": _text(document, "TypeCode"),
        "invoice_date": _iso(_text(document, "IssueDateTime", "DateTimeString")),
        "po": _text(agreement, "BuyerOrderReferencedDocument", "IssuerAssignedID"),
        "seller": _text(agreement, "SellerTradeParty", "Name"), "currency": currency, "lines": lines,
        "terms": _text(settlement, "SpecifiedTradePaymentTerms", "Description"),
        "stated_total": _amount(_text(summary, "TaxBasisTotalAmount")), "vat": _amount(vat),
        "gross": _amount(_text(summary, "GrandTotalAmount")),
        "format": "XRechnung (CII)" if "xrechnung" in guideline.lower() else "ZUGFeRD / Factur-X (CII)",
    }


def _ubl(root):
    currency = _text(root, "DocumentCurrencyCode")
    lines = []
    for item in _children(root, "InvoiceLine"):
        quantity = _child(item, "InvoicedQuantity")
        code = _text(item, "Item", "SellersItemIdentification", "ID") or ""
        name = _text(item, "Item", "Name") or ""
        price = _text(item, "Price", "PriceAmount")
        lines.append({
            "code": code, "description": name, "qty": _quantity(_text(quantity)),
            "unit": _unit_price(price, _text(item, "Price", "BaseQuantity")),
            "uom": quantity.get("unitCode") if quantity is not None else None, "page": 1,
            "source": f"Line {_text(item, 'ID')}: {code} | {name} | {_text(quantity)} "
                      f"{quantity.get('unitCode') if quantity is not None else ''} x {price} {currency or ''}",
        })
    for number, charge in enumerate(_children(root, "AllowanceCharge"), 1):
        if (_text(charge, "ChargeIndicator") or "").lower() != "true":
            raise InvoiceError("Allowances (discounts) in e-invoices are not handled yet. Review this invoice in the ERP.")
        lines.append(_charge_line(_text(charge, "AllowanceChargeReasonCode"), _text(charge, "AllowanceChargeReason"),
                                  _text(charge, "Amount"), number))
    party = _child(root, "AccountingSupplierParty", "Party")
    totals = _child(root, "LegalMonetaryTotal")
    customization = _text(root, "CustomizationID") or ""
    return {
        "number": _text(root, "ID"), "type": _text(root, "InvoiceTypeCode"),
        "invoice_date": _iso(_text(root, "IssueDate")), "po": _text(root, "OrderReference", "ID"),
        "seller": _text(party, "PartyLegalEntity", "RegistrationName") or _text(party, "PartyName", "Name"),
        "currency": currency, "lines": lines, "terms": _text(root, "PaymentTerms", "Note"),
        "stated_total": _amount(_text(totals, "TaxExclusiveAmount")), "vat": _amount(_text(root, "TaxTotal", "TaxAmount")),
        "gross": _amount(_text(totals, "TaxInclusiveAmount")),
        "format": "XRechnung (UBL)" if "xrechnung" in customization.lower() else "UBL e-invoice",
    }


def annotate(fields, data, profile):
    """Mark surcharge lines and resolve catalogue parts for freshly extracted lines."""
    charges = {key.casefold(): value for key, value in profile.get("charges", {}).items()}
    for line in fields["lines"]:
        charge = charges.get((line["code"] or "").casefold()) or charges.get((line["description"] or "").casefold())
        line["charge"] = charge
        line["part"] = None if charge else data["aliases"].get((line["code"] or "").casefold())
    return fields


# --- The review ------------------------------------------------------------------------------------------------

REVIEW_KEYS = ("lines", "header_issues", "header_routes", "reconciled", "po_total", "total", "net", "incomplete",
               "ready", "waiting_until", "waiting_on", "vat_expected", "discount_amount")


def review(invoice, data, profile, context=None, today=None, suggest=None):
    """Check an invoice against PO, goods receipts, catalogue, tolerances and VAT. Mutates and returns it."""
    if invoice.get("status") == "Approved" and invoice.get("approved_review"):
        invoice.update({key: value for key, value in invoice["approved_review"].items()})
        return invoice
    context = context or {}
    invoiced = context.get("invoiced", {})
    catalogue = data["catalogue"]
    order = data["orders"].get(invoice.get("po") or "")
    receipts = data["receipts"].get(invoice.get("po") or "", {})
    currency = profile["currency"]
    tolerance = profile.get("price_tolerance", {})
    percent = Decimal(str(tolerance.get("percent", "0")))
    ceiling = Decimal(str(tolerance.get("amount", "0")))
    header = []
    if not order:
        header.append("Select a known purchase order")
    if invoice.get("currency") != currency or (order and order["currency"] != currency):
        header.append(f"Invoice currency must match the {currency} purchase order")
    parts = [line.get("part") for line in invoice["lines"] if line.get("part")]
    total = variance = Decimal(0)
    incomplete = False
    reconciled = 0
    for line in invoice["lines"]:
        issues, notes = [], []
        qty, unit = line.get("qty"), line.get("unit")
        billed = qty * Decimal(unit) if qty is not None and unit is not None else None
        if billed is None:
            incomplete = True
        else:
            total += billed
        expected = difference = received = open_qty = qty_base = po_part = suggestion = None
        if not line.get("description"):
            issues.append("Description missing")
        if not line.get("code"):
            issues.append("Supplier code missing")
        if qty is None:
            issues.append("Quantity unreadable")
        if unit is None:
            issues.append("Unit price unreadable")
        charge = line.get("charge")
        if charge:
            cap = order["charges"].get(charge) if order else None
            if cap is None:
                issues.append(f"Surcharge not on PO: {charge.lower().replace('_', ' ')}")
            else:
                expected = [1, money(cap), "cap"]
                if billed is not None and billed > cap:
                    issues.append("Surcharge above PO allowance")
                    difference = billed - cap
                elif billed is not None:
                    difference = Decimal(0)
                    notes.append(f"Within the PO allowance of {money(cap)}")
        else:
            part = line.get("part")
            entry = catalogue.get(part)
            if line.get("learned"):
                notes.append("Matched by a saved rule")
            if not entry:
                issues.append("Confirm catalogue match")
                suggestion = suggest(line.get("description") or "") if suggest else None
            else:
                successor = entry["superseded_by"]
                if successor:
                    issues.append(f"Superseded part number: replaced by {successor}")
                    suggestion = successor
                lines_on_po = order["lines"] if order else {}
                po_part = part if part in lines_on_po else successor if successor in lines_on_po else None
                if order and not po_part:
                    issues.append("Part not on PO")
                elif parts.count(part) > 1:
                    issues.append("Part mapped more than once")
            if po_part:
                po_line, po_entry = order["lines"][po_part], catalogue[po_part]
                units = entry["units"]
                uom = (line.get("uom") or "").upper() or (entry["base"] if len(units) == 1 else None)
                expected = [po_line["qty"], money(po_line["price"]), po_line["unit"]]
                po_factor = po_entry["units"][po_line["unit"]]
                if uom is None:
                    issues.append("Unit of measure unreadable")
                elif uom not in units:
                    issues.append(f"Unit of measure {uom} not defined for {part}")
                elif qty is not None:
                    qty_base = qty * units[uom]
                    before = invoiced.get(po_part, 0)
                    ordered = po_line["qty"] * po_factor
                    received = sum(receipt["qty"] for receipt in receipts.get(po_part, []))
                    open_qty = received - before
                    if qty_base > ordered - before:
                        issues.append("Billed above quantity ordered")
                    elif qty_base > open_qty:
                        issues.append("Billed above quantity received")
                    if uom != po_line["unit"] and qty_base % po_factor == 0:
                        notes.append(f"{qty} {uom} = {qty_base // po_factor} {po_line['unit']}")
                    if billed is not None:
                        expected_amount = (qty_base * po_line["price"] / po_factor).quantize(CENT, ROUND_HALF_UP)
                        difference = billed - expected_amount
                        if uom != po_line["unit"] and units[uom] != po_factor and Decimal(unit) == po_line["price"]:
                            issues.append(f"Unit of measure mismatch: priced per {po_line['unit']}, billed per {uom}")
                        elif difference:
                            limit = min(expected_amount * percent / 100, ceiling).quantize(CENT, ROUND_HALF_UP)
                            if abs(difference) <= limit:
                                notes.append(f"Price within tolerance ({'+' if difference > 0 else ''}{money(difference)})")
                            elif difference < 0 and profile.get("accept_underbilling"):
                                notes.append(f"Billed below PO price ({money(difference)})")
                            else:
                                issues.append("Unit price above PO" if difference > 0 else "Unit price below PO")
                contract = po_entry["contract_price"]
                if contract is not None and po_line["price"] / po_factor > contract:
                    issues.append(f"PO price above contract price {money(contract)}")
        if difference is not None:
            variance += difference
        line.update(
            issues=issues, routes=[route(issue) for issue in issues], notes=notes, suggestion=suggestion,
            expected=expected, billed=money(billed) if billed is not None else None,
            variance=money(difference) if difference is not None else None, received=received,
            open_qty=open_qty, qty_base=qty_base, po_part=po_part,
            waitable=issues == ["Billed above quantity received"],
            receipts=sorted(receipt["document"] for receipt in receipts.get(po_part, [])) if po_part else [],
        )
        reconciled += not issues
    stated = invoice.get("stated_total")
    if stated is not None and (incomplete or total != Decimal(stated)):
        header.append("Recomputed lines must equal the printed net total")
    net_total = Decimal(stated) if stated is not None else total
    rate = Decimal(str(profile["vat_rate"]))
    vat_expected = (net_total * rate / 100).quantize(CENT, ROUND_HALF_UP)
    if invoice.get("vat") is None:
        header.append("VAT amount missing")
    else:
        if Decimal(invoice["vat"]) != vat_expected:
            header.append(f"VAT does not match {rate.normalize()} % of the net total ({money(vat_expected)} expected)")
        if invoice.get("gross") is None:
            header.append("Gross total missing")
        elif Decimal(invoice["gross"]) != net_total + Decimal(invoice["vat"]):
            header.append("Gross total does not equal net plus VAT")
    for number in context.get("duplicates", []):
        header.append(f"Possible duplicate of invoice {number}")
    lines = invoice["lines"]
    waiting_until = None
    if lines and not header and any(line["waitable"] for line in lines) and all(
            line["waitable"] or not line["issues"] for line in lines) and invoice.get("received_at"):
        deadline = date.fromisoformat(invoice["received_at"][:10]) + timedelta(days=int(profile.get("gr_wait_days", 0)))
        if today is None or today < deadline:
            waiting_until = deadline.isoformat()
    discount = invoice.get("discount")
    gross = invoice.get("gross")
    invoice.update(
        header_issues=header, header_routes=[route(issue) for issue in header], reconciled=reconciled,
        po_total=money(sum((line["qty"] * line["price"] for line in order["lines"].values()), Decimal(0)))
        if order else "0.00",
        total=money(total), net=money(variance), incomplete=incomplete, vat_expected=money(vat_expected),
        ready=reconciled == len(lines) and not header and bool(lines), waiting_until=waiting_until,
        waiting_on=sorted({*(role for line in lines for role in line["routes"]), *(route(issue) for issue in header)}),
        discount_amount=money(Decimal(gross) * Decimal(discount["percent"]) / 100) if discount and gross else None,
    )
    return invoice


def billed_signature(invoice):
    """What makes two invoices with different numbers the same bill."""
    return (invoice.get("po"), invoice.get("stated_total"),
            sorted((line.get("code") or "", line.get("qty"), line.get("unit")) for line in invoice["lines"]))


# --- Posting and the supplier request --------------------------------------------------------------------------

def posting_rows(invoice, approved_by):
    header = ["invoice_number", "purchase_order", "currency", "line_number", "line_type", "part", "supplier_code",
              "quantity", "unit", "base_quantity", "unit_price", "line_total", "goods_receipts", "net_total", "vat",
              "gross_total", "approved_by"]
    rows = [header]
    for number, line in enumerate(invoice["lines"], 1):
        rows.append([
            invoice["number"], invoice["po"], invoice["currency"], number, "charge" if line.get("charge") else "part",
            line.get("charge") or line.get("po_part") or line.get("part"), line["code"], line["qty"], line.get("uom") or "",
            line.get("qty_base") if line.get("qty_base") is not None else "", line["unit"], line["billed"],
            ";".join(line.get("receipts", [])), invoice.get("stated_total") or invoice["total"], invoice.get("vat"),
            invoice.get("gross"), approved_by,
        ])
    return rows


def german_amount(value):
    text = f"{Decimal(value):,.2f}"
    return text.replace(",", "X").replace(".", ",").replace("X", ".")


SUPPLIER_FACING = ("Unit price above PO", "Unit of measure", "Surcharge", "Billed above quantity", "Superseded part",
                   "Part not on PO", "VAT", "Gross total", "Recomputed lines", "Possible duplicate")


def supplier_request(invoice, profile):
    """A German draft asking the supplier for a credit note or corrected invoice. Never sent by the desk."""
    currency = invoice.get("currency") or profile["currency"]
    points = []
    for number, line in enumerate(invoice["lines"], 1):
        for issue in line["issues"]:
            if not issue.startswith(SUPPLIER_FACING):
                continue
            label = f"Pos. {number} ({line['code']}, {line['description']})"
            if issue.startswith("Unit price above PO") and line.get("expected"):
                points.append(f"{label}: berechnet {line['qty']} {line.get('uom') or ''} zu {german_amount(line['unit'])} "
                              f"{currency}, vereinbart {german_amount(line['expected'][1])} {currency} je "
                              f"{line['expected'][2]} (Differenz {german_amount(line['variance'])} {currency}).")
            elif issue.startswith("Unit of measure mismatch") and line.get("expected"):
                points.append(f"{label}: {line['qty']} {line.get('uom')} zum Preis je {line['expected'][2]} berechnet "
                              f"({german_amount(line['unit'])} {currency}). Bitte Mengeneinheit bzw. Preis korrigieren.")
            elif issue.startswith("Surcharge not on PO"):
                points.append(f"{label}: Dieser Zuschlag über {german_amount(line['billed'])} {currency} ist in "
                              "unserer Bestellung nicht vereinbart.")
            elif issue.startswith("Surcharge above"):
                points.append(f"{label}: berechnet {german_amount(line['billed'])} {currency}, vereinbart höchstens "
                              f"{german_amount(line['expected'][1])} {currency}.")
            elif issue.startswith("Billed above quantity"):
                points.append(f"{label}: berechnet {line['qty']} {line.get('uom') or ''}, bei uns eingegangen und noch "
                              f"nicht berechnet: {line.get('open_qty') if line.get('open_qty') is not None else 0}.")
            elif issue.startswith("Superseded part"):
                points.append(f"{label}: Diese Artikelnummer ist ersetzt ({issue.split('by ')[-1]}). "
                              "Bitte bestätigen Sie den gelieferten Artikel.")
            else:
                points.append(f"{label}: Artikel ist nicht Teil unserer Bestellung {invoice.get('po')}.")
    for issue in invoice["header_issues"]:
        if issue.startswith("VAT"):
            points.append(f"Umsatzsteuer: ausgewiesen {german_amount(invoice['vat'])} {currency}, bei "
                          f"{Decimal(str(profile['vat_rate'])).normalize()} % auf den Nettobetrag erwartet "
                          f"{german_amount(invoice['vat_expected'])} {currency}.")
        elif issue.startswith(("Gross total", "Recomputed lines")):
            points.append("Die Summen der Rechnung (Positionen, Netto, Umsatzsteuer, Brutto) stimmen nicht überein.")
        elif issue.startswith("Possible duplicate"):
            points.append(f"Die Rechnung entspricht inhaltlich Rechnung {issue.rsplit(' ', 1)[-1]}. "
                          "Bitte bestätigen Sie, ob es sich um eine Doppelberechnung handelt.")
    if not points:
        return None
    buyer = profile.get("buyer", "")
    subject = f"Rechnung {invoice['number']} zu Bestellung {invoice.get('po') or '-'}: Bitte um Korrektur"
    body = "\n".join([
        "Sehr geehrte Damen und Herren,", "",
        (f"bei der Prüfung Ihrer Rechnung {invoice['number']} zu unserer Bestellung {invoice.get('po') or '-'} "
         "haben wir folgende Abweichungen festgestellt:"), "",
        *(f"- {point}" for point in points), "",
        ("Bitte senden Sie uns eine Gutschrift über die Differenz oder eine korrigierte Rechnung unter derselben "
         "Rechnungsnummer. Bis dahin ist die Rechnung zur Zahlung gesperrt."), "",
        "Mit freundlichen Grüßen", buyer,
    ])
    return {"subject": subject, "body": body.rstrip()}
