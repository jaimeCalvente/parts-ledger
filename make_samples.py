"""Build the standalone sample invoices: Atherton Components (small business) and Brennwald (industrial)."""
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape

ROOT = Path(__file__).resolve().parent
FIXTURES = {
    "01-clean": ("AC-7186", "PO-1046", "AC-B204", "6", "11.00"),
    "02-unknown-code": ("AC-7187", "PO-1047", "BRG 6204 sealed", "6", "11.00"),
    "03-price-discrepancy": ("AC-7188", "PO-1048", "BRG 6204 sealed", "10", "12.00"),
    "04-missing-quantity": ("AC-7189", "PO-1049", "AC-B204", "?", "11.00"),
    "05-corrected-copy": ("AC-7188", "PO-1048", "BRG 6204 sealed", "10", "11.00"),
}


def make_pdf(lines, font_size=11, leading=21, top=725, size=(612, 792), encoding="ascii", attachment=None):
    """A one-page text PDF in Courier. With an attachment it carries an embedded e-invoice (ZUGFeRD style)."""
    def escape(line):
        return line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = "\n".join([
        "BT", f"/F1 {font_size} Tf", f"{leading} TL", f"55 {top} Td",
        "\n".join(f"({escape(line)}) Tj T*" for line in lines),
        "ET",
    ]).encode(encoding)
    font = b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier >>" if encoding == "ascii" else (
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier /Encoding /WinAnsiEncoding >>")
    catalog = b"<< /Type /Catalog /Pages 2 0 R >>" if attachment is None else (
        b"<< /Type /Catalog /Pages 2 0 R /Names << /EmbeddedFiles << /Names [(factur-x.xml) 6 0 R] >> >> "
        b"/AF [6 0 R] >>")
    objects = [
        catalog,
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %d %d] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>"
        % size,
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        font,
    ]
    if attachment is not None:
        objects += [
            b"<< /Type /Filespec /F (factur-x.xml) /UF (factur-x.xml) /AFRelationship /Data /EF << /F 7 0 R >> >>",
            b"<< /Type /EmbeddedFile /Subtype /text#2Fxml /Length %d >>\nstream\n" % len(attachment)
            + attachment + b"\nendstream",
        ]
    pdf = b"%PDF-1.4\n"
    offsets = [0]
    for index, obj in enumerate(objects, 1):
        offsets.append(len(pdf))
        pdf += b"%d 0 obj\n" % index + obj + b"\nendobj\n"
    start = len(pdf)
    pdf += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    pdf += b"".join(b"%010d 00000 n \n" % offset for offset in offsets[1:])
    return pdf + b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, start)


def invoice_lines(invoice, po, bearing, quantity, price):
    return [
        "ATHERTON COMPONENTS LTD", "TRADE SUPPLIES   /   ACCOUNTS RECEIVABLE", "", "SUPPLIER INVOICE", "",
        f"Invoice: {invoice}", f"Purchase order: {po}", "Currency: GBP", "",
        "Code              Description               Quantity    Unit (GBP)",
        "-" * 68,
        f"{bearing:<18}{'6204 sealed bearing':<26}{'4':>8}{'8.50':>14}",
        f"{'AC-F12':<18}{'12 mm flange adapter':<26}{quantity:>8}{price:>14}",
        f"{'AC-GM8':<18}{'M8 grease fitting':<26}{'10':>8}{'2.75':>14}",
        f"{'AC-R32':<18}{'32 mm retaining clip':<26}{'8':>8}{'3.20':>14}",
        "-" * 68, "", "Questions about this invoice? Contact Atherton Components credit control.",
    ]


# --- Industrial: Brennwald Industrietechnik GmbH bills Talbach Verpackungswerke GmbH (both fictional) ----------

