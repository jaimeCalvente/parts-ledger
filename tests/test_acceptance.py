"""Acceptance checks through the local HTTP server using an isolated ledger."""
import base64
import csv
import io
import json
import unittest
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import app
from make_samples import FIXTURES


def setUpModule():
    # The industrial tests switch the profile; put the small-business demo back before these run.
    app.configure_demo("small-business")


@contextmanager
def running_desk():
    with TemporaryDirectory() as directory, patch.object(app, "DB", Path(directory) / "ledger.sqlite3"):
        app.initialize()
        with app.ThreadingHTTPServer(("127.0.0.1", 0), app.Handler) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()

            def api(path, data=None, expected=200):
                request = Request(f"http://127.0.0.1:{server.server_port}{path}",
                                  data=json.dumps(data).encode() if data is not None else None,
                                  headers={"Content-Type": "application/json"})
                try:
                    response = urlopen(request, timeout=10)
                except HTTPError as exception:
                    response = exception
                with response:
                    assert response.status == expected, (path, response.status, response.read())
                    body = response.read()
                    return json.loads(body) if response.headers.get_content_type() == "application/json" else body

            try:
                yield api
            finally:
                server.shutdown()
                thread.join()


class Acceptance(unittest.TestCase):
    def test_raw_fields_and_exceptions(self):
        totals = [0, 0, 0]
        for name, (number, po, code, quantity, price) in list(FIXTURES.items())[:4]:
            with self.subTest(sample=name):
                path = app.ROOT / "samples" / f"{name}.pdf"
                extracted = app.extract(path.read_bytes())
                self.assertEqual((extracted["number"], extracted["po"], extracted["currency"]), (number, po, "GBP"))
                expected = [
                    (code, 4, "8.50"),
                    ("AC-F12", int(quantity) if quantity.isdigit() else None, price),
                    ("AC-GM8", 10, "2.75"),
                    ("AC-R32", 8, "3.20"),
                ]
                for line, wanted in zip(extracted["lines"], expected, strict=True):
                    actual = [line["code"], line["qty"], line["unit"]]
                    self.assertEqual(actual, list(wanted))
                    self.assertEqual(line["page"], 1)
                    self.assertIn(line["code"], line["source"])
                    for index in range(3):
                        totals[index] += actual[index] == wanted[index]
                reviewed = app.review(extracted)
                exceptions = [issue for line in reviewed["lines"] for issue in line["issues"]]
                self.assertEqual(exceptions, {
                    "01-clean": [],
                    "02-unknown-code": ["Confirm catalogue match"],
                    "03-price-discrepancy": ["Confirm catalogue match", "Unit price variance"],
                    "04-missing-quantity": ["Quantity unreadable"],
                }[name])
        print(f"Exact pre-review fields over four PDFs: code {totals[0]}/16, quantity {totals[1]}/16, unit price {totals[2]}/16 (one intentionally unreadable quantity stays unset).")

    def test_approval_and_duplicate_posting(self):
        with running_desk() as api:
            self.assertIn(b"Invoice queue", api("/"))
            invoice_id = api("/api/desk")["invoices"][0]["id"]
            path = f"/api/invoices/{invoice_id}"
            initial = api(path)
            self.assertEqual(initial["lines"][1]["variance"], "10.00")
            self.assertEqual(initial["lines"][0]["suggestion"], "B6204-2RS")
            self.assertIn(b"%PDF-", api("/api/source/" + initial["digest"]))
            api(path, {"action": "approve", "digest": initial["digest"]}, 409)
            api(path + "/export", expected=409)
            api(path, {"action": "hold", "note": "Request supplier credit", "digest": initial["digest"]})
            approved_copy = app.ROOT / "samples" / "05-corrected-copy.pdf"
            upload = {"filename": approved_copy.name, "content": base64.b64encode(approved_copy.read_bytes()).decode()}
            self.assertEqual(api("/api/upload", upload), {"id": invoice_id, "duplicate": False})
            current = api(path)
            self.assertEqual(current["lines"][1]["variance"], "0.00")
            self.assertIn("Held: Request supplier credit", [entry["event"] for entry in current["history"]])
            api(path, {"action": "resume", "digest": initial["digest"]}, 409)
            current = api(path, {"action": "edit", "index": 0, "digest": current["digest"], "code": "BRG 6204 sealed",
                                 "qty": 4, "unit": "8.50", "part": "B6204-2RS"})
            self.assertTrue(current["ready"])
            approved = api(path, {"action": "approve", "digest": current["digest"]})
            self.assertEqual(approved["status"], "Approved")
            first = api(path + "/export")
            rows = list(csv.DictReader(io.StringIO(first.decode())))
            self.assertEqual(len(rows), 4)
            self.assertEqual(rows[1]["line_total"], "110.00")
            self.assertEqual(api("/api/upload", upload), {"id": invoice_id, "duplicate": True})
            # A re-saved copy (new bytes, same billed lines) is still just a duplicate.
            resaved = approved_copy.read_bytes() + b"\n% re-sent by supplier\n"
            self.assertEqual(api("/api/upload", {"filename": "resent.pdf",
                                                 "content": base64.b64encode(resaved).decode()}),
                             {"id": invoice_id, "duplicate": True})
            # Same invoice number billing a different price is refused, not swallowed.
            from make_samples import invoice_lines, make_pdf
            rebill = make_pdf(invoice_lines("AC-7188", "PO-1048", "BRG 6204 sealed", "10", "13.00"))
            refused = api("/api/upload", {"filename": "rebill.pdf", "content": base64.b64encode(rebill).decode()}, 409)
            self.assertIn("already approved", json.dumps(refused))
            self.assertEqual(api(path)["status"], "Approved")
            self.assertEqual(first, api(path + "/export"))
            with app.connect() as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM postings").fetchone()[0], 1)

    def test_line_correction_preserves_source(self):
        with running_desk() as api:
            invoice_id = api("/api/samples", {"name": "04-missing-quantity"})["id"]
            path = f"/api/invoices/{invoice_id}"
            invoice = api(path)
            corrected = api(path, {"action": "edit", "index": 1, "digest": invoice["digest"], "code": "AC-F12",
                                   "qty": 6, "unit": "11", "part": "AF-12", "description": "12 mm flange adapter, verified"})
            self.assertTrue(corrected["ready"])
            self.assertIsNone(corrected["extracted"][1]["qty"])
            self.assertEqual(corrected["lines"][1]["description"], "12 mm flange adapter, verified")
            self.assertEqual(corrected["lines"][1]["source"], invoice["lines"][1]["source"])

    def test_optional_model_suggestion_contract(self):
        reply = io.BytesIO(json.dumps({"message": {"content": '{"part":"B6204-2RS"}'}}).encode())
        with (patch.object(app, "MODEL", "test-model"),
              patch.object(app, "urlopen", return_value=reply) as transport,
              running_desk() as api):
            invoice_id = api("/api/desk")["invoices"][0]["id"]
            path = f"/api/invoices/{invoice_id}"
            invoice = api(path)
            self.assertEqual(api(path + "/suggest", {"digest": invoice["digest"], "index": 0}), {"part": "B6204-2RS"})
            self.assertIsNone(api(path)["lines"][0]["part"])
        request = transport.call_args.args[0]
        self.assertEqual(request.full_url, "http://127.0.0.1:11434/api/chat")
        self.assertFalse(json.loads(request.data)["stream"])


if __name__ == "__main__":
    unittest.main()
