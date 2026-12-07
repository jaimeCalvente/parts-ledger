"""Industrial profile: three-way match, routing, waiting for goods receipts, e-invoices and the inbox folder."""
import base64
import csv
import io
import json
import unittest
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from types import SimpleNamespace
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import app
import industrial
from make_samples import industrial_lines, make_pdf

SAMPLES = app.ROOT / "samples" / "industrial"


def clock(day):
    return lambda: datetime.fromisoformat(f"{day}T09:00:00").replace(tzinfo=UTC)


@contextmanager
def plant_desk():
    """The industrial demo on a temporary ledger, inbox and exports folder, served over real HTTP."""
    with TemporaryDirectory() as directory:
        app.configure_demo("industrial", directory)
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
                    kind = response.headers.get_content_type()
                    return json.loads(body) if kind == "application/json" else (kind, body)

            def upload(blob, filename, expected=200):
                return api("/api/upload", {"filename": filename, "content": base64.b64encode(blob).decode()}, expected)

            def sample(name):
                result = api("/api/samples", {"name": name})
                return {**api(f"/api/invoices/{result['id']}"), "id": result["id"]}

            try:
                yield SimpleNamespace(api=api, upload=upload, sample=sample, folder=Path(directory))
            finally:
                server.shutdown()
                thread.join()


def issues(invoice):
    return {"lines": [line["issues"] for line in invoice["lines"]], "header": invoice["header_issues"]}


