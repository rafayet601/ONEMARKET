# Works with GNU Make 3.81 and a checkout path that contains spaces. All logic
# lives in tools/scripts; recipes only use relative paths.
SHELL := /bin/bash
S := tools/scripts

.DEFAULT_GOAL := help

# The environment ceiling, checked while the Makefile is read, so no target can
# run above it: not help, not a stub, not one added later. ONEMARKET_ENV may come
# from the environment, the make command line, or the env file.
ifneq ($(origin ONEMARKET_ENV),undefined)
ifneq ($(ONEMARKET_ENV),DEV)
ifneq ($(ONEMARKET_ENV),SIM)
$(error ONEMARKET_ENV='$(ONEMARKET_ENV)' is not permitted; only DEV or SIM)
endif
endif
endif
ifneq ($(shell bash -c 'source $(S)/common.sh && echo ok'),ok)
$(error the environment check refused to continue)
endif
.PHONY: test-practice-loopback help bootstrap docker-check gen-contracts build test-unit test-property seed-synthetic dashboard dashboard-local dashboard-retained test-dashboard test-loopback test-browser test-browser-offline browser-review test-pilot pilot-kit pilot-preflight pilot-evidence pilot-checkpoint bench-dashboard markets-local test-markets-transport test-markets-loopback test-markets-browser bench-markets api-explorer api-local api-keyed api-sdk api-kit api-recovery api-watchlist bench-api test-api test-api-loopback \
        run-sim run-oms run-feed run-posttrade run-receipts test-linux-recovery bench-receipts run-access run-multi run-continuous test-recovery assess-scale test-history run-mvp test-crash test-cert traceability certify test-integration bench-local bench-stream down lint review-kit review-images sbom verify

# Targets that share a build directory must not run concurrently.
.NOTPARALLEL:

help:
	@echo "dashboard dashboard-local dashboard-retained test-dashboard test-loopback test-browser test-browser-offline browser-review test-pilot bench-dashboard"
	@echo "pilot-kit pilot-preflight pilot-evidence pilot-checkpoint PILOT_RUN=build/pilot/run.<id>"
	@echo "markets-local test-markets-transport test-markets-loopback test-markets-browser bench-markets"
	@echo "api-explorer api-local api-keyed api-sdk api-kit api-recovery api-watchlist bench-api test-api test-api-loopback"
	@echo "bootstrap docker-check gen-contracts build test-unit test-property seed-synthetic run-sim run-oms run-feed run-posttrade run-receipts test-linux-recovery bench-receipts run-access run-multi run-continuous test-recovery assess-scale test-history"
	@echo "run-mvp test-crash test-cert traceability certify test-integration bench-local bench-stream down lint review-kit review-images sbom verify"
	@echo "See docs/runbooks/local-dev.md"

docker-check:
	@python3 -B $(S)/docker_check.py

bootstrap:
	@bash $(S)/bootstrap.sh

gen-contracts:
	@bash $(S)/gen_contracts.sh

build:
	@bash $(S)/build.sh release

test-unit:
	@bash $(S)/test.sh unit

test-property:
	@bash $(S)/test.sh property

test-integration:
	@bash $(S)/integration.sh

down:
	@bash $(S)/down.sh

lint:
	@bash $(S)/lint.sh

review-kit:
	@python3 $(S)/review_kit.py

review-images:
	@python3 $(S)/review_images.py

sbom:
	@bash $(S)/sbom.sh

verify:
	@bash $(S)/verify.sh

seed-synthetic:
	@bash $(S)/seed_synthetic.sh

run-sim:
	@bash $(S)/run_sim.sh

run-oms: build
	@bash $(S)/run_oms.sh

run-feed: build
	@bash $(S)/run_feed.sh

run-posttrade: build
	@bash $(S)/run_posttrade.sh

run-receipts: build
	@ONEMARKET_ENV="$${ONEMARKET_ENV-SIM}" python3 -B $(S)/check_receipts.py

test-linux-recovery: build
	@ONEMARKET_ENV="$${ONEMARKET_ENV-SIM}" python3 -B $(S)/check_linux_recovery.py

bench-receipts: build
	@ONEMARKET_ENV="$${ONEMARKET_ENV-SIM}" python3 -B $(S)/bench_receipts.py