SUPPLIER = "Brennwald Industrietechnik GmbH"
BUYER = "Talbach Verpackungswerke GmbH"
PARTS = {
    "BW-6205-2RS": "Rillenkugellager 6205-2RS C3",
    "BW-RWDR-35527": "Radialwellendichtring 35x52x7 NBR",
    "BW-GM075-20": "Getriebemotor 0,75 kW i=20",
    "BW-NS-M12P": "Induktiver Näherungsschalter M12 PNP",
    "BW-DI16-A": "SPS-Eingangsmodul 16DI 24 V DC",
    "BW-ZR-T10-1250": "Zahnriemen T10 1250 mm",
    "BW-LS-R8": "Reflexlichtschranke 0-8 m",
    "BW-FRACHT": "Frachtkosten pauschal",
    "BW-LEGZU": "Legierungszuschlag Stahl",
}
# name: (invoice number, date, PO, [(supplier code, quantity, unit, price)], overrides)
INDUSTRIAL = {
    "i01-clean": ("BW-2611-0412", "20.11.2026", "4500011201",
                  [("BW-6205-2RS", 20, "PCE", "17.40"), ("BW-NS-M12P", 6, "PCE", "24.90"),
                   ("BW-ZR-T10-1250", 4, "PCE", "41.50")], {}),
    "i02-price-above-po": ("BW-2611-0418", "23.11.2026", "4500011202",
                           [("BW-6205-2RS", 20, "PCE", "18.90"), ("BW-NS-M12P", 4, "PCE", "24.95"),
                            ("BW-LS-R8", 2, "PCE", "68.00")], {}),
    "i03-corrected-copy": ("BW-2611-0418", "23.11.2026", "4500011202",
                           [("BW-6205-2RS", 20, "PCE", "17.40"), ("BW-NS-M12P", 4, "PCE", "24.95"),
                            ("BW-LS-R8", 2, "PCE", "68.00")], {}),
    "i04-above-received": ("BW-2611-0425", "24.11.2026", "4500011204",
                           [("BW-NS-M12P", 12, "PCE", "24.90"), ("BW-ZR-T10-1250", 2, "PCE", "41.50")], {}),
    "i05-superseded-part": ("BW-2611-0431", "25.11.2026", "4500011205",
                            [("BW-DI16-A", 3, "PCE", "132.00"), ("BW-6205-2RS", 10, "PCE", "17.40")], {}),
    "i06-unit-mismatch": ("BW-2611-0436", "26.11.2026", "4500011206",
                          [("BW-RWDR-35527", 50, "PCE", "38.00"), ("BW-6205-2RS", 8, "PCE", "17.40")], {}),
    "i07-surcharges": ("BW-2611-0440", "27.11.2026", "4500011207",
                       [("BW-GM075-20", 1, "PCE", "486.00"), ("BW-FRACHT", 1, "PAU", "45.00"),
                        ("BW-LEGZU", 1, "PAU", "12.80")], {}),
    "i08-duplicate": ("BW-2611-0447", "30.11.2026", "4500011201",
                      [("BW-6205-2RS", 20, "PCE", "17.40"), ("BW-NS-M12P", 6, "PCE", "24.90"),
                       ("BW-ZR-T10-1250", 4, "PCE", "41.50")], {}),
    "i09-partial-1": ("BW-2612-0452", "01.12.2026", "4500011209", [("BW-GM075-20", 3, "PCE", "486.00")], {}),
    "i10-partial-2": ("BW-2612-0459", "03.12.2026", "4500011209", [("BW-GM075-20", 2, "PCE", "486.00")], {}),
    "i11-vat-error": ("BW-2612-0463", "03.12.2026", "4500011211",
                      [("BW-LS-R8", 3, "PCE", "68.00"), ("BW-ZR-T10-1250", 2, "PCE", "41.50")],
                      {"vat": "52.53"}),
}
# E-invoices: (invoice number, ISO date, PO, lines with UN/ECE unit codes, charges [(code, reason, amount)], Skonto)
XRECHNUNG = ("BW-2612-0470", "2026-12-04", "4500011212",
             [("BW-NS-M12P", 10, "H87", "24.90"), ("BW-6205-2RS", 10, "H87", "17.40")],
             [("FC", "Fracht", "35.00")], (10, "3.00"))
