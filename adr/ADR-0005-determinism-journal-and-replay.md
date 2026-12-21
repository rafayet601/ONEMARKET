# ADR-0005: Determinism, journal and replay contract

Status: Proposed
Approver: PENDING_HUMAN
Approved-on: PENDING_HUMAN
Date: 2026-12-13
Tasks: P00-E02-T01
Supersedes: none

## Context

The same seed and configuration must give byte-identical journals and state hashes, and a crash followed by replay must reach the same state (REQ-DET-001). The spec requires preallocated segments, a monotonic local sequence, per-record checksums, deterministic snapshots and a documented durability point. Kafka and PostgreSQL cannot be the order journal.

## Decision

This text is normative and the vectors are its executable form. If they disagree, or a vector decides a case the text leaves open, that is a defect: raise it and correct the one that is wrong. Neither silently overrides the other, and an implementer does not choose between them. The vector files are `prng.v1.json`, `journal.v1.json` and `durable-mark-negative.v1.json` under `contracts/events/test-vectors/`.

### 1. State machine rule

A stateful service is a pure function `(state, input) -> (state, events)`.

- It reads no clock, random source, environment variable, network or file while applying an input.
- It never iterates a container in unspecified order. Sort first, or use an ordered container. Go map iteration, pointer ordering and `std::unordered_map` iteration are prohibited on any path that affects output.
- One thread applies inputs. The journal defines the order.
- It never draws from the PRNG. Randomness belongs to generators of inputs, so neither replay nor snapshots carry PRNG state.

### 2. Time

Clocks are injected. The ingest stage asks the clock for a time, applies `logical_time_ns = max(previous, clock)`, and journals the result with the input. Every event that input produces has the same logical time, and that is its `occurred_at`.

- **ScriptedClock** takes times from the fixture. Golden runs must use it.
- **SystemClock** is allowed for interactive runs once a profile defines its step limit, as below. None exists today. Such a run still replays identically because its times are journaled, but two such runs are not expected to match each other.

`max(previous, clock)` stops time from going back but accepts any jump forward, and one false jump would carry every later time with it. Forward steps are therefore bounded:

- Every profile sets a largest step between consecutive logical times. The limit decides which inputs are accepted, so it belongs in the run configuration (section 4), not in operational configuration.
- A time beyond the limit is refused and the run stops. It is never reduced to fit, because the journal would then record a time that no clock gave.
- **Fixture profile.** The step is constant: `service.step_ns`, from 1 to 1,000,000,000 ns. Input `n`, counted from 1, has time `start_time_ns + n * step_ns`. The start and the last input must fit int64 and fall on `business_date` in UTC. A script that breaks any of this is refused before a journal file is created.
- **SystemClock profile.** It must state its limit and how it handles an idle period longer than that, in an ADR that defines the profile. Clock governance on real infrastructure is blocked on U-004.

Session opens, closes, expiries and timeouts arrive as journaled inputs. Nothing fires from a timer inside the state machine.

When a golden run merges several input streams into one service, the order is ascending `(logical_time_ns, source bytes, source_seq)`.

Not journaled and never hashed: `ts_recv_mono`, wall-clock readings, hostnames, process and thread IDs, paths, build IDs, batch sizes, sync timings and snapshot cadence.

### 3. PRNG

The algorithm is xoshiro256\*\* seeded through SHA-256. All arithmetic is modulo 2^64 on unsigned integers, and `rotl` is a 64-bit left rotation.

```text
digest = SHA-256("onemarket.prng.v1" || 0x00 || purpose || 0x00 || LE64(master_seed))
s[i]   = little-endian uint64 of digest[8*i .. 8*i+7],  i = 0..3

next():
  result = rotl(s[1] * 5, 7) * 9
  t      = s[1] << 17
  s[2] ^= s[0];  s[3] ^= s[1];  s[1] ^= s[2];  s[0] ^= s[3]
  s[2] ^= t
  s[3]  = rotl(s[3], 45)
  return result
```