run-access: build
	@bash $(S)/run_access.sh

assess-scale: build
	@ONEMARKET_ENV="$${ONEMARKET_ENV-SIM}" python3 tools/scripts/assess_scale.py

test-history: build
	@PYTHONPATH="$$PWD/build/md-python$${PYTHONPATH:+:$$PYTHONPATH}" ONEMARKET_ENV="$${ONEMARKET_ENV-SIM}" python3 tests/integration/history.py

run-mvp: build
	@ONEMARKET_ENV="$${ONEMARKET_ENV-SIM}" python3 tools/cert-harness/journey.py

dashboard: build
	@ONEMARKET_ENV="$${ONEMARKET_ENV-SIM}" python3 -B dashboard/build.py

dashboard-local: build
	@ONEMARKET_ENV="$${ONEMARKET_ENV-SIM}" python3 -B dashboard/build.py --serve

dashboard-retained: build
	@ONEMARKET_ENV="$${ONEMARKET_ENV-SIM}" python3 -B dashboard/build.py --serve --retain

test-dashboard: api-kit
	@ONEMARKET_ENV="$${ONEMARKET_ENV-SIM}" python3 -B -Werror::ResourceWarning -m unittest discover -v -s dashboard
	@ONEMARKET_ENV="$${ONEMARKET_ENV-SIM}" node --test dashboard/test_app.js dashboard/test_markets.js dashboard/test_market_chart.js dashboard/test_order_inspector.js

MARKETS_PYTHON ?= python3

api-explorer: build
	@ONEMARKET_ENV="$${ONEMARKET_ENV-SIM}" python3 -B -m dashboard.developer_api --explorer

api-local: build
	@ONEMARKET_ENV="$${ONEMARKET_ENV-SIM}" python3 -B -m dashboard.developer_api --serve

api-keyed: build
	@ONEMARKET_ENV="$${ONEMARKET_ENV-SIM}" python3 -B -m dashboard.developer_api --keyed

api-sdk: build
	@ONEMARKET_ENV="$${ONEMARKET_ENV-SIM}" python3 -B -m sdk.python.onemarket

api-kit: dashboard
	@ONEMARKET_ENV="$${ONEMARKET_ENV-SIM}" python3 -B -m dashboard.api_kit

api-recovery: build
	@ONEMARKET_ENV="$${ONEMARKET_ENV-SIM}" python3 -B -m dashboard.api_recovery

api-watchlist: build
	@set -eu; export ONEMARKET_ENV="$${ONEMARKET_ENV-SIM}"; \
		run=$$(mktemp -d build/watchlist.XXXXXXXX); \
		echo "Watchlist trial in $$run"; \
		resume_watchlist() { python3 -B -m dashboard.watchlist --state "$$run/reader" --after "$$1" --until "$$2"; }; \
		resume_watchlist 0 255; \
		resume_watchlist 255 257; \
		cp "$$run/reader/watchlist.json" "$$run/confirmed-257.json"; \
		resume_watchlist 255 257; \
		cmp "$$run/confirmed-257.json" "$$run/reader/watchlist.json"; \
		resume_watchlist 257 720

bench-api: build
	@ONEMARKET_ENV="$${ONEMARKET_ENV-SIM}" PYTHONHASHSEED=0 python3 -B -m dashboard.bench_api

test-api: api-kit
	@ONEMARKET_ENV="$${ONEMARKET_ENV-SIM}" python3 -B -Werror::ResourceWarning -m unittest -v \
		dashboard.test_developer_api dashboard.test_api_recovery dashboard.test_sandbox_access \
		dashboard.test_sdk dashboard.test_sdk_http dashboard.test_sdk_integrity dashboard.test_api_kit \
		dashboard.test_read_server dashboard.test_replay_index dashboard.test_bench_api \
		dashboard.test_watchlist dashboard.test_watchlist_crash dashboard.test_watchlist_http \
		dashboard.test_watchlist_cli

test-api-loopback: build
	@ONEMARKET_ENV="$${ONEMARKET_ENV-SIM}" ONEMARKET_TEST_LOOPBACK=1 python3 -B -Werror::ResourceWarning -m unittest -v dashboard.api_listener_test