ZUGFERD = ("BW-2612-0474", "2026-12-04", "4500011213",
           [("BW-ZR-T10-1250", 6, "H87", "41.50"), ("BW-RWDR-35527", 2, "XBX", "38.00")],
           [(None, "Legierungszuschlag", "9.60")], (14, "2.00"))
GOODS_RECEIPT_UPDATE = (
    "Materialbeleg;Position;Einkaufsbeleg;Material;Menge;Einheit;Buchungsdatum\n"
    "5000021019;1;4500011209;10102;2;PCE;04.12.2026\n"
)
CENT = Decimal("0.01")


def german(value):
    return f"{Decimal(value):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def totals(rows, charges=(), overrides=None):
    net = sum((qty * Decimal(price) for _, qty, _, price in rows), Decimal(0)) + sum(
        (Decimal(amount) for *_, amount in charges), Decimal(0))
    vat = Decimal((overrides or {}).get("vat") or (net * Decimal("0.19")).quantize(CENT, ROUND_HALF_UP))
    return net.quantize(CENT), vat, (net + vat).quantize(CENT)


def plus_days(day, days):
    return (datetime.strptime(day, "%d.%m.%Y") + timedelta(days=days)).strftime("%d.%m.%Y")


def industrial_lines(number, day, po, rows, overrides=None, discount=(14, "2")):
    net, vat, gross = totals(rows, overrides=overrides)
    rule = "-" * 92
    table = [
        f"{index:>3} {code:<19}{PARTS[code][:33]:<34}{qty:>6} {unit:<4}{german(price):>10}{german(qty * Decimal(price)):>14}"
        for index, (code, qty, unit, price) in enumerate(rows, 1)
    ]
    return [
        "BRENNWALD INDUSTRIETECHNIK GMBH",
        "Wälzlager · Antriebstechnik · Sensorik · Automatisierung",
        "", "RECHNUNG", "",
        f"Rechnungsnummer: {number}", f"Rechnungsdatum: {day}", f"Bestellnummer: {po}", "Währung: EUR",
        f"Kunde: {BUYER}, Werk Talbach", "",
        f"{'Pos':<4}{'Artikel':<19}{'Bezeichnung':<34}{'Menge':>6} {'ME':<4}{'Preis':>10}{'Betrag':>14}",
        rule, *table, rule,
        f"Anzahl Positionen: {len(rows)}",
        f"Nettobetrag: {german(net)}",
        f"Umsatzsteuer 19 %: {german(vat)}",
        f"Gesamtbetrag: {german(gross)}",
        f"Zahlungsbedingungen: {discount[1]} % Skonto bis {plus_days(day, discount[0])}, netto bis {plus_days(day, 30)}",
        "", "Bitte geben Sie bei Zahlung die Rechnungsnummer an.",
    ]


def industrial_pdf(name):
    number, day, po, rows, overrides = INDUSTRIAL[name]
    return make_pdf(industrial_lines(number, day, po, rows, overrides), font_size=9, leading=13, top=790,
                    size=(595, 842), encoding="cp1252")