`master_seed` is a uint64 from the run configuration. An all-zero state is an error. `purpose` matches `^[a-z0-9][a-z0-9._/=-]{0,127}$`. Each independent use takes its own purpose, such as `fixture.orders` or `workload.arrivals/instrument=123`, so adding a consumer never shifts another stream. Streams are not split by jumping or by drawing a child seed.

Unbiased bounded sampling, returning a value in `[0, n)`:

```text
bounded(n):                          n = 0 is an error
  threshold = (2^64 - n) mod n       in uint64 arithmetic: (0 - n) % n
  loop: x = next();  if x >= threshold: return x mod n
```

Each attempt consumes exactly one output, including when `n` is 1.

- Inclusive int64 range `[lo, hi]`: `span = (uint64)hi - (uint64)lo + 1`; if `span` is 0 the result is `next()` reinterpreted as int64, otherwise `lo + bounded(span)` modulo 2^64.
- Probability `num/den` requires `0 <= num <= den` and `den > 0`. The result is `bounded(den) < num`.
- Weighted choice: `r = bounded(sum of weights)`, then the first index whose cumulative weight exceeds `r`. A zero weight is never chosen.
- Shuffle: for `i` from `n-1` down to 1, swap `i` with `bounded(i+1)`. With 0 or 1 elements it does nothing and consumes nothing.
- Any other distribution uses a committed integer inverse-CDF table. `libm` functions are not used, because their results vary by platform.

`E_PRNG_ARGUMENT` is the only error here. It is returned before any output is consumed, so a refused call leaves the stream unchanged:

| Call | Refused when |
|---|---|
| create a stream | `purpose` does not match its pattern, or the state is all zero |
| `bounded(n)` | `n` is 0 |
| range `[lo, hi]` | `lo > hi` |
| probability `num/den` | `den` is 0, or `num > den` |
| weighted choice | there are no weights, they sum to 0, or their sum exceeds uint64 |

`std::*_distribution`, `std::shuffle`, `rand`, Go `math/rand` and Go `math/rand/v2` are prohibited in generators.

Vectors. With state {1, 2, 3, 4} the core generator gives:

```text
11520, 0, 1509978240, 1215971899390074240, 1216172134540287360, 607988272756665600
```

With `master_seed` = 20261212:

| Purpose | State words s[0]..s[3], hex | First five outputs |
|---|---|---|
| `fixture.orders` | `bc4be88810a4643e`<br>`a950594f47a71d51`<br>`ae8998cd99d82761`<br>`76f54e08cd12bb6c` | 10365447736233533407<br>6384823539337543156<br>15252758793270900364<br>15645206236511796021<br>1356246545437257363 |
| `workload.arrivals` | `7e260098c50b73da`<br>`665e59db953a2b17`<br>`7363b4a520ed131e`<br>`8b48aef031baa767` | 5396944705785793015<br>17611538459936820195<br>2169754578347793977<br>9657509897918258263<br>3891703869750415088 |
| `fault.injection` | `f822f6567bd2ead6`<br>`8a0abde6a6b34e1c`<br>`8ea45f9171233610`<br>`57ae583349a8dd3e` | 17415637079057856801<br>5747989108515941679<br>14588235412299965602<br>12103328367063599031<br>9175383365466617133 |

| Purpose | n | First eight values | Outputs consumed |
|---|---|---|---|
| `fixture.orders` | 1 | 0, 0, 0, 0, 0, 0, 0, 0 | 8 |
| `fixture.orders` | 6 | 1, 4, 4, 3, 3, 2, 1, 0 | 8 |
| `fixture.orders` | 1000 | 407, 156, 364, 21, 363, 520, 939, 120 | 8 |
| `fixture.orders` | 9223372036854775809 | 1142075699378757598, 6029386756416124555, 6421834199657020212, 8664121495966971130, 8018041855265791311, 8906509017514394910, 6216895869452615933, 4686386232852351445 | 13 |

Shuffling `[0..9]` with purpose `fixture.shuffle` gives `[1, 7, 0, 2, 8, 5, 9, 4, 3, 6]`.

### 4. Run configuration

