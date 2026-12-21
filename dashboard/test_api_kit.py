"""A portable, reproducible demo containing only the listed SIM files."""
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

if __package__:
    from . import api_kit, developer_api, market, market_stream, markets_page
else:
    import api_kit
    import developer_api
    import market
    import market_stream
    import markets_page


class DemoKit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sim = patch.dict(os.environ, ONEMARKET_ENV="SIM")
        sim.start()
        cls.addClassCleanup(sim.stop)
        cls.tape = market_stream.project(market.build_market())
        cls.pages = {
            "Markets.html": markets_page._render(cls.tape),
            "Developer.html": developer_api.explorer(developer_api.Replay(cls.tape)),
        }

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        for name, rel in api_kit.FILES.items():
            path = self.root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(self.pages[name] if name in self.pages else (api_kit.ROOT / rel).read_bytes())

    def test_fixed_members_checksums_and_metadata(self):
        first = api_kit.bundle(self.root)
        for folder in ("build/dashboard", "dashboard/kit", "sdk/python"):
            (self.root / folder / "unrelated.txt").write_text("excluded")
        os.utime(self.root / "dashboard/kit/demo.py", (10, 10))
        self.assertEqual(first, api_kit.bundle(self.root))
        names = {"Developer.html", "Markets.html", "README.md", "demo.py",
                 "contracts/openapi/market-data.v1.yaml", "sdk/python/onemarket.py"}
        with ZipFile(BytesIO(first)) as archive:
            self.assertIsNone(archive.testzip())
            self.assertEqual(archive.namelist(), sorted(names | {"SHA256SUMS"}))
            for info in archive.infolist():
                self.assertEqual(info.date_time, (1980, 1, 1, 0, 0, 0))
                self.assertEqual(info.external_attr >> 16, 0o100644)
                self.assertFalse(info.extra or info.comment)
            sums = "".join(f"{sha256(archive.read(name)).hexdigest()}  {name}\n" for name in sorted(names))
            self.assertEqual(archive.read("SHA256SUMS"), sums.encode())
            for name, data in self.pages.items():
                self.assertEqual(archive.read(name), data)

    def extract(self):
        extracted = self.root / "extracted"
        with ZipFile(BytesIO(api_kit.bundle(self.root))) as archive:
            archive.extractall(extracted)
        return extracted

    def run_demo(self, extracted, *args, mode="SIM", script=None):
        guard = """
import runpy, sys
def offline(event, args):
    if event.startswith("socket."):
        raise RuntimeError("network action in offline demo")
sys.addaudithook(offline)
sys.argv = sys.argv[1:]
"""
        return subprocess.run(
            [sys.executable, "-ISB", "-c", guard + (script or 'runpy.run_path(sys.argv[0], run_name="__main__")'),
             str(extracted / "demo.py"), *args],
            cwd=extracted, env={"ONEMARKET_ENV": mode}, timeout=15, text=True, capture_output=True)

    def test_extracted_example_without_checkout_packages_or_network(self):
        extracted = self.extract()
        result = self.run_demo(extracted)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("SYNTHETIC_REFERENCE", result.stdout)
        self.assertIn("Snapshot 255", result.stdout)
        self.assertEqual(result.stdout.count("Recovered"), 2)
        for expected in ("Recovered 256", "NEXA  SELL 640 at BDT 126.10", "Recovered 257",
                         "ORBT  SELL 900 at BDT 87.00", "Matched snapshot 257",
                         "1,120 at BDT 164.55", "1,390 at BDT 54.25", "1,720 at BDT 103.35"):
            self.assertIn(expected, result.stdout)
        for name in ("NEXA", "ORBT", "FLUX", "VELA", "AXIS"):
            self.assertEqual(result.stdout.count(f"  {name}  "), 3)
        self.assertNotEqual(self.run_demo(extracted, mode="DEV").returncode, 0)
        page = extracted / "Developer.html"
        page.write_bytes(page.read_bytes().replace(b'"quantity":640', b'"quantity":650'))
        changed = self.run_demo(extracted)
        self.assertNotEqual(changed.returncode, 0)
        self.assertIn("Recovered values differ", changed.stderr)
        self.assertEqual(changed.stdout, "")

    def test_exact_requests_both_spellings_and_import(self):
        extracted = self.extract()
        marker = b'<script id="api-data" type="application/json">'
        saved = json.loads(self.pages["Developer.html"].split(marker)[1].split(b"</script>")[0])
        self.assertEqual(len(saved), 31)
        paths = [prefix + path for prefix in ("", "/api") for path in saved]
        # Run the script entry point for every spelling under one offline guard.
        result = self.run_demo(extracted, *paths, script="""
import contextlib, io, json
for path in sys.argv[1:]:
    sys.argv[1:] = [path]
    with contextlib.redirect_stdout(io.StringIO()) as output:
        runpy.run_path(sys.argv[0], run_name="__main__")
    print(json.dumps(output.getvalue()))
""")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual([json.loads(line) for line in result.stdout.splitlines()],
                         [json.dumps(saved[p.removeprefix("/api")], indent=2, sort_keys=True)+"\n" for p in paths])
        demo = self.run_demo(extracted, script="""
import json
sys.path.insert(0, ".")
from demo import offline_client, recover
client = offline_client()
for symbols in (["NEXA", "ORBT"], ["FLUX", "VELA", "AXIS"]):
    snapshot = client.quotes(symbols, at=255)
    page = client.updates(symbols, snapshot["cursor"], limit=2)
    for _ in range(2):
        assert recover(client, symbols) == (snapshot, page)
    print(json.dumps(page))
""")
        self.assertEqual(demo.returncode, 0, demo.stderr)
        expected = []
        for symbols in ("NEXA,ORBT", "FLUX,VELA,AXIS"):
            cursor = saved[f"/v1/quotes?symbols={symbols}&at=255"]["cursor"]
            expected.append(saved[f"/v1/updates?symbols={symbols}&cursor={cursor}&limit=2"])
        self.assertEqual([json.loads(line) for line in demo.stdout.splitlines()], expected)

    def test_recovery_rejects_inconsistent_second_watchlist_before_printing(self):
        extracted = self.extract()
        source = self.pages["Developer.html"]
        marker = b'<script id="api-data" type="application/json">'
        raw = source.split(marker)[1].split(b"</script>")[0]
        saved = json.loads(raw)
        page = next(path for path in saved if path.startswith("/v1/updates?symbols=FLUX,"))
        candle = "/v1/candles?symbol=AXIS&interval=1m&at=257"
        quotes = "/v1/quotes?symbols=FLUX,VELA,AXIS&at=257"
        for fault in ("quantity", "candle", "partial", "quotes", "cursor", "missing", "duplicate"):
            with self.subTest(fault=fault):
                values = json.loads(raw)
                if fault == "quantity":
                    values[page]["updates"][1]["trades"][2]["quantity"] += 10
                elif fault == "candle":
                    values[candle]["candles"][-2]["volume"] += 10
                elif fault == "partial":
                    values[candle]["candles"][-1]["partial"] = False
                elif fault == "quotes":
                    values[quotes]["quotes"][1]["turnover_minor"] += 500
                elif fault == "cursor":
                    values[page]["cursor"] = values["/v1/quotes?symbols=NEXA,ORBT&at=257"]["cursor"]
                elif fault == "missing":
                    del values[page]
                edited = json.dumps(values, sort_keys=True, separators=(",", ":")).encode()
                if fault == "duplicate":
                    edited = b'{"/v1/instruments":null,' + edited[1:]
                (extracted / "Developer.html").write_bytes(source.replace(raw, edited))
                result = self.run_demo(extracted)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout, "")
                self.assertNotIn("Traceback", result.stderr)

    def test_refuse_other_arguments_without_echo(self):
        extracted = self.extract()
        for args in [("",), ("--secret-input",), ("/v1/instruments", "secret-input"),
                     ("/api/v1/quotes?at=255&symbols=NEXA,ORBT",), ("/v1/quotes?symbols=NEXA,ORBT&at=256",),
                     ("/api/v1/instruments?key=secret-input",), ("https://secret-input.invalid/v1/instruments",)]:
            with self.subTest(args=args):
                result = self.run_demo(extracted, *args)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout, "")
                self.assertNotIn("secret-input", result.stderr)
                self.assertNotIn("Traceback", result.stderr)
        denied = self.run_demo(extracted, "/api/v1/instruments", mode="PROD")
        self.assertNotEqual(denied.returncode, 0)
        self.assertNotIn("/api/v1/instruments", denied.stderr)

    def test_reject_changed_or_network_pages(self):
        for name, data in self.pages.items():
            path = self.root / "build/dashboard" / name
            path.write_bytes(data + b"extra content")
            with self.subTest(name=name), self.assertRaises(ValueError):
                api_kit.bundle(self.root)
            path.write_bytes(data)
        (self.root / "build/dashboard/Markets.html").write_bytes(markets_page.render_socket(8766, self.tape))
        with self.assertRaisesRegex(ValueError, "offline Markets"):
            api_kit.bundle(self.root)

    def test_reject_non_sim_and_linked_sources(self):
        for mode in ("", "DEV", "PROD"):
            with patch.dict(os.environ, ONEMARKET_ENV=mode), self.assertRaises(ValueError):
                api_kit.bundle(self.root)
        source = self.root / "sdk/python/onemarket.py"
        source.unlink()
        with self.assertRaises(FileNotFoundError):
            api_kit.bundle(self.root)
        source.symlink_to(api_kit.ROOT / "sdk/python/onemarket.py")
        with self.assertRaisesRegex(ValueError, "regular local file"):
            api_kit.bundle(self.root)