def cii_xml(invoice):
    """A ZUGFeRD / Factur-X (EN 16931 profile) invoice in CII syntax."""
    number, day, po, rows, charges, (days, percent) = invoice
    net, vat, gross = totals(rows, charges)
    lines_total = sum((qty * Decimal(price) for _, qty, _, price in rows), Decimal(0))
    items = "".join(f"""
    <ram:IncludedSupplyChainTradeLineItem>
      <ram:AssociatedDocumentLineDocument><ram:LineID>{index}</ram:LineID></ram:AssociatedDocumentLineDocument>
      <ram:SpecifiedTradeProduct><ram:SellerAssignedID>{code}</ram:SellerAssignedID><ram:Name>{xml_escape(PARTS[code])}</ram:Name></ram:SpecifiedTradeProduct>
      <ram:SpecifiedLineTradeAgreement><ram:NetPriceProductTradePrice><ram:ChargeAmount>{price}</ram:ChargeAmount></ram:NetPriceProductTradePrice></ram:SpecifiedLineTradeAgreement>
      <ram:SpecifiedLineTradeDelivery><ram:BilledQuantity unitCode="{unit}">{qty}</ram:BilledQuantity></ram:SpecifiedLineTradeDelivery>
      <ram:SpecifiedLineTradeSettlement>
        <ram:ApplicableTradeTax><ram:TypeCode>VAT</ram:TypeCode><ram:CategoryCode>S</ram:CategoryCode><ram:RateApplicablePercent>19</ram:RateApplicablePercent></ram:ApplicableTradeTax>
        <ram:SpecifiedTradeSettlementLineMonetarySummation><ram:LineTotalAmount>{qty * Decimal(price)}</ram:LineTotalAmount></ram:SpecifiedTradeSettlementLineMonetarySummation>
      </ram:SpecifiedLineTradeSettlement>
    </ram:IncludedSupplyChainTradeLineItem>""" for index, (code, qty, unit, price) in enumerate(rows, 1))
    allowances = "".join(f"""
      <ram:SpecifiedTradeAllowanceCharge>
        <ram:ChargeIndicator><udt:Indicator>true</udt:Indicator></ram:ChargeIndicator>
        <ram:ActualAmount>{amount}</ram:ActualAmount>{f"<ram:ReasonCode>{code}</ram:ReasonCode>" if code else ""}
        <ram:Reason>{reason}</ram:Reason>
        <ram:CategoryTradeTax><ram:TypeCode>VAT</ram:TypeCode><ram:CategoryCode>S</ram:CategoryCode><ram:RateApplicablePercent>19</ram:RateApplicablePercent></ram:CategoryTradeTax>
      </ram:SpecifiedTradeAllowanceCharge>""" for code, reason, amount in charges)
    charge_total = sum((Decimal(amount) for *_, amount in charges), Decimal(0))
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<rsm:CrossIndustryInvoice xmlns:rsm="urn:un:unece:uncefact:data:standard:CrossIndustryInvoice:100" xmlns:ram="urn:un:unece:uncefact:data:standard:ReusableAggregateBusinessInformationEntity:100" xmlns:udt="urn:un:unece:uncefact:data:standard:UnqualifiedDataType:100">
  <rsm:ExchangedDocumentContext>
    <ram:GuidelineSpecifiedDocumentContextParameter><ram:ID>urn:cen.eu:en16931:2017</ram:ID></ram:GuidelineSpecifiedDocumentContextParameter>
  </rsm:ExchangedDocumentContext>
  <rsm:ExchangedDocument>
    <ram:ID>{number}</ram:ID>
    <ram:TypeCode>380</ram:TypeCode>
    <ram:IssueDateTime><udt:DateTimeString format="102">{day.replace("-", "")}</udt:DateTimeString></ram:IssueDateTime>
  </rsm:ExchangedDocument>
  <rsm:SupplyChainTradeTransaction>{items}
    <ram:ApplicableHeaderTradeAgreement>
      <ram:SellerTradeParty><ram:Name>{SUPPLIER}</ram:Name></ram:SellerTradeParty>
      <ram:BuyerTradeParty><ram:Name>{BUYER}</ram:Name></ram:BuyerTradeParty>
      <ram:BuyerOrderReferencedDocument><ram:IssuerAssignedID>{po}</ram:IssuerAssignedID></ram:BuyerOrderReferencedDocument>
    </ram:ApplicableHeaderTradeAgreement>
    <ram:ApplicableHeaderTradeDelivery/>
    <ram:ApplicableHeaderTradeSettlement>
      <ram:InvoiceCurrencyCode>EUR</ram:InvoiceCurrencyCode>
      <ram:ApplicableTradeTax><ram:CalculatedAmount>{vat}</ram:CalculatedAmount><ram:TypeCode>VAT</ram:TypeCode><ram:BasisAmount>{net}</ram:BasisAmount><ram:CategoryCode>S</ram:CategoryCode><ram:RateApplicablePercent>19</ram:RateApplicablePercent></ram:ApplicableTradeTax>{allowances}
      <ram:SpecifiedTradePaymentTerms><ram:Description>#SKONTO#TAGE={days}#PROZENT={percent}#
