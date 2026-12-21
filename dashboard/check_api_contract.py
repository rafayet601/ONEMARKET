"""Optional independent OpenAPI example audit with PyYAML and jsonschema 4."""
from collections import Counter
import json
from pathlib import Path
import re
from unittest import TestCase, main
from urllib.parse import parse_qsl, urlsplit

from jsonschema import Draft202012Validator, FormatChecker
import yaml

ROOT = Path(__file__).resolve().parents[1]


def unique(pairs):
    mapping = dict(pairs)
    if len(mapping) != len(pairs):
        raise ValueError("duplicate field")
    return mapping


def reject_number(value):
    raise ValueError(f"expected an integer, got {value}")


class Contract(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.spec = yaml.safe_load((ROOT / "contracts/openapi/market-data.v1.yaml").read_bytes())
        cls.paths = cls.spec["paths"]

    def resolve(self, node):
        if "$ref" not in node:
            return node
        self.assertTrue(node["$ref"].startswith("#/components/"))
        value = self.spec
        for key in node["$ref"][2:].split("/"):
            value = value[key]
        return value

    def validator(self, schema):
        # Resolve only local component references, including nested $ref siblings.
        return Draft202012Validator({"components": self.spec["components"], "allOf": [schema]},
                                    format_checker=FormatChecker())

    def response(self, op, status):
        response = self.resolve(op["responses"][status])
        return self.validator(response["content"]["application/json"]["schema"])

    def test_local_read_only_contract(self):
        self.assertEqual(self.spec["openapi"], "3.1.0")
        self.assertEqual(self.spec["servers"], [{"url": "http://127.0.0.1:8767"}])
        self.assertEqual(len(self.paths), 4)
        for path, methods in self.paths.items():
            self.assertTrue(path.startswith("/api/v1/"))
            self.assertEqual(list(methods), ["get"])
        for schema in self.spec["components"]["schemas"].values():
            Draft202012Validator.check_schema(schema)
        stack = [self.spec]
        while stack:
            node = stack.pop()
            if isinstance(node, dict):
                self.resolve(node)
                self.assertNotEqual(node.get("type"), "number")
                if node.get("type") == "integer":
                    self.assertIn(node["x-om-type"], ("int64", "uint64", "int128"))
                    self.assertTrue(node["x-om-unit"])
                stack.extend(node.values())
            elif isinstance(node, list):
                stack.extend(node)

    def test_recorded_requests_and_responses(self):
        html = (ROOT / "build/dashboard/Developer.html").read_text()
        payload, = re.findall(r'<script id="api-data" type="application/json">(.*?)</script>', html, re.S)
        examples = json.loads(payload, parse_constant=reject_number, parse_float=reject_number,
                              object_pairs_hook=unique)
        counts = Counter()
        for raw, body in examples.items():
            with self.subTest(request=raw):
                uri = urlsplit(raw)
                self.assertFalse(uri.fragment or uri.netloc or uri.scheme)
                path = "/api"+uri.path if uri.path.startswith("/v1/") else uri.path
                op = self.paths[path]["get"]
                args = unique(parse_qsl(uri.query, keep_blank_values=True, strict_parsing=True)) if uri.query else {}
                for ref in op.get("parameters", []):
                    p = self.resolve(ref)
                    if p["name"] not in args:
                        self.assertFalse(p.get("required"))
                        continue
                    value = args.pop(p["name"])
                    schema = p["schema"]
                    kind = self.resolve(schema)["type"]
                    if kind == "integer":
                        self.assertRegex(value, r"^[1-9][0-9]*$")
                        value = int(value)
                    elif kind == "array":
                        self.assertEqual((p["style"], p["explode"]), ("form", False))
                        value = value.split(",")
                    self.validator(schema).validate(value)
                self.assertFalse(args)
                validator = self.response(op, "200")
                validator.validate(body)
                self.assertFalse(validator.is_valid(dict(body, source="UNKNOWN")))
                self.assertFalse(validator.is_valid(dict(body, extra=True)))
                counts[path] += 1
        self.assertEqual(counts, {"/api/v1/instruments": 1, "/api/v1/quotes": 8,
                                  "/api/v1/candles": 20, "/api/v1/updates": 2})
        for symbols in ("NEXA,ORBT", "FLUX,VELA,AXIS"):
            before = examples[f"/v1/quotes?symbols={symbols}&at=255"]
            after = examples[f"/v1/quotes?symbols={symbols}&at=257"]
            page = examples[f"/v1/updates?symbols={symbols}&cursor={before['cursor']}&limit=2"]
            self.assertEqual(page["cursor"], after["cursor"])
            self.assertEqual([u["sequence"] for u in page["updates"]], [256, 257])
            for update in page["updates"]:
                self.assertEqual([t["symbol"] for t in update["trades"]], symbols.split(","))

    def test_keyed_server_contract(self):
        self.assertEqual(self.spec["security"], [{}, {"simBearer": []}])
        scheme = self.spec["components"]["securitySchemes"]["simBearer"]
        self.assertEqual((scheme["type"], scheme["scheme"]), ("http", "bearer"))
        for methods in self.paths.values():
            responses = methods["get"]["responses"]
            challenge = self.resolve(responses["401"])["headers"]["WWW-Authenticate"]
            self.assertTrue(challenge["required"])
            self.assertEqual(challenge["schema"]["const"], 'Bearer realm="OneMarket SIM"')
            delay = self.resolve(responses["429"])["headers"]["Retry-After"]
            self.assertTrue(delay["required"])
            check = self.validator(delay["schema"])
            for seconds in (1, 60):
                check.validate(seconds)
            for invalid in (0, 61, "tomorrow"):
                self.assertFalse(check.is_valid(invalid))

    def test_errors(self):
        cases = {"400": "invalid_query invalid_symbols invalid_interval out_of_range invalid_request",
                 "401": "invalid_key", "403": "local_get_required sim_required", "409": "snapshot_required",
                 "429": "rate_limited",
                 "414": "path_too_long invalid_request", "default": "unknown_route get_only invalid_request"}
        for methods in self.paths.values():
            for status in methods["get"]["responses"]:
                if status == "200":
                    continue
                validator = self.response(methods["get"], status)
                for code in cases[status].split():
                    body = dict(label="SYNTHETIC_REFERENCE", source="SIM", error=code)
                    validator.validate(body)
                    self.assertFalse(validator.is_valid(dict(body, error="unexpected")))
                    self.assertFalse(validator.is_valid(dict(body, stack="internal")))


if __name__ == "__main__":
    main()