`config_id = SHA-256(canonical bytes of the run configuration)`. The run configuration is the payload of the first journal record, with members `schema`, `label`, `source`, `master_seed`, `start_time_ns`, `business_date`, `rule_set_ids` (sorted), `inputs` (array of `{"name", "sha256"}` sorted by name) and `service` (object owned by the service).

Anything that can change an output belongs in it. Anything that cannot, such as segment capacity, directories, sync mode and snapshot cadence, is **operational** configuration and stays out.

### 5. Journal files

A journal is a directory of segment files for one `source`, named by segment index as 16 decimal digits, `0000000000000000.journal` first. One process holds an exclusive lock on the directory. All integers are little-endian.

**Segment header, 128 bytes**

| Offset | Size | Field | Value |
|---:|---:|---|---|
| 0 | 8 | magic | ASCII `OMJRNL01` |
| 8 | 2 | format_version | 1 |
| 10 | 2 | header_len | 128 |
| 12 | 4 | flags | 0 |
| 16 | 8 | segment_index | from 0 |
| 24 | 8 | first_local_seq | sequence of the first record here |
| 32 | 32 | prev_chain | chain value before that record |
| 64 | 32 | config_id | section 4 |
| 96 | 8 | segment_capacity | file size in bytes |
| 104 | 20 | reserved | zero |
| 124 | 4 | header_crc | CRC-32C of bytes 0..123 |

**Record, 32-byte header plus payload plus padding**

| Offset | Size | Field | Value |
|---:|---:|---|---|
| 0 | 4 | payload_len | 1 to 65536; excludes padding |
| 4 | 2 | record_type | 1 GENESIS, 2 INPUT, 3 EVENT |
| 6 | 2 | payload_codec | 1 = OM-CJSON/1 |
| 8 | 8 | local_seq | from 1, contiguous across segments |
| 16 | 8 | logical_time_ns | int64, non-decreasing |
| 24 | 4 | writer_epoch | uint32, 1 for the single-writer SIM run |
| 28 | 4 | record_crc | CRC-32C of bytes 0..27 followed by the payload |
| 32 | payload_len | payload | |
| | 0 to 7 | padding | zero, to a multiple of 8 |

The limit on `payload_len` applies to every record type. For INPUT and EVENT it equals the envelope limit of ADR-0002 section 1, so every valid envelope fits and nothing larger is ever valid. It also bounds GENESIS, whose payload is the run configuration and not an envelope. A writer refuses a larger payload before it writes. A reader checks the length before it allocates or computes a checksum, and treats a larger value as a malformed record.

Padding is outside the checksum and must be checked to be zero. Unknown versions, types, codecs or non-zero reserved bytes are errors.

**CRC-32C**: Castagnoli polynomial 0x1EDC6F41, reflected form 0x82F63B78, initial value 0xFFFFFFFF, reflected input and output, final XOR 0xFFFFFFFF. The CRC of ASCII `123456789` is `0xE3069283`. This is Go's `crc32.Castagnoli` table. It is not the zlib CRC-32.

**Contents**

- Record 1 is GENESIS and occurs once. Its time is `start_time_ns`.
- INPUT holds the canonical envelope of one input that passed the lexical, schema and semantic checks of ADR-0002, including duplicates and inputs that business rules will reject.
- Bytes that fail those checks have no canonical form. They are refused at the ingest edge, recorded in telemetry only, never journaled, and consume no `local_seq` or `source_seq`.
- EVENT holds the canonical envelope of one output. All events of an input follow it directly, before the next INPUT. The input and its events form a **group**.
- `local_seq` counts records. `source_seq` counts this service's events. They are different numbers.

The SIM writer holds the exclusive lock across recovery and append. A restart of the same run preserves epoch 1 so replay can reproduce the bytes. Reject any other epoch in this profile. There is no automatic writer takeover or distributed fencing. These require a separate design and review.

**Segments**

