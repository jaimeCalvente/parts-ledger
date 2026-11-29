"""Build the standalone Atherton Components text-based PDF fixtures."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FIXTURES = {
    "01-clean": ("AC-7186", "PO-1046", "AC-B204", "6", "11.00"),
    "02-unknown-code": ("AC-7187", "PO-1047", "BRG 6204 sealed", "6", "11.00"),
    "03-price-discrepancy": ("AC-7188", "PO-1048", "BRG 6204 sealed", "10", "12.00"),
    "04-missing-quantity": ("AC-7189", "PO-1049", "AC-B204", "?", "11.00"),
    "05-corrected-copy": ("AC-7188", "PO-1048", "BRG 6204 sealed", "10", "11.00"),
}


def make_pdf(lines):
    def escape(line):
        return line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = "\n".join([
        "BT", "/F1 11 Tf", "21 TL", "55 725 Td",
        "\n".join(f"({escape(line)}) Tj T*" for line in lines),
        "ET",
    ]).encode("ascii")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier >>",
    ]
    pdf = b"%PDF-1.4\n"
    offsets = [0]
    for index, obj in enumerate(objects, 1):
        offsets.append(len(pdf))
        pdf += b"%d 0 obj\n" % index + obj + b"\nendobj\n"
    start = len(pdf)
    pdf += b"xref\n0 6\n0000000000 65535 f \n"
    pdf += b"".join(b"%010d 00000 n \n" % offset for offset in offsets[1:])
    return pdf + b"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % start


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


if __name__ == "__main__":
    for name, fixture in FIXTURES.items():
        (ROOT / "samples" / f"{name}.pdf").write_bytes(make_pdf(invoice_lines(*fixture)))
