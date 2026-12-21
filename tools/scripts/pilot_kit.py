"""Build a private Linux SIM pilot kit from the full source checkout."""
import gzip
import hashlib
import io
import os
from pathlib import Path
import sys
import tarfile
import tempfile

from deterministic_tar import normalise

ROOT = Path(__file__).resolve().parents[2]
GUIDE = "docs/runbooks/pilot-kit-start.md"

# Review additions here explicitly. Never crawl developer directories, copy
# build outputs, or depend on whether the current files have been committed.
SOURCES = {
    "": ".env.example CMakeLists.txt CMakePresets.json Makefile go.mod go.sum",
    "cmake": "OneMarket.cmake ThirdParty.cmake Toolchain.cmake",
    "cmake/third_party": "components.json",
    "cmake/third_party/doctest": "LICENSE.txt main.cpp",
    "cmake/third_party/doctest/doctest": "doctest.h",
    "config": "README.md",
    "config/rules": """
        README.md syn-access.r1.json syn-disclosure.r1.json syn-gross.r1.json syn-review.r1.json
        syn-scrip-netting-inactive.r1.json syn-settlement-t1-inactive.r1.json
    """,
    "config/synthetic": "mvp.json syn-access.pin.json syn-disclosure.pin.json",
    "contracts/events": """
        README.md envelope.v1.schema.json onemarket.md.tick.v1.schema.json
        onemarket.sim.command.v1.schema.json onemarket.sim.outcome.v1.schema.json
        onemarket.trade.executed.v1.schema.json
    """,
    "contracts/events/samples": """
        invalid.bad-rule-set-id.json invalid.business-date-impossible.json
        invalid.business-date-year-zero.json invalid.duplicate-key.json invalid.event-id-not-v7.json
        invalid.exponent-quantity.json invalid.float-price-integral.json invalid.float-price.json
        invalid.md-tick-bad-instrument_id.json invalid.md-tick-bad-kind.json invalid.md-tick-bad-label.json
        invalid.md-tick-bad-price_ticks.json invalid.md-tick-bad-qty_units.json invalid.md-tick-bad-side.json
        invalid.md-tick-missing-instrument_id.json invalid.md-tick-missing-kind.json
        invalid.md-tick-missing-label.json invalid.md-tick-missing-price_ticks.json
        invalid.md-tick-missing-qty_units.json invalid.md-tick-missing-side.json
        invalid.missing-payload-trade-id.json invalid.missing-source-seq.json invalid.null-correlation-id.json
        invalid.occurred-at-after-int64.json invalid.occurred-at-before-1970.json
        invalid.occurred-at-impossible.json invalid.occurred-at-millis.json invalid.occurred-at-offset.json
        invalid.schema-without-version.json invalid.sim-command-bad-action.json
        invalid.sim-command-bad-command_id.json invalid.sim-command-bad-order_id.json
        invalid.sim-command-bad-price_ticks.json invalid.sim-command-bad-qty_units.json
        invalid.sim-command-missing-action.json invalid.sim-command-missing-command_id.json
        invalid.sim-command-missing-order_id.json invalid.sim-command-missing-price_ticks.json
        invalid.sim-command-missing-qty_units.json invalid.sim-outcome-bad-command_id.json
        invalid.sim-outcome-bad-order_id.json invalid.sim-outcome-bad-status.json
        invalid.sim-outcome-missing-command_id.json invalid.sim-outcome-missing-order_id.json
        invalid.sim-outcome-missing-status.json invalid.source-seq-over-uint64.json
        invalid.source-seq-zero.json invalid.string-price.json invalid.unknown-field.json
        invalid.uppercase-rule-set-id.json invalid.zero-quantity.json manifest.json
        valid.md-tick.canonical.json valid.sim-command.canonical.json valid.sim-outcome.canonical.json
        valid.trade-executed.canonical.json valid.trade-executed.integers-beyond-2p53.canonical.json
        valid.trade-executed.json
    """,
    "contracts/events/test-vectors": """
        canonical-json.v1.json durable-mark-negative.v1.json envelope-fields.v1.json fixed-point.v1.json
        journal.v1.json prng.v1.json rule-pack.v1.json uuidv7.v1.json
    """,
    "contracts/openapi": "README.md market-data.v1.yaml",
    "cpp": "CMakeLists.txt",
    "cpp/bench": "CMakeLists.txt book_probe.cpp md_load.cpp sim_load.cpp",
    "cpp/common": "CMakeLists.txt",
    "cpp/common/fuzz": "json_fuzz.cpp",
    "cpp/common/include/onemarket/common": """
        crc32c.hpp envelope.hpp environment.hpp error.hpp fixed_point.hpp int128.hpp json.hpp prng.hpp
        sha256.hpp time.hpp uuid.hpp
    """,
    "cpp/common/src": "ascii.hpp envelope.cpp fixed_point.cpp json.cpp prng.cpp sha256.cpp time.cpp uuid.cpp",
    "cpp/common/tests": """
        envelope_test.cpp environment_test.cpp fixed_point_property_test.cpp fixed_point_test.cpp
        gen_vectors.py hash_test.cpp journal_layout.hpp json_property_test.cpp json_test.cpp
        prng_property_test.cpp prng_test.cpp text_property_test.cpp uuid_test.cpp vectors_support.hpp
        wide_oracle.hpp
    """,
    "cpp/exchange_sim": "CMakeLists.txt",
    "cpp/exchange_sim/src": """
        book_test.cpp continuous.cpp journal.cpp journal.hpp main.cpp order_book.cpp order_book.hpp router.cpp
        router.hpp router_test.cpp
    """,
    "cpp/md_reconstructor": "CMakeLists.txt book.cpp book.hpp book_test.cpp main.cpp",
    "cpp/risk_gateway": "CMakeLists.txt main.cpp",
    "dashboard": """
        amend.js amendment.py api_explorer.html api_explorer.js api_explorer_check.js api_kit.py
        api_listener_test.py api_recovery.py app.js bench_api.py bench_market_stream.py benchmark.py
        browser_check.js browser_check.py browser_review.py build.py capacity.py capacity_audit.py
        check_api_contract.py developer_api.py drill.js evidence.py feed.js feed.py flow.js flow.py
        gateway_fixture.py halt.py index.html market.py market_stream.py markets.css markets.html
        markets_browser.js markets_browser_reconnect.py markets_controller.js markets_page.py
        markets_server.py markets_server_test.py markets_view.js order_history.js practice.py read_server.py
        recovery.py requirements-markets.txt sandbox_access.py scenario.py storage.py style.css
        test_amendment.py test_api_kit.py test_api_recovery.py test_app.js test_bench_api.py test_benchmark.py
        test_browser_check.py test_browser_review.py test_cancel_all.py test_capacity.py test_desk_crash.py
        test_developer_api.py test_evidence.py test_feed.py test_flow.py test_flow_audit.py test_halt.py
        test_market.py test_market_chart.js test_market_load.py test_market_stream.py test_markets.js
        test_markets_browser_reconnect.py test_markets_page.py test_order_history.py test_order_inspector.js
        test_practice.py test_read_server.py test_receipt_timeline.py test_recovery.py test_replay_index.py
        test_sandbox_access.py test_scenario.py test_sdk.py test_sdk_http.py test_sdk_integrity.py
        test_storage.py test_transport.py test_watchlist.py test_watchlist_cli.py test_watchlist_crash.py
        test_watchlist_http.py watchlist.py
    """,
    "dashboard/kit": "README.md demo.py",
    "db/clickhouse/migrations": "0001_synthetic_ticks.sql",
    "docs/certification/load": "portfolio-stream.json receipts-512-partial.json receipts-512-restart.json",
    "go/common/canonjson": "encode.go parse.go struct.go value.go",
    "go/common/digest": "digest.go",
    "go/common/envelope": "envelope.go",
    "go/common/fixedpoint": "decimal.go int128.go round.go types.go",
    "go/common/ids": "ids.go",
    "go/common/internal/testvec": "testvec.go",
    "go/common/prng": "prng.go",
    "go/disclosure_mock": "filing.go publication.go",
    "go/internal/reference": "archive.go document.go",
    "go/internal/runenv": "runenv.go",
    "go/oms": """
        batch.go continuous.go continuous_execution.go continuous_pipe.go continuous_stream.go gateway.go
        replay_risk.go session.go stp.go
    """,
    "go/onboarding_mock": "workflow.go",
    "go/posttrade": "replay.go",
    "go/settlement_mock": "ledger.go portfolio.go receipts.go",
    "go/surveillance": "review.go",
    "sdk/python": "README.md onemarket.py",
    "tests/chaos": "continuous.py load_probe.py market_data.py md_load_probe.py simulator.py",
    "tests/fixtures/access": "application.json expected.json journey.json rejected.json verified.json",
    "tests/fixtures/disclosure": "amendment.json expected.json original.json",
    "tests/fixtures": "duplicate-execution.json",
    "tests/fixtures/md": "entitlements.json expected.json expected.ndjson",
    "tests/fixtures/mvp": "entitlement.json expected.json",
    "tests/fixtures/posttrade": """
        activity.json clean.json continuous.json expected-clean.json expected-failure.json
        expected-review.json failure.json labels.json review.json
    """,
    "tests/fixtures/sim": """
        arrival-gaps.json batch.json expected.json multi-expected.json multi.json portfolio.json risk.json
        scale-hashes.json session.json syn-book.r1.json
    """,
    "tests/property": "order_book_properties.cpp",
    "tools/accessctl": "main.go",
    "tools/cert-harness": "journey.py policy.py",
    "tools/disclosurectl": "main.go",
    "tools/fixturegen": "main.go scenario.json",
    "tools/omsrun": "main.go",
    "tools/posttrade": "main.go",
    "tools/receiptctl": "main.go",
    "tools/replayctl": "bench_feed.py replayctl.py requirements.txt subscribers.py",
    "tools/schemactl": "check.go compat.go load.go main.go samples.go",
    "tools/scripts": """
        assess_scale.py bench_continuous.py bench_receipts.py bootstrap.sh build.sh check_env.py
        check_linux_recovery.py check_receipt_restart.py common.sh docker_check.py pilot_checkpoint.py
        pilot_evidence.py pilot_linux.sh pilot_preflight.py requirements-ci.txt requirements.txt
        run_continuous.py
    """,
    "tools/scripts/tests": """
        test_linux_recovery.py test_pilot_checkpoint.py test_pilot_evidence.py test_pilot_linux.py
        test_pilot_preflight.py
    """,
    "tools/sessionctl": "main.go",
    "tools/settleportfolio": "main.go",
}