- A segment is created at full capacity by writing zeros, not by `ftruncate` alone. Running out of space then surfaces at creation rather than on an append.
- Capacity is operational configuration (section 4). It changes the files but not `journal_hash`. Each profile sets it. It is a multiple of 8, at most 2^31, and must hold the 128-byte segment header and the largest padded record that the service can write.
- A writer refuses a record that does not fit in an empty segment, before any of its bytes are written, and stops. It never splits or shortens the record.
- The offline SIM profile uses 65,536 bytes unless the caller passes another value. That holds a payload of up to 65,376 bytes, less than the `payload_len` limit, and is enough because the records of that profile are small. A service that can write a payload at the limit needs at least 65,696 bytes. 64 MiB is only the suggested default for a service profile.
- A record never spans segments. If the padded record does not fit in the remaining bytes, the writer rolls.
- Rolling: sync the old segment, create and zero the new one, write its header, sync the file, sync the directory, then append.
- Segment files are never recycled. Stale records cannot reappear.

### 6. Hashes

```text
C(0)  = SHA-256("onemarket.journal.v1" || 0x00 || config_id)
C(i)  = SHA-256(C(i-1) || record_header(i) || payload(i))       padding excluded
journal_hash = C(last)
```

`journal_hash` depends only on the records. Changing segment capacity changes the files but not this hash. With equal operational configuration the files are byte-identical too, so golden tests compare both.

This is the "journal SHA-256" of the spec. The chain shows tampering only to someone who holds a trusted copy of the hash. The CRC detects accidents, not attackers. In C(i), `record_header(i)` is all 32 bytes, including `record_crc`.

**Where a trusted copy exists.** The writer prints `journal_hash` in its report after the last sync. A copy kept beside the journal, or in any file the same process can write, proves nothing.

- For the committed fixtures, the expected hash is a golden value in the repository, `tests/fixtures/sim/expected.json` for the simulator. The writer never reads or writes it, and a separate program compares it. This catches a changed input and journal, but only within the trust boundary of the checkout: someone who can change the golden value as well is not detected here.
- For every other run there is no copy outside the writer's control. An external anchor, such as a signature by a separate identity or a write-once store, is **deferred** to its own ADR (threat model, F-07). That ADR must be Accepted before any journal serves as evidence to another party and before any environment above `SIM`. Until then no document may call the journal tamper-proof.

`state_hash = SHA-256(canonical bytes of the state document)`. Each service defines its state document as OM-CJSON/1 with a `schema` member, `last_local_seq`, `last_logical_time_ns`, `next_source_seq`, and every piece of state that can affect future output. Arrays derived from unordered containers are sorted by a key the service documents. Caches, capacities and metrics are excluded. State is hashed only at a group boundary.

### 7. Durability point

> An input is durably accepted when a sync covering its whole group has returned success.

Before that point nothing about the input may leave the process: no acknowledgement, no published event, no market data. Several groups may share one sync. Publication to Kafka reads from the journal after the sync, and a Kafka or PostgreSQL outage does not block acceptance.

| Platform | Sync call |
|---|---|
| Linux | `fdatasync`; the file is preallocated, so its size does not change on append |
| macOS | `fcntl(fd, F_FULLFSYNC)`. `fsync` returns before the drive flushes its cache and does not satisfy this contract |
| Go | `(*os.File).Sync`, which issues `F_FULLFSYNC` on macOS; on file systems that do not support it, Go falls back to `fsync` |

If a sync fails, the process stops. It does not retry, because the kernel may already have dropped the dirty pages. Recovery decides what survived.

A `nosync` mode may exist for tests. It survives a killed process but not a power loss, every report produced with it says so, and the durable mark then follows the append instead of a sync.

Replication before acknowledgement is **undecided**. The spec defers it until the actual DSE/vendor RPO and SLA are known (U-002, U-004). This ADR covers one host in `SIM`.

**Durable mark.** After syncing a complete group or batch, publish `durable.mark` before acknowledging or releasing outputs. Write a temporary file in the same directory, sync the file, rename it over the old mark, and sync the directory. Stop on any failure. The journal hash excludes the mark. All integers below are little-endian.

