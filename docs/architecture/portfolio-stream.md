# Scheduled continuous portfolio orders

P02-E03 and P07, draft local SIM design · SYNTHETIC_REFERENCE

The current session command reads all input files before it starts work. Add a private pipe for a bounded sequence of incoming waves. Keep the existing single archive writer and replay every record before declaring readiness. Hold one C++ book process open for the session. Retain the independent risk worker exit check for every eligible wave, the existing account limits, cross-instrument funds, reconciliation, canonical records and file and directory syncs. No network listener, real orders or new rule source.

Each frame supplies the exact expected previous digest and a wave. Reject a stale head, incomplete final frame, noncanonical input, excess fields or excessive size. Stop on the first failure. Return one receipt only after both storage barriers. No timing information enters authoritative bytes. A failed reply can mean a committed wave. Retain the last good receipt and original input independently. Use the existing file retry interface to recover an ambiguous suffix before reconnecting. A closed portfolio cannot be reopened.

Measure bursts against a fixed monotonic schedule. Bound the number of outstanding waves including the one in service. An admission refusal happens before any risk or booking decision. A separate sender consumes admitted work in order. Record each deadline, admission time, dispatch time, complete response and the measured components inside the controller. Include lag, refusals, post-window drain and queue delay. Verify every decision, order identity, execution, ledger and replay after measurement. Separate startup, final closure and recovery from scheduled work.

## Overlap worker startup with publication

A local 32-instruction profile showed that starting and using the private risk process and syncing records dominated matching. After a successful projection, start at most one unused process for a possible next wave before writing the current record. Send no speculative command or account data. The next wave consumes it only after a successful commit, delivery of the receipt and validation of the next input. Discard an aged or unused child. Every submitted decision must still bind to its exact frame, and the child must exit successfully before a wave is eligible for publication. Any error aborts the session and reaps outstanding children. Keep file submissions and replay on the existing lazy launch path for comparison.

## Protocol and recovery

Run from the repository root on a trusted SIM host. For the complete client see [bench_stream.py](../../tools/scripts/bench_stream.py).

```bash
export ONEMARKET_ENV=SIM
build/tools/sessionctl "$opening" "$archive" "$head" --stream
```

1. Pass `GENESIS` for a new private archive or the last trusted head for an open archive. A closed archive, missing record or stale head stops startup. Wait for the JSON object with `ready` equal to the requested head after verified replay.
2. Send one canonical OM-CJSON/1 object per line with exactly `previous` and `wave`. The first value is the current head. The second has the same fields as a [file submission](continuous-risk.md). The maximum is 1 MiB plus one LF. Wait for a response before advancing the head.
3. Check `ack.head` against the hash of the canonical `ack.record`, including its prior head, sequence, opening digest and submitted wave. Retain the verified head and original inputs apart from the archive. The sibling `timing_ns` object is diagnostic and excluded from the hash.
4. A closing wave requires zero live orders. The process exits after the final response. EOF at a frame boundary ends the connection and leaves an unclosed portfolio available for resumption. Each frame read and each reply write has a 30-second client I/O limit. A spare older than 15 seconds is discarded before use. No timeout grants a risk decision.
5. If the connection fails, stop sending. Use the existing [exact file retry](continuous-risk.md#run-and-recover) with the retained previous head and original wave. Compare the returned record and store the new head before resuming. If the branch differs, preserve the evidence and investigate. [Archive recovery](archive-recovery.md) covers interruption before the directory sync. The client is trusted local test code. A shared account or a single disk does not provide independent fencing.

## Reading the report

`make bench-stream` writes a private run under `build/bench/stream.*/`. Keep the opening, individual inputs, numbered records, `samples.json` and `report.json` together. The report pins samples and executable hashes. The client schedules fixed groups of waves. All requests in a wave share a deadline and a durable response. Each synthetic eight-request cycle trades both ways on two instruments and restores the opening balances. Risk logical time advances independently of arrival times.

| Field | Measurement |
| --- | --- |
| `admission_lag_ns` | Scheduled arrival to the client's capacity decision, including scheduler jitter |
| `refusal_ns` | Same interval for full-queue refusals only. Refused inputs never enter the OMS. |
| `queue_ns` | Admission through dispatch to the private pipe |
| `service_ns` | Dispatch through receipt of the complete reply, including transport and serialization |
| `response_ns` | Scheduled arrival through receipt for admitted work |
| `client_decode_ns` | Reading the head, retaining the response and releasing the queue slot after receipt |
| `wave_phase_ns` | Cumulative Submit calls including risk IPC, book commands, risk worker exit, reconciliation, spare launch and durable publication, each reported separately |
| `achieved_per_s` | Verified requests divided by the larger of the offer window and elapsed time through final admission or slot release |
| `recovery_ns` | New process replay through verified final receipt |

The sender measures elapsed times with a monotonic clock. The producer observes remaining capacity once per burst. A slow sender never delays the next scheduled deadline. One active wave consumes one slot until the client finishes decoding its response. The verifier checks occupancy against each release time. Time spent on other OMS bookkeeping, input validation and reply encoding remains in service time. Never sum percentiles. Startup, empty closing wave and fresh replay are separate. This setup measures batched durable acknowledgement on a shared machine. The standalone internal OMS objective covers a different boundary.
