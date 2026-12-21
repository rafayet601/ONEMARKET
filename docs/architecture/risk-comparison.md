# Compare OMS decisions on the same arrival schedule

P02 and P07 · SIM · `SYNTHETIC_REFERENCE` · informational

The [framing benchmark](risk-call-cost.md) isolates request encoding and
reply verification. For the order path, compare two trusted builds of
[TestOpenLoopRisk](../../go/oms/load_probe_test.go) using one local C++
worker binary and the same synthetic batch. The probe checks each decision,
rule identifier and order number, then verifies worker exit, routing counts
and reconciliation. These timings end at the decision. They exclude the
exchange simulator, durable dispatch and settlement.

## Method

Use six pairs by default. Reverse execution order on alternate pairs to
balance first position. Each process starts a fresh session per scenario,
with 2,000 arrivals per session. Cold and prewarmed orders arrive at 20,000
per second. Opening groups of 50 have the same average rate. Insufficient
cash, duplicate retries and risk outages each run at 100,000 per second.
The warm session pays for a separate routed request before the timed
window. Only one retry routes. All other repeated requests reuse its result.

Check all six schedules, counts, timestamps and Go success markers.
Recheck input digests around each trial. Preserve each raw log with its
digest and record the host, build settings, offered and achieved rates,
late completions, service time and scheduled response time in the report.
Scheduled response includes queueing from the fixed due time. Medians are
rounded down to whole nanoseconds. The paired delta uses the median of
candidate minus baseline within each pair. Consult the individual p99.9,
maximum and drain values for stalls. Local scheduling and first-launch
costs can dominate these short trials.

For cold and warm orders, `responses_over_objective` counts individual
scheduled responses slower than 250 µs. A few such observations can occur
even when p99 passes. For retries, compare `first_route_service_ns` with
`duplicate_service_ns` for the subsequent 1,999 calls. All 2,000 calls
remain in the scheduled distribution, including time spent waiting for
the first response.

## Run locally

Use a fresh output directory and the same toolchain, flags, risk worker and
test source for both builds. Run from the repository root. Only supply
trusted local executables. A digest detects a change during collection and
cannot establish provenance.

```sh
export ONEMARKET_ENV=SIM
make build
dir=$(mktemp -d build/oms-probes.XXXXXXXX)
go test -c -o "$dir/before.test" ./go/oms
# Apply the Go change under test.
go test -c -o "$dir/after.test" ./go/oms
python3 -B tools/scripts/compare_risk.py "$dir/before.test" "$dir/after.test"
```

Choose an even `--pairs` count from 6 through 100. Keep the whole
`build/bench/risk-pairs.*` directory with the report. Run without other
builds or benchmarks. This exercise grants no release or pilot approval.