| Offset | Size | Field |
|---|---|---|
| 0 | 8 | ASCII `OMDMRK01` |
| 8 | 2 | version 1 |
| 10 | 2 | length 64 |
| 12 | 4 | zero |
| 16 | 8 | last complete durable local sequence m |
| 24 | 32 | C(m) |
| 56 | 4 | zero |
| 60 | 4 | CRC-32C over bytes 0 through 59 |

### 8. End of data and recovery

Only an explicitly new, empty run may initialize without a mark. Sync GENESIS and publish its mark before accepting input. On reopen, hold the exclusive lock and preserve the original files until validation succeeds.

1. Require an exact 64-byte mark with the listed constants, zero fields, checksum and positive sequence. A missing or invalid mark on an existing run is a STOP-LINE. Never substitute sequence zero.
2. Scan contiguous segments from GENESIS. Verify headers, configuration, previous chain, sequence, epoch, codec, timestamps, canonical payloads, padding and checksums. An all-zero remainder is unused capacity. Verify every later segment and reject holes, malformed records or partial nonzero tails. Preserve ambiguous bytes for review.
3. Require a complete group boundary at m and an exact match of the recomputed C(m). A short journal, hash mismatch or snapshot ahead of the valid journal is a STOP-LINE. Never truncate to a stale mark.
4. A valid suffix beyond m may reflect a crash before publication. Replay the full valid suffix under section 9, sync and publish the recovered mark before serving. On any ambiguity stop for review. A coordinated rollback of both files requires independent evidence to detect. This local design makes no such guarantee.

Review record: on 2026-12-14 `security` re-reviewed these rules at commit 3065380. It found F-01 closed. It found F-12 closed for one host, with fencing across hosts deferred on U-002 and U-004. That is an engineering review. Human acceptance is still pending.

### 9. Replay

1. Start from GENESIS, or from the newest snapshot that section 10 allows to be loaded.
2. Apply each INPUT. Compare every produced event with the journaled EVENT, byte for byte. A difference is `E_REPLAY_DIVERGENCE` and a STOP-LINE.
3. If the journal ends inside a group, the remaining events are regenerated, appended and synced. The input becomes accepted at that point.
4. The recovered journal equals that of an uninterrupted run up to the same input.

A client that never received an acknowledgement may still find its command applied. Idempotent retry returns the original outcome.

### 10. Snapshots

A snapshot is `snap-<local_seq as 20 digits>.omsnap`, taken at a group boundary whose sequence is already durable.

| Offset | Size | Field | Value |
|---:|---:|---|---|
| 0 | 8 | magic | ASCII `OMSNAP01` |
| 8 | 2 | format_version | 1 |
| 10 | 2 | header_len | 136 |
| 12 | 4 | flags | 0 |
| 16 | 8 | local_seq | last record applied |
| 24 | 32 | chain | C(local_seq) |
| 56 | 32 | config_id | section 4 |
| 88 | 32 | state_hash | SHA-256 of the body |
| 120 | 8 | body_len | bytes |
| 128 | 4 | reserved | zero |
| 132 | 4 | header_crc | CRC-32C of bytes 0..131 |
| 136 | body_len | body | canonical state document |

Write to a temporary name, sync, rename, sync the directory.

On load, check the CRC, `config_id`, `state_hash` and length, and check `chain` against the verified journal at `local_seq`. These checks are necessary but not sufficient. Whoever writes a snapshot can recompute its CRC and `state_hash`, and the chain covers the records, not the body. So the body may be loaded only if one of these also holds:

1. It equals, byte for byte, the state document rebuilt by replaying the verified journal from GENESIS through `local_seq`.
2. Its SHA-256 equals a trusted hash for the same `config_id`, `local_seq` and C(`local_seq`). A hash is trusted only if the process that writes snapshots cannot change it. The snapshot's own `state_hash` and any file beside the journal are never trusted hashes.

No service reads a trusted hash in `SIM`, so rule 1 applies there. The golden values committed for fixtures serve tests only and do not satisfy rule 2. Rule 2 needs the external anchor that section 6 defers.