class Industrial(unittest.TestCase):
    def test_each_sample_raises_exactly_its_issue_and_role(self):
        with TemporaryDirectory() as directory:
            app.configure_demo("industrial", directory)
            expected = {
                "i01-clean.pdf": ([[], [], []], []),
                "i02-price-above-po.pdf": ([["Unit price above PO"], [], []], []),
                "i03-corrected-copy.pdf": ([[], [], []], []),
                "i04-above-received.pdf": ([["Billed above quantity received"], []], []),
                "i05-superseded-part.pdf": ([["Superseded part number: replaced by 10150"], []], []),
                "i06-unit-mismatch.pdf": ([["Unit of measure mismatch: priced per BX, billed per PCE"], []], []),
                "i07-surcharges.pdf": ([[], [], ["Surcharge not on PO: alloy"]], []),
                "i11-vat-error.pdf": ([[], []], ["VAT does not match 19 % of the net total (54.53 expected)"]),
                "i12-xrechnung.xml": ([[], [], []], []),
                "i13-zugferd.pdf": ([[], [], ["Surcharge not on PO: alloy"]], []),
            }
            roles = {"Unit price above PO": "Buyer", "Billed above quantity received": "Maintenance planner",
                     "Superseded part number: replaced by 10150": "Maintenance planner",
                     "Unit of measure mismatch: priced per BX, billed per PCE": "Buyer",
                     "Surcharge not on PO: alloy": "Buyer"}
            for name, (line_issues, header_issues) in expected.items():
                with self.subTest(sample=name):
                    fields = app.extract((SAMPLES / name).read_bytes())
                    reviewed = app.review(fields)
                    self.assertEqual(issues(reviewed), {"lines": line_issues, "header": header_issues})
                    for line in reviewed["lines"]:
                        self.assertEqual(line["routes"], [roles[issue] for issue in line["issues"]])
                        self.assertTrue(line["source"])
                    self.assertTrue(fields["verified"])
            within = app.review(app.extract((SAMPLES / "i02-price-above-po.pdf").read_bytes()))["lines"][1]
            self.assertEqual(within["notes"], ["Price within tolerance (+0.20)"])
            converted = app.review(app.extract((SAMPLES / "i06-unit-mismatch.pdf").read_bytes()))["lines"][0]
            self.assertEqual((converted["qty_base"], converted["notes"]), (50, ["50 PCE = 5 BX"]))

    def test_clean_invoice_posts_itself_and_a_variance_goes_to_the_buyer(self):
        with plant_desk() as desk:
            state = desk.api("/api/desk")
            self.assertEqual(state["profile"], "industrial")
            # Open invoices first, nearest Skonto deadline on top; the clean one is already approved.
            self.assertEqual([(entry["number"], entry["status"], entry["approved_by"]) for entry in state["invoices"]],
                             [("BW-2611-0418", "In review", None), ("BW-2611-0412", "Approved", "system")])
            clean_id = state["invoices"][1]["id"]
            clean = desk.api(f"/api/invoices/{clean_id}")
            self.assertIn("Approved automatically: clean three-way match", [e["event"] for e in clean["history"]])
            body = desk.api(f"/api/invoices/{clean_id}/export")[1]
            rows = list(csv.DictReader(io.StringIO(body.decode())))
            self.assertEqual([(row["part"], row["quantity"], row["goods_receipts"]) for row in rows],
                             [("10041", "20", "5000021001"), ("10133", "6", "5000021001"), ("10166", "4", "5000021001")])
            self.assertEqual({row["gross_total"] for row in rows}, {"789.45"})
            self.assertEqual({row["approved_by"] for row in rows}, {"system"})

            path = f"/api/invoices/{state['invoices'][0]['id']}"
            held = desk.api(path)
            self.assertEqual(held["waiting_on"], ["Buyer"])
            self.assertEqual(held["discount_amount"], "14.61")
            self.assertEqual(held["lines"][0]["variance"], "30.00")
            draft = desk.api(path + "/supplier-request")["draft"]
            self.assertIn("berechnet 20 PCE zu 18,90 EUR, vereinbart 17,40 EUR je PCE (Differenz 30,00 EUR)",
                          draft["body"])
            self.assertNotIn("Pos. 2", draft["body"])  # The 0,20 within tolerance is not raised with the supplier.
            desk.api(path, {"action": "approve", "digest": held["digest"]}, 409)
            desk.api(path, {"action": "hold", "note": "Credit note requested", "digest": held["digest"]})
            corrected = desk.upload((SAMPLES / "i03-corrected-copy.pdf").read_bytes(), "i03-corrected-copy.pdf")
            self.assertEqual(corrected, {"id": state["invoices"][0]["id"], "duplicate": False})
            current = desk.api(path)
            self.assertTrue(current["ready"])
            self.assertEqual(current["status"], "In review")  # A person held it, so a person approves it.
            approved = desk.api(path, {"action": "approve", "digest": current["digest"]})
            self.assertEqual(approved["status"], "Approved")
            with app.connect() as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM postings").fetchone()[0], 2)

    def test_same_bill_under_a_new_number_is_a_possible_duplicate(self):
        with plant_desk() as desk:
            duplicate = desk.sample("i08-duplicate")
            self.assertEqual(duplicate["status"], "In review")
            self.assertEqual(duplicate["header_issues"], ["Possible duplicate of invoice BW-2611-0412"])
            # The first invoice already billed the whole order, so the three-way match objects too.
            self.assertEqual(duplicate["lines"][0]["issues"], ["Billed above quantity ordered"])
            self.assertIsNone(duplicate["waiting_until"])
            self.assertIn("Doppelberechnung", desk.api(f"/api/invoices/{duplicate['id']}/supplier-request")["draft"]["body"])

    def test_partial_delivery_waits_for_the_goods_receipt_export(self):
        with plant_desk() as desk:
            first = desk.sample("i09-partial-1")
            self.assertEqual((first["status"], first["approved_by"]), ("Approved", "system"))
            second = desk.sample("i10-partial-2")
            self.assertEqual(second["status"], "Waiting for goods receipt")
            self.assertEqual((second["lines"][0]["received"], second["lines"][0]["open_qty"]), (3, 0))
            result = desk.api("/api/samples", {"name": "gr-update"})
            self.assertEqual(result["id"], second["id"])
            self.assertTrue((desk.folder / "exports" / "gr-update.csv").exists())
            settled = desk.api(f"/api/invoices/{second['id']}")
            self.assertEqual((settled["status"], settled["approved_by"]), ("Approved", "system"))
            body = desk.api(f"/api/invoices/{second['id']}/export")[1]
            self.assertIn("5000021009;5000021019", body.decode())

    def test_missing_goods_receipt_goes_to_maintenance_after_the_wait(self):
        with plant_desk() as desk:
            with patch.object(app, "now", clock("2026-12-07")):
                waiting = desk.sample("i04-above-received")
            self.assertEqual((waiting["status"], waiting["waiting_until"]), ("Waiting for goods receipt", "2026-12-12"))
            with patch.object(app, "now", clock("2026-12-11")):
                self.assertEqual(app.recheck_waiting(), [])
            with patch.object(app, "now", clock("2026-12-13")):
                self.assertEqual(app.recheck_waiting(), [waiting["id"]])
                routed = desk.api(f"/api/invoices/{waiting['id']}")
            self.assertEqual((routed["status"], routed["waiting_on"]), ("In review", ["Maintenance planner"]))
            self.assertIn("Goods receipt still missing after 5 days. Routed to Maintenance planner",
                          [entry["event"] for entry in routed["history"]])

    def test_a_confirmed_match_becomes_a_rule_for_the_next_invoice(self):
        def bill(number, po, rows):
            lines = industrial_lines(number, "05.12.2026", po, rows)
            lines = [line.replace("BW-RWDR-35527", "RWDR3552-7NBR") for line in lines]
            return make_pdf(lines, font_size=9, leading=13, top=790, size=(595, 842), encoding="cp1252")

        with plant_desk() as desk:
            first = desk.upload(bill("BW-2612-0480", "4500011213",
                                [("BW-ZR-T10-1250", 6, "PCE", "41.50"), ("BW-RWDR-35527", 2, "BX", "38.00")]), "a.pdf")
            path = f"/api/invoices/{first['id']}"
            invoice = desk.api(path)
            line = invoice["lines"][1]
            self.assertEqual((line["issues"], line["suggestion"]), (["Confirm catalogue match"], "10057"))
            confirmed = desk.api(path, {"action": "edit", "index": 1, "digest": invoice["digest"], "code": line["code"],
                                   "part": "10057", "qty": 2, "unit": "38.00"})
            self.assertTrue(confirmed["ready"])
            self.assertIn("Line 2 reviewed; rule saved: supplier code RWDR3552-7NBR means 10057",
                          [entry["event"] for entry in confirmed["history"]])
            second = desk.upload(bill("BW-2612-0481", "4500011206",
                                 [("BW-RWDR-35527", 5, "BX", "38.00"), ("BW-6205-2RS", 8, "PCE", "17.40")]), "b.pdf")
            second = desk.api(f"/api/invoices/{second['id']}")
            self.assertEqual(second["lines"][0]["notes"], ["Matched by a saved rule"])
            self.assertEqual((second["status"], second["approved_by"]), ("Approved", "system"))

    def test_superseded_part_is_confirmed_by_a_person(self):
        with plant_desk() as desk:
            invoice = desk.sample("i05-superseded-part")
            self.assertEqual(invoice["lines"][0]["suggestion"], "10150")
            self.assertEqual(invoice["lines"][0]["expected"], [3, "132.00", "PCE"])
            line = invoice["lines"][0]
            confirmed = desk.api(f"/api/invoices/{invoice['id']}", {
                "action": "edit", "index": 0, "digest": invoice["digest"], "code": line["code"], "part": "10150",
                "qty": line["qty"], "unit": line["unit"]})
            self.assertTrue(confirmed["ready"])
            with app.connect() as db:
                self.assertEqual(db.execute("SELECT part FROM learned_aliases WHERE code='bw-di16-a'").fetchone()[0],
                                 "10150")

    def test_e_invoices_are_read_from_their_xml(self):
        with plant_desk() as desk:
            xrechnung = desk.sample("i12-xrechnung")
            self.assertEqual((xrechnung["format"], xrechnung["status"]), ("XRechnung (UBL)", "Approved"))
            self.assertEqual(xrechnung["discount"], {"percent": "3.00", "until": "2026-12-14"})
            kind = desk.api(f"/api/source/{xrechnung['digest']}")[0]
            self.assertEqual(kind, "text/plain")  # Never rendered as markup in the browser.
            zugferd = desk.sample("i13-zugferd")
            self.assertEqual(zugferd["format"], "ZUGFeRD / Factur-X (CII)")
            self.assertEqual(zugferd["waiting_on"], ["Buyer"])
            self.assertEqual(zugferd["lines"][1]["uom"], "BX")
            raw = (SAMPLES / "i12-xrechnung.xml").read_bytes()
            refused = desk.upload(raw.replace(b"?>", b"?><!DOCTYPE x [<!ENTITY e 'x'>]>", 1), "evil.xml", 400)
            self.assertIn("DOCTYPE", refused["error"])
            stranger = raw.replace(b"Brennwald Industrietechnik GmbH", b"Other Supplier GmbH")
            self.assertIn("not from Brennwald", desk.upload(stranger, "other.xml", 400)["error"])
            credit = raw.replace(b"<ubl:Invoice ", b"<ubl:CreditNote ").replace(b"</ubl:Invoice>", b"</ubl:CreditNote>")
            self.assertIn("Credit notes", desk.upload(credit, "credit.xml", 400)["error"])

    def test_inbox_folder_files_every_document(self):
        with plant_desk() as desk:
            inbox = desk.folder / "inbox"
            (inbox / "i11-vat-error.pdf").write_bytes((SAMPLES / "i11-vat-error.pdf").read_bytes())
            (inbox / "scan.pdf").write_bytes(b"not really a pdf")
            (inbox / "readme.txt").write_text("ignored")
            results = app.scan_inbox(min_age=0)
            self.assertEqual([result["file"] for result in results], ["i11-vat-error.pdf", "scan.pdf"])
            loaded = desk.api(f"/api/invoices/{results[0]['id']}")
            self.assertEqual(loaded["waiting_on"], ["AP clerk"])
            self.assertEqual(loaded["history"][0]["event"], "Supplier invoice received from the inbox folder")
            self.assertEqual(len(list((inbox / "processed").glob("*-i11-vat-error.pdf"))), 1)
            reasons = list((inbox / "rejected").glob("*-scan.pdf.reason.txt"))
            self.assertIn("Choose a PDF or e-invoice XML", reasons[0].read_text(encoding="utf-8"))
            self.assertTrue((inbox / "readme.txt").exists())
            self.assertEqual(app.scan_inbox(min_age=0), [])

    def test_a_broken_erp_export_keeps_the_previous_data(self):
        with plant_desk() as desk:
            broken = desk.folder / "exports" / "goods-receipts-broken.csv"
            broken.write_text("Beleg;Menge\n1;2\n", encoding="utf-8")
            state = desk.api("/api/desk")
            self.assertIn("lacks the columns", state["data_error"])
            self.assertIn("4500011201", state["orders"])
            broken.unlink()
            self.assertIsNone(desk.api("/api/desk")["data_error"])
            double = desk.folder / "exports" / "goods-receipts-overlap.csv"
            double.write_text((app.ROOT / "data" / "industrial" / "goods-receipts.csv").read_text(encoding="utf-8"),
                              encoding="utf-8")
            app.ensure_data()
            # The same receipt in two overlapping exports counts once, so nothing is received twice.
            self.assertEqual(sum(receipt["qty"] for receipt in app.IND["receipts"]["4500011209"]["10102"]), 3)

    def test_backup_copies_the_ledger_and_keeps_the_newest(self):
        with plant_desk() as desk:
            target = desk.folder / "backups"
            workspace = app.ROOT / "data" / "industrial" / "demo.json"
            for day in ("2026-12-05", "2026-12-06", "2026-12-07"):
                with patch.object(app, "now", clock(day)):
                    latest = app.backup(workspace, target, keep=2)
            self.assertEqual(sorted(path.name for path in target.iterdir()), ["20261206-090000", "20261207-090000"])
            self.assertEqual(sorted(path.name for path in latest.iterdir()),
                             ["catalogue.csv", "demo.json", "ledger.sqlite3"])
            copy = app.sqlite3.connect(latest / "ledger.sqlite3")
            try:
                self.assertEqual(copy.execute("SELECT COUNT(*) FROM invoices").fetchone()[0], 2)
                self.assertEqual(copy.execute("SELECT COUNT(*) FROM postings").fetchone()[0], 1)
            finally:
                copy.close()
            with self.assertRaises(ValueError):
                app.backup(workspace, target, keep=0)

    def test_contract_price_and_currency_checks(self):
        with TemporaryDirectory() as directory:
            app.configure_demo("industrial", directory)
            fields = app.extract((SAMPLES / "i01-clean.pdf").read_bytes())
            data = {**app.IND, "catalogue": {**app.IND["catalogue"]}}
            data["catalogue"]["10041"] = {**app.IND["catalogue"]["10041"], "contract_price": industrial.Decimal("17.00")}
            checked = industrial.review(json.loads(json.dumps(fields)), data, app.PROFILE)
            self.assertEqual(checked["lines"][0]["issues"], ["PO price above contract price 17.00"])
            self.assertEqual(checked["lines"][0]["routes"], ["Buyer"])
            fields["currency"] = "CHF"
            self.assertIn("Invoice currency must match the EUR purchase order", app.review(fields)["header_issues"])


if __name__ == "__main__":
    unittest.main()