def bundle(root):
    if os.environ.get("ONEMARKET_ENV") != "SIM":
        raise ValueError("set ONEMARKET_ENV=SIM")
    files = [Path(folder, name) for folder, names in SOURCES.items() for name in names.split()]
    payload = {}
    for name in [*sorted(files), Path(GUIDE)]:
        path = root.joinpath(name)
        if (name.is_absolute() or ".." in name.parts or path.resolve(strict=True) != path
                or not path.is_file() or path.stat().st_nlink != 1):
            raise ValueError(f"unsafe pilot input: {name}")
        key = "START-HERE.md" if str(name) == GUIDE else str(name)
        if key in payload or key == "SHA256SUMS":
            raise ValueError(f"duplicate pilot input: {name}")
        payload[key] = path.read_bytes()
    payload["SHA256SUMS"] = "".join(
        f"{hashlib.sha256(data).hexdigest()}  {key}\n" for key, data in payload.items()
    ).encode()

    # Match deterministic_tar.py's sorted walk without staging source copies.
    out = io.BytesIO()
    with gzip.GzipFile("", "wb", fileobj=out, mtime=0) as zipped:
        with tarfile.open(fileobj=zipped, mode="w", format=tarfile.PAX_FORMAT) as archive:
            for key in sorted(payload, key=lambda k: (Path(k).parent.parts, k)):
                info = tarfile.TarInfo(key)
                info.size = len(payload[key])
                archive.addfile(normalise(info), io.BytesIO(payload[key]))
    return out.getvalue()


def create(root):
    data = bundle(root)
    parent = root / "build/pilot-kits"
    if parent.resolve() != parent:
        raise ValueError("redirected pilot output")
    parent.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix="kit.", dir=parent))
    path = folder / "OneMarket-Linux-Pilot.tar.gz"
    with path.open("xb") as out:
        out.write(data)
    return hashlib.sha256(data).hexdigest(), path.relative_to(root)


if __name__ == "__main__":
    try:
        print(*create(ROOT), sep="  ")
    except (OSError, ValueError, RuntimeError) as exc:
        sys.exit(f"pilot kit refused: {exc}")