A snapshot that fails a check is skipped with an alert, in favor of an older one or of replay from GENESIS. A snapshot beyond the end of the journal means accepted data was lost: STOP-LINE.

Deleting every snapshot changes no recovered state and no hash. Under rule 1 a snapshot does not shorten recovery either. It tests that the state document is complete: snapshot plus suffix must give the same `state_hash` as full replay. Only rule 2 would make recovery faster.

### 11. Journal vector

The [machine-readable journal vector](../contracts/events/test-vectors/journal.v1.json) holds the exact payloads, segment prefixes, hashes, snapshot and both durable marks. The `onemarket.testvector.*` schemas apply only here. Each `record_sha256` covers the full header including CRC followed by the payload, excluding padding.

`used_bytes_in_last_segment` is the offset of the first unused byte in the last segment: the 128-byte segment header plus every record in that segment at its padded size. Padding after the last record counts; unused capacity does not. It can exceed the length of `nonzero_prefix_hex`, which drops all trailing zeros.

The [negative mark vector](../contracts/events/test-vectors/durable-mark-negative.v1.json) holds marks for the same journal that section 8 must refuse. Each names its defect. All but the size and CRC cases carry a correct checksum, so a reader that checks only the CRC accepts them. The names describe the vector and are not error codes.

| Type | local_seq | writer_epoch | payload_len | record_crc |
|---|---|---|---|---|
| 1 | 1 | 1 | 294 | `0x2542d3d2` |
| 2 | 2 | 1 | 383 | `0x4305d7f3` |
| 3 | 3 | 1 | 486 | `0x37b92a38` |

Both layouts finish at `49ac2583c05fb7b385c43d8a78da07ab816fdd31e191761b42adbec1fa2112d0`. Marks cover GENESIS and the complete INPUT/EVENT group. A conforming test rebuilds every header field from the tables above. Checking only the checksums of the stored bytes does not show agreement with the layout.

## Consequences

- Recovery detects an implementation change that alters output, because events are compared on replay. A deliberate behavior change needs a new run, or a replay by the old binary.
- Writing events as well as inputs costs space. It buys divergence detection and a direct source for publication.
- Full-flush sync on a laptop can take milliseconds. Latency reports state sync mode and batch size. A latency target never weakens the durability point.
- Golden journals must be committed as hex or under another extension, because `.gitignore` excludes `*.journal`.
- Required tests: kill at every byte offset of the last group, bit flips at every offset of a closed segment, replay at several segment capacities, snapshot at every group boundary.

## Alternatives

- **Journal inputs only.** Smaller, but replay divergence would pass unnoticed. Rejected.
- **End-of-segment or commit records.** They would put batching or capacity into the hashed stream. Rejected.
- **Hash of the files.** Changes with segment capacity. Kept only as a secondary check.
- **SHA-256 stored in every record.** 32 more bytes each, with no gain over a computed chain. Rejected.
- **PCG or ChaCha.** Sound choices. xoshiro256\*\* is shorter to write identically in two languages. No security property is claimed for it.
- **Truncate at the first bad record.** Can silently drop accepted orders. Rejected.

## Evidence status

| Fact | Source | Status |
|---|---|---|
| CRC-32C parameters | recalled from the standard; check value confirmed by computation in three languages | PROGRAM_ASSUMPTION |
| xoshiro256\*\* update and the {1,2,3,4} outputs | recalled from public reference material; recomputed in three languages | PROGRAM_ASSUMPTION |
| macOS `fsync` does not flush the drive cache; `F_FULLFSYNC` does | recalled from platform documentation | PROGRAM_ASSUMPTION |
| Go `Sync` uses `F_FULLFSYNC` on macOS | read in the local Go 1.27.5 source, `internal/poll/fd_fsync_darwin.go` | PROGRAM_ASSUMPTION; recheck on Go upgrade |
| Retrying a failed `fsync` is unsafe | recalled | PROGRAM_ASSUMPTION; the rule is safe either way |
| Required RPO and replication model | unknown | blocked: U-002, U-004 |
