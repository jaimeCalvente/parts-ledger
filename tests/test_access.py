"""Who can reach the desk: host names, the plant's proxy, its sign-in header, /health and settings from the environment."""
import json
import os
import socket
import subprocess
import sys
import time
import unittest
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import app


@contextmanager
def desk(hosts="", proxies="", user_header=""):
    """The industrial demo on a temporary ledger, with the given access settings, over real HTTP."""
    with TemporaryDirectory() as directory:
        app.configure_demo("industrial", directory)
        app.initialize()
        app.configure_access(hosts, proxies, user_header)
        with app.ThreadingHTTPServer(("127.0.0.1", 0), app.Handler) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()

            def call(path, data=None, headers=None):
                request = Request(f"http://127.0.0.1:{server.server_port}{path}",
                                  data=json.dumps(data).encode() if data is not None else None,
                                  headers={"Content-Type": "application/json", **(headers or {})})
                try:
                    response = urlopen(request, timeout=10)
                except HTTPError as exception:
                    response = exception
                with response:
                    return response.status, json.loads(response.read() or b"null")

            try:
                yield call
            finally:
                server.shutdown()
                thread.join()
                app.configure_access()


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class Access(unittest.TestCase):
    def test_health_reports_the_ledger_and_data_problems_without_failing(self):
        with desk() as call:
            status, body = call("/health")
            self.assertEqual(status, 200)
            self.assertEqual(body, {"status": "ok", "ledger": True, "setup_error": False,
                                    "data_error": False, "inbox_waiting": 0})

    def test_unknown_host_names_and_other_sites_are_refused(self):
        with desk(hosts="ledger.plant.example") as call:
            self.assertEqual(call("/api/desk", headers={"Host": "attacker.example"})[0], 403)
            self.assertEqual(call("/api/desk", headers={"Host": "ledger.plant.example"})[0], 200)
            refused = call("/api/samples", {"name": "i02-price-above-po"},
                           {"Host": "ledger.plant.example", "Origin": "http://attacker.example"})
            self.assertEqual(refused[0], 403)

    def test_forwarded_headers_count_only_from_a_trusted_proxy(self):
        forwarded = {"X-Forwarded-Host": "ledger.plant.example", "X-Forwarded-Proto": "https",
                     "Origin": "https://ledger.plant.example"}
        with desk(hosts="ledger.plant.example", proxies="127.0.0.1") as call:
            self.assertEqual(call("/api/samples", {"name": "i02-price-above-po"}, forwarded)[0], 200)
        with desk(hosts="ledger.plant.example", proxies="10.0.0.0/8") as call:
            # Not from the proxy: the forwarded host and scheme are ignored, so the https origin does not match.
            self.assertEqual(call("/api/samples", {"name": "i02-price-above-po"}, forwarded)[0], 403)

    def test_the_proxy_sign_in_names_who_changed_an_invoice(self):
        with desk(proxies="127.0.0.1", user_header="X-Remote-User") as call:
            status, body = call("/api/samples", {"name": "i02-price-above-po"})
            self.assertEqual((status, body["error"]), (403, "Sign in through the plant's proxy before changing an invoice."))
            status, loaded = call("/api/samples", {"name": "i02-price-above-po"}, {"X-Remote-User": "a.weber"})
            self.assertEqual(status, 200)
            invoice = call(f"/api/invoices/{loaded['id']}")[1]
            status, held = call(f"/api/invoices/{loaded['id']}",
                                {"action": "hold", "note": "Asked supplier", "digest": invoice["digest"]},
                                {"X-Remote-User": "a.weber"})
            self.assertEqual(status, 200)
            self.assertEqual(held["history"][-1]["by"], "a.weber")
            # Reading needs no sign-in, so Docker's health check and the desk's first page still load.
            self.assertEqual(call("/health")[0], 200)
        with desk(proxies="10.0.0.0/8", user_header="X-Remote-User") as call:
            # A sign-in header from anyone but the proxy is ignored.
            self.assertEqual(call("/api/samples", {"name": "i02-price-above-po"}, {"X-Remote-User": "a.weber"})[0], 403)

    def test_a_sign_in_header_needs_a_trusted_proxy(self):
        with self.assertRaises(ValueError):
            app.configure_access(user_header="X-Remote-User")
        app.configure_access()

    def test_the_container_settings_come_from_the_environment(self):
        port = free_port()
        with TemporaryDirectory() as directory:
            env = {**os.environ, "PARTS_LEDGER_DEMO": "industrial", "PARTS_LEDGER_DATA_DIR": directory,
                   "PARTS_LEDGER_PORT": str(port), "PARTS_LEDGER_ALLOWED_HOSTS": "ledger.plant.example"}
            process = subprocess.Popen([sys.executable, str(app.ROOT / "app.py")], env=env, cwd=app.ROOT,
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                for _ in range(100):
                    try:
                        with urlopen(Request(f"http://127.0.0.1:{port}/health",
                                             headers={"Host": "ledger.plant.example"}), timeout=1) as response:
                            self.assertEqual(json.loads(response.read())["status"], "ok")
                            break
                    except (URLError, ConnectionError):
                        time.sleep(0.1)
                else:
                    self.fail("the desk did not start")
                self.assertTrue((Path(directory) / "demo-industrial" / "ledger.sqlite3").exists())
            finally:
                process.terminate()
                process.wait(timeout=10)

    def test_an_unknown_demo_name_in_the_environment_is_refused(self):
        env = {**os.environ, "PARTS_LEDGER_DEMO": "bakery"}
        result = subprocess.run([sys.executable, str(app.ROOT / "app.py")], check=False, env=env, cwd=app.ROOT,
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 2)
        self.assertIn("PARTS_LEDGER_DEMO", result.stderr)