markets-local: build
	@ONEMARKET_ENV="$${ONEMARKET_ENV-SIM}" "$(MARKETS_PYTHON)" -B -m dashboard.markets_server

test-markets-transport: build
	@ONEMARKET_ENV="$${ONEMARKET_ENV-SIM}" ONEMARKET_TEST_LOOPBACK=0 "$(MARKETS_PYTHON)" -B -X dev -Werror::ResourceWarning -m unittest -v dashboard.markets_server_test

test-markets-loopback: build
	@ONEMARKET_ENV="$${ONEMARKET_ENV-SIM}" ONEMARKET_TEST_LOOPBACK=1 "$(MARKETS_PYTHON)" -B -Werror::ResourceWarning -m unittest -v dashboard.markets_server_test

bench-markets: build
	@ONEMARKET_ENV="$${ONEMARKET_ENV-SIM}" python3 -B -m dashboard.bench_market_stream

test-practice-loopback: dashboard
	@ONEMARKET_ENV="$${ONEMARKET_ENV-SIM}" ONEMARKET_TEST_LOOPBACK=1 node --test dashboard/test_app.js

test-loopback: test-api-loopback test-practice-loopback

test-markets-browser: build
	@ONEMARKET_ENV="$${ONEMARKET_ENV-SIM}" ONEMARKET_TEST_LOOPBACK=1 "$(MARKETS_PYTHON)" -B -m dashboard.markets_browser_reconnect

# With make -k each independent check can report its own failure.
test-pilot: test-browser test-markets-loopback test-markets-browser

pilot-kit:
	@ONEMARKET_ENV="$${ONEMARKET_ENV-SIM}" python3 -B $(S)/pilot_kit.py

pilot-preflight:
	@ONEMARKET_ENV="$${ONEMARKET_ENV-SIM}" ONEMARKET_TEST_LOOPBACK=1 MARKETS_PYTHON="$(MARKETS_PYTHON)" python3 -B $(S)/pilot_preflight.py

pilot-evidence: dashboard
	@ONEMARKET_ENV="$${ONEMARKET_ENV-SIM}" ONEMARKET_TEST_LOOPBACK=1 MARKETS_PYTHON="$(MARKETS_PYTHON)" python3 -B $(S)/pilot_evidence.py

pilot-checkpoint:
	@ONEMARKET_ENV="$${ONEMARKET_ENV-SIM}" MARKETS_PYTHON="$(MARKETS_PYTHON)" python3 -B $(S)/pilot_checkpoint.py

test-browser: test-loopback test-browser-offline

test-browser-offline: dashboard
	@ONEMARKET_ENV="$${ONEMARKET_ENV-SIM}" python3 -B dashboard/browser_check.py

browser-review: dashboard
	@ONEMARKET_ENV="$${ONEMARKET_ENV-SIM}" python3 -B -m dashboard.browser_review

bench-dashboard: build
	@ONEMARKET_ENV="$${ONEMARKET_ENV-SIM}" python3 -B -m dashboard.benchmark

test-crash: build
	@ONEMARKET_ENV="$${ONEMARKET_ENV-SIM}" python3 tools/cert-harness/campaign.py

test-cert: build
	@ONEMARKET_ENV="$${ONEMARKET_ENV-SIM}" python3 -m unittest discover -v -s tools/cert-harness

traceability:
	@ONEMARKET_ENV="$${ONEMARKET_ENV-SIM}" python3 tools/cert-harness/matrix.py

certify: build
	@bash $(S)/certify.sh

run-multi: build
	@ONEMARKET_ENV="$${ONEMARKET_ENV-SIM}" python3 tools/scripts/run_multi.py

run-continuous: build
	@ONEMARKET_ENV="$${ONEMARKET_ENV-SIM}" python3 tools/scripts/run_continuous.py

test-recovery: build
	@ONEMARKET_ENV="$${ONEMARKET_ENV-SIM}" python3 -m unittest discover -s tools/recovery

bench-local: build
	@ONEMARKET_ENV="$${ONEMARKET_ENV-SIM}" python3 tools/scripts/bench_local.py

bench-stream: build
	@ONEMARKET_ENV="$${ONEMARKET_ENV-SIM}" python3 tools/scripts/bench_stream.py
