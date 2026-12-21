# Run the private OneMarket pilot checks

SIM only · SYNTHETIC_REFERENCE · No release authorization

Use a disposable **Linux x86-64** workspace with local storage. Run as an
ordinary user. You need Bash, GNU Make and coreutils, Python 3.12 with
venv and pip, GCC and G++ 14, Go 1.25 or newer, Node with Fetch and TAP
reporting, and Chrome or Chromium with normal sandbox support. Local IPv4
listeners must be available. Use approved package access or caches for
the hash-pinned Python wheels and Go modules.

## Start one run

Compare the archive SHA-256 with the independent digest for this exact
handoff. Extract into an empty private directory and inspect the scripts.
From the extracted root run

~~~bash
ONEMARKET_ENV=SIM bash tools/scripts/pilot_linux.sh
~~~

The launcher checks the source files, creates a private virtual environment
under `build/`, installs the pinned packages including CMake and Ninja,
and verifies the Go modules.
It runs bootstrap, preflight, the bundled tests and the six checks. It
then rechecks the one new report and the source files. It never selects a
prior success. If a step fails, retain the directory and retry from
another fresh extraction once the issue is addressed.

## Review the result

Require exit zero, COMPLETE with 6/6 stages and the printed report digest.
Compare the digest with `build/pilot-summary.md`. Retain that summary,
`build/pilot/run.*/` with all logs, `build/dashboard/` and both reports in
`build/receipts/linux.*/` privately. Record the source archive digest separately.
A preflight or build failure may stop before any report exists.

To inspect the same result later, replace ID with the exact directory
suffix printed for this invocation. From the same directory in Bash run

~~~bash
. build/venv/bin/activate
ONEMARKET_ENV=SIM make pilot-checkpoint PILOT_RUN=build/pilot/run.ID MARKETS_PYTHON=python3
~~~

This source subset supports the pilot checks only. It excludes installed
packages, release tooling and deployment permissions. Keep all evidence
private. Both image review holds remain in force.