</ram:Description></ram:SpecifiedTradePaymentTerms>
      <ram:SpecifiedTradeSettlementHeaderMonetarySummation>
        <ram:LineTotalAmount>{lines_total:.2f}</ram:LineTotalAmount>
        <ram:ChargeTotalAmount>{charge_total:.2f}</ram:ChargeTotalAmount>
        <ram:TaxBasisTotalAmount>{net}</ram:TaxBasisTotalAmount>
        <ram:TaxTotalAmount currencyID="EUR">{vat}</ram:TaxTotalAmount>
        <ram:GrandTotalAmount>{gross}</ram:GrandTotalAmount>
        <ram:DuePayableAmount>{gross}</ram:DuePayableAmount>
      </ram:SpecifiedTradeSettlementHeaderMonetarySummation>
    </ram:ApplicableHeaderTradeSettlement>
  </rsm:SupplyChainTradeTransaction>
</rsm:CrossIndustryInvoice>
""".encode()


def ubl_xml(invoice):
    """An XRechnung 3.0 invoice in UBL syntax."""
    number, day, po, rows, charges, (days, percent) = invoice
    net, vat, gross = totals(rows, charges)
    lines_total = sum((qty * Decimal(price) for _, qty, _, price in rows), Decimal(0))
    charge_total = sum((Decimal(amount) for *_, amount in charges), Decimal(0))
    allowances = "".join(f"""
  <cac:AllowanceCharge>
    <cbc:ChargeIndicator>true</cbc:ChargeIndicator>
    <cbc:AllowanceChargeReasonCode>{code}</cbc:AllowanceChargeReasonCode>
    <cbc:AllowanceChargeReason>{reason}</cbc:AllowanceChargeReason>
    <cbc:Amount currencyID="EUR">{amount}</cbc:Amount>
    <cac:TaxCategory><cbc:ID>S</cbc:ID><cbc:Percent>19</cbc:Percent><cac:TaxScheme><cbc:ID>VAT</cbc:ID></cac:TaxScheme></cac:TaxCategory>
  </cac:AllowanceCharge>""" for code, reason, amount in charges)
    items = "".join(f"""
  <cac:InvoiceLine>
    <cbc:ID>{index}</cbc:ID>
    <cbc:InvoicedQuantity unitCode="{unit}">{qty}</cbc:InvoicedQuantity>
    <cbc:LineExtensionAmount currencyID="EUR">{qty * Decimal(price)}</cbc:LineExtensionAmount>
    <cac:Item>
      <cbc:Name>{xml_escape(PARTS[code])}</cbc:Name>
      <cac:SellersItemIdentification><cbc:ID>{code}</cbc:ID></cac:SellersItemIdentification>
      <cac:ClassifiedTaxCategory><cbc:ID>S</cbc:ID><cbc:Percent>19</cbc:Percent><cac:TaxScheme><cbc:ID>VAT</cbc:ID></cac:TaxScheme></cac:ClassifiedTaxCategory>
    </cac:Item>
    <cac:Price><cbc:PriceAmount currencyID="EUR">{price}</cbc:PriceAmount></cac:Price>
  </cac:InvoiceLine>""" for index, (code, qty, unit, price) in enumerate(rows, 1))
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<ubl:Invoice xmlns:ubl="urn:oasis:names:specification:ubl:schema:xsd:Invoice-2" xmlns:cac="urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2" xmlns:cbc="urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2">
  <cbc:CustomizationID>urn:cen.eu:en16931:2017#compliant#urn:xeinkauf.de:kosit:xrechnung_3.0</cbc:CustomizationID>
  <cbc:ProfileID>urn:fdc:peppol.eu:2017:poacc:billing:01:1.0</cbc:ProfileID>
  <cbc:ID>{number}</cbc:ID>
  <cbc:IssueDate>{day}</cbc:IssueDate>
  <cbc:InvoiceTypeCode>380</cbc:InvoiceTypeCode>
  <cbc:DocumentCurrencyCode>EUR</cbc:DocumentCurrencyCode>
  <cbc:BuyerReference>04011000-12345-67</cbc:BuyerReference>
  <cac:OrderReference><cbc:ID>{po}</cbc:ID></cac:OrderReference>
  <cac:AccountingSupplierParty><cac:Party>
    <cac:PartyName><cbc:Name>Brennwald</cbc:Name></cac:PartyName>
    <cac:PartyLegalEntity><cbc:RegistrationName>{SUPPLIER}</cbc:RegistrationName></cac:PartyLegalEntity>
  </cac:Party></cac:AccountingSupplierParty>
  <cac:AccountingCustomerParty><cac:Party>
    <cac:PartyLegalEntity><cbc:RegistrationName>{BUYER}</cbc:RegistrationName></cac:PartyLegalEntity>
  </cac:Party></cac:AccountingCustomerParty>
  <cac:PaymentTerms><cbc:Note>#SKONTO#TAGE={days}#PROZENT={percent}#
</cbc:Note></cac:PaymentTerms>{allowances}
  <cac:TaxTotal><cbc:TaxAmount currencyID="EUR">{vat}</cbc:TaxAmount></cac:TaxTotal>
  <cac:LegalMonetaryTotal>
    <cbc:LineExtensionAmount currencyID="EUR">{lines_total:.2f}</cbc:LineExtensionAmount>
    <cbc:TaxExclusiveAmount currencyID="EUR">{net}</cbc:TaxExclusiveAmount>
    <cbc:TaxInclusiveAmount currencyID="EUR">{gross}</cbc:TaxInclusiveAmount>
    <cbc:ChargeTotalAmount currencyID="EUR">{charge_total:.2f}</cbc:ChargeTotalAmount>
    <cbc:PayableAmount currencyID="EUR">{gross}</cbc:PayableAmount>
  </cac:LegalMonetaryTotal>{items}
</ubl:Invoice>
""".encode()


