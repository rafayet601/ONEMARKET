"""Self-tests for lint_no_float, lint_pins and check_env."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, SCRIPTS)

import check_env  # noqa: E402
import lint_no_float  # noqa: E402
import lint_pins  # noqa: E402

HEX = "0123456789abcdef" * 4
# Assembled here so that the pin lint does not flag its own test data.
LATEST = "late" + "st"


def write(root, files):
    for rel, text in files.items():
        path = os.path.join(root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)


def float_tokens(rel, text):
    with tempfile.TemporaryDirectory(suffix=" with space") as root:
        write(root, {rel: text})
        return [f.token for f in lint_no_float.scan_trees(root)[0]]


class NoFloatRejects(unittest.TestCase):
    CASES = [
        ("cpp/a/price.hpp", "double price;"),
        ("cpp/a/x.hpp", "float x;"),
        ("cpp/a/x.hpp", "long double x;"),
        ("cpp/a/x.hpp", "std::float64_t x;"),
        ("cpp/a/x.hpp", "std::chrono::duration<double> d;"),
        ("cpp/a/x.cpp", "auto fee = 0.5;"),
        ("cpp/a/x.cpp", "auto fee = .5;"),
        ("cpp/a/x.cpp", "auto fee = 5.;"),
        ("cpp/a/x.cpp", "auto fee = 1e3;"),
        ("cpp/a/x.cpp", "auto fee = 1'000.5;"),
        ("cpp/a/x.cpp", "auto fee = 0x1.8p3;"),
        ("cpp/a/x.cpp", "auto fee = std::stod(text);"),
        ("cpp/a/x.cpp", 'auto s = R"(a " b)"; double d;'),
        ("cpp/a/x.cpp", "auto n = 1'000; double d; char c = 'x';"),
        ("cpp/a/x.cpp", "/* note */ double d;"),
        ("go/a/money.go", "var m float64"),
        ("go/a/x.go", "var m float32"),
        ("go/a/x.go", "var m complex128"),
        ("go/a/x.go", "m := 1.5"),
        ("go/a/x.go", "m := 1_000e3"),
        ("go/a/x.go", "m := 2i"),
        ("go/a/x.go", "v, err := strconv.ParseFloat(s, 64)"),
        ("go/a/x.go", "var m big.Float"),
        ("go/a/x.go", "s := `raw`; var m float64"),
        ("contracts/proto/a.proto", "message M { double price = 1; }"),
        ("contracts/proto/a.proto", "message M { repeated float fee = 1; }"),
        ("contracts/proto/a.proto", "message M { google.protobuf.DoubleValue p = 1; }"),
        ("contracts/proto/a.proto", "message M { google.protobuf.Struct p = 1; }"),
        ("contracts/events/a.json", '{"properties": {"fee": {"type": "number"}}}'),
        ("contracts/events/a.json", '{"properties": {"fee": {"type": ["null", "number"]}}}'),
        ("contracts/events/a.json", '{"example": 10.25}'),
        ("contracts/events/a.json", '{"example": 1e3}'),
        ("contracts/events/a.avsc", '{"name": "fee", "type": "double"}'),
        ("contracts/events/a.jsonl", '{"a": 1}\n{"a": 1.5}\n'),
        ("contracts/openapi/a.yaml", "fee: {type: number}"),
        ("contracts/openapi/a.yaml", "fee: {type: string, format: double}"),
        ("contracts/openapi/a.yaml", "a: 1\n---\nexample: 1.5\n"),
        ("contracts/sbe/a.xml", '<type name="p" primitiveType="double"/>'),
        ("db/postgres/a.sql", "CREATE TABLE t (fee REAL);"),
        ("db/postgres/a.sql", "CREATE TABLE t (fee double precision);"),
        ("db/postgres/a.sql", "CREATE TABLE t (fee float8);"),
        ("db/postgres/a.sql", "CREATE FUNCTION f() AS $$ DECLARE x float; $$;"),
        ("db/clickhouse/a.sql", "CREATE TABLE t (fee Nullable(Float64));"),
        ("db/clickhouse/a.sql", "CREATE TABLE t (fee Float32);"),
        # Nothing goes unchecked silently.
        ("contracts/events/a.json", "{not json"),
        ("contracts/a.thrift", "struct A {}"),
        ("cpp/a/x.py", "x = 1.5"),
        ("cpp/a/x.py", "x = 1e3"),
        ("cpp/a/x.py", "x = 2j"),
        ("cpp/a/x.py", "x = float(y)"),
        ("cpp/a/x.py", "x = list(map(float, y))"),
        ("cpp/a/x.py", "def f(x: float): pass"),
        ("cpp/a/x.py", "x = a / b"),
        ("cpp/a/x.py", "x /= 2"),
        ("cpp/a/x.py", "import random"),
        ("cpp/a/x.py", "import numpy.linalg as n"),
        ("cpp/a/x.py", "from decimal import Decimal"),
        ("cpp/a/x.py", "def f():\n    from math import sqrt"),
        ("cpp/a/x.py", "def broken(:"),
        # Every tree that holds values or the code that handles them.
        ("tools/fixturegen/main.go", "package main\nvar price float64 = 104.25"),
        ("tools/settleportfolio/main.go", "package main\nvar settleAmount = 0.5 * 3"),
        ("config/rules/a.json", '{"fee_bps":2.5}'),
        ("config/a.yaml", "fee_bps: 2.5"),
        ("tests/fixtures/sim/session.json", '{"orders": [{"qty_units": 10.5}]}'),
        ("tests/fixtures/md/a.ndjson", '{"qty_units": 10}\n{"qty_units": 1e1}\n'),
        ("tests/property/a.cpp", "double price;"),
        ("tools/a.txt", "1.5"),
        # Functions that return a double without naming one.
        ("go/common/fixedpoint/a.go", 'import "math"\nfunc f() int64 { return int64(math.Sqrt(math.Pi * 3)) }'),
        ("go/a/x.go", "v := math.Round(x)"),
        ("go/a/x.go", "v := math . Floor(x)"),
        ("go/a/x.go", "v := math.Inf(1)"),
        ("go/a/x.go", "v := math.MaxFloat64"),
        ("go/a/x.go", 'import m "math"'),
        ("go/a/x.go", 'import (\n\t. "math"\n)'),
        ("go/a/x.go", 'import (\n\t"math/cmplx"\n)'),
        ("go/a/x.go", "v := elapsed.Seconds()"),
        ("go/a/x.go", "s := strconv.FormatFloat(v, 'f', 2, 64)"),
        ("cpp/common/src/fixed_point.cpp", "auto r = std::sqrt(a) * 3;"),
        ("cpp/a/x.cpp", "auto r = sqrt(a);"),
        ("cpp/a/x.cpp", "auto r = ::pow (a, 2);"),
        ("cpp/a/x.cpp", "auto r = sqrtl(a);"),
        ("cpp/a/x.cpp", "auto r = __builtin_floor(a);"),
        ("cpp/a/x.cpp", "using std::llround;"),
        ("cpp/a/x.cpp", "#include <cmath>"),
        ("cpp/a/x.cpp", "# include <math.h>"),
        ("cpp/a/x.cpp", "auto r = std::numbers::pi_v<T>;"),
        ("cpp/a/x.cpp", "std::uniform_real_distribution<> d;"),
        ("tools/a.py", "fee = amount / divisor"),
        ("tools/a.py", "import cmath"),
        ("tools/a.sh", "fee=$(echo \"$a * 1.5\" | bc -l)"),
        ("tools/a.sh", "awk '{print $1 / 3}' x"),
        ("tools/a.sh", "printf '%.2f' \"$x\""),
    ]

    def test_rejected(self):
        for rel, text in self.CASES:
            with self.subTest(rel=rel, text=text):
                self.assertTrue(float_tokens(rel, text))


class NoFloatAccepts(unittest.TestCase):
    CASES = [
        ("cpp/a/price.hpp", "std::int64_t price_ticks = 1'000;"),
        ("cpp/a/x.hpp", "// double entry\n/* float\n 1.5 */ int x;"),
        ("cpp/a/x.hpp", 'auto s = "double 1.5 \\" float"; char c = \'"\'; int x;'),
        ("cpp/a/x.hpp", 'auto s = R"x(double )" 1.5)x"; int y;'),
        ("cpp/a/x.hpp", "auto x = 0x1E5 + 0b101 + 5_price + 10ull;"),
        ("cpp/a/x.hpp", "int floating = doubled + afloat;"),
        ("go/a/x.go", "// float64\nvar m int64 = 1_000"),
        ("go/a/x.go", 's := "float64 1.5"; r := `float32`; c := \'"\''),
        ("go/a/x.go", "v := xs[1:2]; w := 0xE5"),
        ("contracts/proto/a.proto", "// double\nmessage M { int64 price_ticks = 1; }"),
        ("contracts/events/a.json", '{"properties": {"type": {"type": "integer"}}, "n": 10}'),
        ("contracts/events/a.json", '{"description": "never a number or 1.5"}'),
        ("contracts/openapi/a.yaml", "openapi: 3.1.0\nfee: {type: integer, format: int64}"),
        ("contracts/sbe/a.xml", '<!-- type="double" --><type primitiveType="int64"/>'),
        ("db/postgres/a.sql", "-- real\nCREATE TABLE t (n bigint, s text DEFAULT 'float');"),
        ("db/postgres/README.md", "float"),
        ("docs/a/x.go", "var outside_scanned_trees float64"),
        ("go/a/x.go", 'import "math"\nv := math.MaxInt64 - math.MinInt64 + math.MaxUint32 + math.MaxInt'),
        ("go/a/x.go", 'import (\n\t"fmt"\n\t"math"\n\t"math/big"\n\t"math/bits"\n)'),
        ("go/a/x.go", '// math.Sqrt and m "math"\ns := "math.Sqrt"; v := a.math.Sqrt'),
        ("cpp/a/x.cpp", '// std::sqrt(a)\nauto s = "pow(1)"; std::expected<int, E> v; throw std::logic_error("x");'),
        ("cpp/a/x.cpp", "int floor = 1; auto v = book.round(2) + round_half_even(3) + random.below(4);"),
        ("cpp/a/x.cpp", "#include <cstdint>\n#include <numeric>"),
        ("tools/a.py", "p = folder / f'{n}.json'\nq = folder / str(n)\nr = folder / (n + '.json')\ns = folder / 'a' / n"),
        ("tools/a.sh", "# bc and awk\nMIN_GO=1.25\nx=$((7 / 2)); printf '%s %d' a 1; ls .bc a-dc"),
        ("tools/requirements-ci.txt", "PyYAML==6.0.3"),
        ("tools/__pycache__/a.cpython-312.pyc", "1.5"),
        ("tests/fixtures/md/a.ndjson", '{"qty_units": 10}\n{"note": "1.5"}\n'),
        ("cpp/a/x.py", "# float 1.5\n'''float 1.5'''\nx = 'random 1.5'\ny = 0x1E5 + 7 // 2"),
        ("cpp/a/x.py", "if isinstance(x, (float, int)): raise TypeError"),
        ("cpp/a/x.py", "import json, randomness\np = root / 'a' / 'b'\nfloating = afloat"),
        ("cpp/a/x.py", "from . import random_names"),
    ]

    def test_accepted(self):
        for rel, text in self.CASES:
            with self.subTest(rel=rel, text=text):
                self.assertEqual(float_tokens(rel, text), [])


class NoFloatAllowlist(unittest.TestCase):
    ENTRY = {"path": "cpp/bench/stats.cpp", "token": "double", "count": 1, "reason": "r", "reviewed_by": "x"}
    FINDING = lint_no_float.Finding("cpp/bench/stats.cpp", 3, "double")

    def apply(self, findings, **changes):
        return lint_no_float.apply_allowlist(findings, [dict(self.ENTRY, **changes)])

    def test_reviewed_entry_is_honoured(self):
        self.assertEqual(self.apply([self.FINDING]), ([], []))

    def test_bad_entries_are_errors(self):
        self.assertTrue(self.apply([])[1], "stale")
        self.assertTrue(self.apply([self.FINDING] * 2)[1], "count grew")
        self.assertTrue(self.apply([self.FINDING], reviewed_by="")[1], "unreviewed")
        self.assertTrue(self.apply([self.FINDING], count=True)[1], "count type")

    def test_booked_value_paths_are_refused(self):
        for path in ("cpp/common/price.hpp", "go/settlement_mock/a.go", "cpp/bench/fee.cpp"):
            finding = lint_no_float.Finding(path, 1, "double")
            remaining, errors = self.apply([finding], path=path)
            self.assertEqual(remaining, [finding])
            self.assertTrue(errors)

    def test_expressions_naming_booked_values_are_refused(self):
        for token in ("qty / 2", "order.price_ticks / lots", "cash / n", "notional / 100"):
            with self.subTest(token=token):
                finding = lint_no_float.Finding("tools/a.py", 1, token)
                remaining, errors = self.apply([finding], path="tools/a.py", token=token)
                self.assertEqual(remaining, [finding])
                self.assertTrue(errors)

    def test_an_exception_covers_one_expression(self):
        with tempfile.TemporaryDirectory() as root:
            write(root, {"tools/a.py": "p = root / name\n"})
            entry = dict(self.ENTRY, path="tools/a.py", token="root / name")
            self.assertEqual(lint_no_float.apply_allowlist(lint_no_float.scan_trees(root)[0], [entry]), ([], []))
            write(root, {"tools/a.py": "p = elapsed / runs\n"})
            findings, errors = lint_no_float.apply_allowlist(lint_no_float.scan_trees(root)[0], [entry])
            self.assertEqual([f.token for f in findings], ["elapsed / runs"])
            self.assertTrue(errors)

    def test_an_import_exception_does_not_cover_float_calls(self):
        self.assertEqual(float_tokens("tests/a.py", "import random\nr = random.Random(1)\nr.randint(1, 2)\nr.uniform(1, 2)"),
                         ["import random", "r.uniform"])
        self.assertEqual(float_tokens("tests/a.py", "import statistics as s\ns.median(x)"), ["import statistics", "statistics.median"])

    def test_negative_samples_cannot_be_allowlisted(self):
        path = lint_no_float.SAMPLES + "invalid.float-price.json"
        self.assertTrue(self.apply([self.FINDING._replace(path=path)], path=path)[1])


class NoFloatNegativeSamples(unittest.TestCase):
    NAME = "invalid.float-price.json"
    LISTED = {"file": NAME, "expect": "invalid", "rejected_by": "lexical"}

    def lint(self, name, text, *listed, folder=lint_no_float.SAMPLES):
        with tempfile.TemporaryDirectory(suffix=" with space") as root:
            write(root, {
                folder + name: text,
                lint_no_float.SAMPLES + "manifest.json": json.dumps({"samples": list(listed)}),
            })
            findings = lint_no_float.scan_trees(root)[0]
            return lint_no_float.apply_float_samples(findings, lint_no_float.float_samples(root))

    def test_exempt_with_a_float_passes(self):
        for name in lint_no_float.FLOAT_SAMPLES:
            for number in ("104.25", "10425.0", "5e2", "-1.5E-3"):
                with self.subTest(name=name, number=number):
                    self.assertEqual(self.lint(name, '{"p": %s}' % number, dict(self.LISTED, file=name)), [])

    def test_exempt_without_a_float_fails(self):
        for text in ('{"p": 1}', '{"p": "1.5"}', '{"p": null}', "{broken 1.5", '{"type": "number"}'):
            with self.subTest(text=text):
                self.assertTrue(self.lint(self.NAME, text, self.LISTED))

    def test_exempt_but_deleted_fails(self):
        self.assertTrue(self.lint("other.json", "{}", self.LISTED))

    def test_valid_sample_with_a_float_fails(self):
        name = "valid.float-price.json"
        self.assertTrue(self.lint(name, '{"p": 1.5}', dict(self.LISTED, file=name)))

    def test_unlisted_or_wrongly_listed_fails(self):
        for listed in (
            [],
            [dict(self.LISTED, rejected_by="schema")],
            [dict(self.LISTED, expect="valid")],
            [self.LISTED, dict(self.LISTED, rejected_by="schema")],
        ):
            with self.subTest(listed=listed):
                self.assertTrue(self.lint(self.NAME, '{"p": 1.5}', *listed))

    def test_other_lexical_samples_follow_the_normal_rule(self):
        name = "invalid.null-correlation-id.json"
        listed = dict(self.LISTED, file=name)
        self.assertEqual(self.lint(name, '{"p": null}', listed), [])
        self.assertTrue(self.lint(name, '{"p": 1.5}', listed))

    def test_other_folders_are_not_exempt(self):
        for folder in ("contracts/samples/", lint_no_float.SAMPLES + "sub/"):
            with self.subTest(folder=folder):
                findings = self.lint(self.NAME, '{"p": 1.5}', self.LISTED, folder=folder)
                self.assertIn(folder + self.NAME, [f.path for f in findings])


class Pins(unittest.TestCase):
    def errors(self, rel, text):
        with tempfile.TemporaryDirectory(suffix=" with space") as root:
            write(root, {rel: text})
            return lint_pins.scan(root)[0]

    def test_rejected(self):
        good = "FROM a:1@sha256:%s AS b\n" % HEX
        for rel, text in [
            ("deploy/docker-compose.yml", "services: {a: {image: postgres}}"),
            ("deploy/docker-compose.yml", "services: {a: {image: 'postgres:17.1'}}"),
            ("deploy/docker-compose.yml", "services: {a: {image: 'postgres@sha256:%s'}}" % HEX),
            ("deploy/docker-compose.yml", "services: {a: {image: 'postgres:%s@sha256:%s'}}" % (LATEST, HEX)),
            ("deploy/docker-compose.yml", "services: {a: {image: 'postgres:17@sha256:abc'}}"),
            ("deploy/docker-compose.yml", "services: {a: {image: '${IMG:-postgres:17}'}}"),
            ("other/compose.yaml", "services: {a: {image: 'postgres:17'}}"),
            (".github/workflows/a.yml", "steps: [{uses: actions/checkout@v4}]"),
            (".github/workflows/a.yml", "steps: [{uses: 'docker://alpine:3'}]"),
            (".github/workflows/a.yml", "jobs: {a: {container: 'alpine:3'}}"),
            (".github/workflows/a.yml", "jobs: {a: {runs-on: ubuntu-%s}}" % LATEST),
            (".github/workflows/a.yml", "with: {version: %s}" % LATEST),
            ("cpp/Dockerfile", "FROM debian:12\n"),
            ("cpp/Dockerfile", good + "COPY --from=debian:12 /a /b\n"),
            ("tools/scripts/a.sh", "go install example.com/x@%s" % LATEST),
            ("Makefile", "x:\n\tdocker pull alpine:%s\n" % LATEST),
        ]:
            with self.subTest(rel=rel, text=text):
                self.assertTrue(self.errors(rel, text))

    def test_accepted(self):
        for rel, text in [
            ("deploy/docker-compose.yml", "services: {a: {image: 'ghcr.io/a/b:1.2@sha256:%s'}}" % HEX),
            (".github/workflows/a.yml", "steps: [{uses: 'actions/checkout@%s'}]" % HEX[:40]),
            (".github/workflows/a.yml", "steps: [{uses: ./local}]"),
            (".github/workflows/a.yml", "jobs: {a: {runs-on: ubuntu-24.04}}"),
            ("cpp/Dockerfile", "FROM a:1@sha256:%s AS b\nFROM scratch\nCOPY --from=b /a /b\n" % HEX),
        ]:
            with self.subTest(rel=rel, text=text):
                self.assertEqual(self.errors(rel, text), [])


class ShellPins(unittest.TestCase):
    PIN = "ghcr.io/a/b:1.2@sha256:%s" % HEX

    def errors(self, script):
        found = []
        for rel, text in (
            ("tools/scripts/a.sh", script),
            (".github/workflows/a.yml", json.dumps({"jobs": {"a": {"steps": [{"run": script}]}}})),
            ("Makefile", "x:\n\t" + script.replace("\n", "\n\t")),
        ):
            with tempfile.TemporaryDirectory(suffix=" with space") as root:
                write(root, {rel: text, "deploy/tool-images.yaml": json.dumps({"tools": {"syft": {"image": self.PIN}}})})
                found.append(bool(lint_pins.scan(root)[0]))
        self.assertEqual(len(set(found)), 1, "file types disagree: %s" % found)
        return found[0]

    def test_rejected(self):
        for script in [
            "docker run alpine",
            "docker run alpine:3.20 true",
            "docker run --rm -v a:b -e X=1 alpine:3.20",
            "docker run --name x \\\n  --rm \\\n  alpine:3.20",
            "docker container run alpine:3.20",
            "docker image pull alpine:3.20",
            "docker pull ghcr.io/a/b:1.2",
            "docker create -it alpine:3.20",
            "docker run $IMAGE",
            "docker run --label %s alpine:3.20" % self.PIN,
            'image="$(tool_image syft)"\nimage=alpine\ndocker run "$image"',
            'docker run "$(tool_image unknown)"',
            'docker run "unclosed',
            "true && docker run alpine:3.20",
            "pip install pyyaml",
            "pip3 install pyyaml==6.0.3",
            "python3 -m pip install -r requirements.txt",
            "curl -sSfL https://example.com/i | sh",
            "curl -sSfL https://example.com/i | sudo bash -s -- -b /x",
            "curl https://example.com/i |\n  bash",
            "wget -qO- https://example.com/i | tee x | python3",
            "bash <(curl https://example.com/i)",
            'sh -c "$(curl https://example.com/i)"',
            'eval "$(wget -O- https://example.com/i)"',
            "go install example.com/x/cmd/y",
            "go install example.com/x/cmd/y@v1",
            "go install example.com/x/cmd/y@main",
            "go run example.com/x@v1.2",
            '"$GO" install example.com/x@master',
        ]:
            with self.subTest(script=script):
                self.assertTrue(self.errors(script))

    def test_accepted(self):
        for script in [
            "docker run --rm --network none -v a:b %s true" % self.PIN,
            'docker run --rm "$(tool_image syft)" scan',
            'docker run --rm "$(python3 tools/scripts/lint_pins.py --print-tool-image syft)" -color',
            'image="$(tool_image syft)" || exit 1\ndocker create -e A=1 "$image" x',
            "docker volume create x; docker cp a b:/c; docker ps",
            "# docker run alpine",
            "python3 -m pip install --require-hashes \\\n  -r requirements.txt",
            "curl -sSf https://example.com/i -o file",
            "curl https://example.com/i | tar -xz",
            "go install example.com/x/cmd/y@v1.2.3",
            "go run ./tools/schemactl check",
            "go test -run X ./...",
        ]:
            with self.subTest(script=script):
                self.assertFalse(self.errors(script))


class EnvironmentCeiling(unittest.TestCase):
    def check(self, process_value, text=None):
        if text is None:
            return check_env.check(process_value, None)[0]
        with tempfile.TemporaryDirectory(suffix=" with space") as root:
            write(root, {"env": text})
            return check_env.check(process_value, os.path.join(root, "env"))[0]

    def test_accepted(self):
        for args in [("DEV",), ("SIM",), (None, "ONEMARKET_ENV=SIM\n"), (None, 'export ONEMARKET_ENV="DEV" # x\n'), ("SIM", "A=1\n")]:
            with self.subTest(args=args):
                self.assertEqual(self.check(*args), [])

    def test_rejected(self):
        above = ["PROD", "PREPROD", "BROKER-PILOT", "VENDOR-CERT"]
        for value in above + ["", "sim", "SIM ", "SIM,DEV", "SIMULATION"]:
            with self.subTest(value=value):
                self.assertTrue(self.check(value))
        for value in above:
            with self.subTest(file_value=value):
                self.assertTrue(self.check("SIM", "ONEMARKET_ENV=%s\n" % value))
        self.assertTrue(self.check(None, "A=1\n"), "unset everywhere")
        self.assertTrue(self.check(None, "ONEMARKET_ENV=%s\nONEMARKET_ENV=SIM\n" % above[0]), "shadowed")


class ExitCodes(unittest.TestCase):
    """The lints are only useful if a finding fails the build."""

    def run_script(self, name, *args, **env):
        command = [sys.executable, os.path.join(SCRIPTS, name)] + list(args)
        return subprocess.run(command, env=dict(os.environ, **env), stdout=subprocess.PIPE, stderr=subprocess.PIPE).returncode

    def test_exit_codes(self):
        with tempfile.TemporaryDirectory(suffix=" with space") as root:
            # Not the live allowlist: its entries would be stale in an empty tree.
            write(root, {"allow.json": '{"allow": []}'})
            floats = ("lint_no_float.py", "--root", root, "--allowlist", os.path.join(root, "allow.json"))
            self.assertEqual(self.run_script(*floats), 0)
            self.assertEqual(self.run_script("lint_pins.py", "--root", root), 0)
            write(root, {"go/a/x.go": "var m float64", "deploy/a.yml": "image: alpine"})
            self.assertEqual(self.run_script(*floats), 1)
            self.assertEqual(self.run_script("lint_pins.py", "--root", root), 1)
        self.assertEqual(self.run_script("check_env.py", ONEMARKET_ENV="SIM"), 0)
        self.assertEqual(self.run_script("check_env.py", ONEMARKET_ENV="PROD"), 1)


if __name__ == "__main__":
    unittest.main()
