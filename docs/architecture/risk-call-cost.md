# Private OMS risk worker framing

P02 and P07 · `SYNTHETIC_REFERENCE` · local SIM

The [OMS gateway](../../go/oms/gateway.go) sends each eligible order to a
private risk worker under the same lock as reservation. The original version
used Go's generic formatter twice, once for the request and once to verify
the response. This addresses the Go framing portion of the [risk round
trip](prototype-scale.md#priorities-identified-in-the-initial-assessment).

## Decision

Use one reusable 512-byte array per private batch gate. Append the decimal
ordinal and a space, remember the start of the request, then append the
same request fields in their existing order and a newline. Write only the
request suffix. Once the synchronous write returns, replace the newline
with a space, append the rule identifier and the exact allow suffix, and
compare the complete reply byte for byte. No shared buffers across gates.
A single owner serializes all lanes of a portfolio. The array is large
enough for two 71-byte identifiers, ten signed 64-bit decimal values, a
side, three flags, an ordinal and delimiters. The worker still enforces
its existing frame and count limits.

Keep the admission logic, timeout, per-batch process lifetime, final EOF and
exit checks, journal and dispatch boundaries unchanged. Reject write errors,
short writes, denials, partial reads and any difference in the echoed
request, ordinal or rule.

## Verification and local cost

The [framing tests](../../go/oms/gateway_cost_test.go) use the original
formatter as a reference for 2,048 successive requests covering both sides,
all six controls, automation, instrument and account eligibility, and signed
integer limits. A second test simulates a short write and flips one bit in
each reply byte in separate trials. The race-enabled OMS suite passed with
the local SIM workers, including protocol, recovery and failed-dispatch tests.

The benchmark sends the same synthetic buy at ordinal 1,234 through an
in-memory writer that checks the request and a reader holding the reply.
Both writer paths compare bytes without allocating on success. Each sample
is a mean over one serial benchmark run. Results below summarize five 250 ms
runs per version on an unpinned Apple M2, Darwin 27.0.0 arm64, Go 1.27.5,
GOMAXPROCS 8, with default compiler flags.

| Gateway | Median ns/check | Range ns/check | Bytes/check | Allocations/check |
| --- | ---: | ---: | ---: | ---: |
| `cf19863` | 491.0 | 483.1–603.7 | 456 | 11 |
| Reusable frame | 148.3 | 146.8–184.0 | 0 | 0 |

Run from the repository root. The overlay applies the prior gateway to the
same benchmark without changing the working tree.

```sh
export ONEMARKET_ENV=SIM GOCACHE="$PWD/build/gocache"
go test -count=1 -race ./go/oms
tmp=$(mktemp -d)
git show cf19863:go/oms/gateway.go > "$tmp/gateway.go"
printf '{"Replace":{"%s/go/oms/gateway.go":"%s/gateway.go"}}\n' "$PWD" "$tmp" > "$tmp/overlay.json"
go test -overlay="$tmp/overlay.json" -run '^$' -bench '^BenchmarkRiskFraming$' -benchmem -benchtime=250ms -count=5 ./go/oms
go test -run '^$' -bench '^BenchmarkRiskFraming$' -benchmem -benchtime=250ms -count=5 ./go/oms
rm "$tmp/gateway.go" "$tmp/overlay.json"
rmdir "$tmp"
```

The fixed array costs 512 bytes per gate. The benchmark excludes gate
creation, lock wait, process startup, pipe scheduling, the C++ decision and
reservation. It cannot establish throughput or end-to-end tail latency.