def zugferd_pdf(invoice):
    number, day, po, rows, charges, discount = invoice
    german_day = ".".join(reversed(day.split("-")))
    # The printed copy shows the same bill; the desk reads the embedded XML, not this text.
    units = {"H87": "PCE", "XBX": "BX"}
    shown = [(code, qty, units[unit], price) for code, qty, unit, price in rows]
    shown += [("BW-LEGZU", 1, "PAU", amount) for *_, amount in charges]
    visible = industrial_lines(number, german_day, po, shown, discount=discount)
    visible.insert(-2, "Diese Rechnung enthält eine eingebettete ZUGFeRD-Datei (factur-x.xml).")
    return make_pdf(visible, font_size=9, leading=13, top=790, size=(595, 842), encoding="cp1252",
                    attachment=cii_xml(invoice))


def build_industrial(folder):
    folder.mkdir(parents=True, exist_ok=True)
    for name in INDUSTRIAL:
        (folder / f"{name}.pdf").write_bytes(industrial_pdf(name))
    (folder / "i12-xrechnung.xml").write_bytes(ubl_xml(XRECHNUNG))
    (folder / "i13-zugferd.pdf").write_bytes(zugferd_pdf(ZUGFERD))
    (folder / "gr-update.csv").write_bytes(GOODS_RECEIPT_UPDATE.encode())


if __name__ == "__main__":
    for name, fixture in FIXTURES.items():
        (ROOT / "samples" / f"{name}.pdf").write_bytes(make_pdf(invoice_lines(*fixture)))
    build_industrial(ROOT / "samples" / "industrial")
