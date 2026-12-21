# Bounded journal group commit

Proposed · P01 simulator · SYNTHETIC_REFERENCE

## Contract

The complete script is available before the offline writer begins. Grouping combines adjacent complete commands already on hand. There is no timer or extra wait for new arrivals. Use `--commit-groups=N` on `exchange-sim run` or `resume`, with an integer from 1 through 64. The default is 1. The setting is operational, excluded from the script, journal, snapshots and replay hashes. A resumed script may use a different bound.

Follow [ADR-0005](../../adr/ADR-0005-determinism-journal-and-replay.md). Sync GENESIS alone and publish its durable mark. Sync a batch when it reaches its bound, a snapshot boundary or the final complete group in a segment. A command can span segments. Sync any incomplete trailing group prefix before rolling. No durable mark or snapshot may end inside a group. Sync the temporary mark file, rename it and sync the directory before publishing a snapshot. Fail on any write or sync error. Publish the CLI result only after the entire script has completed. On reopen, replay and resume verify the journal and sync its directory before relying on a visible mark. This covers a crash between the final rename and its directory sync. Replay never changes journal bytes.

Resume verifies the on-disk bytes and mark under the single writer lock. Re-sync verified unmarked groups before advancing the mark. Complete any unambiguous partial group from the pinned script. Refuse malformed nonzero tails without modifying them. Restore an absent scheduled snapshot from the verified plan when a crash occurred after publishing its mark. Keep any existing snapshot for inspection.

## Segment rollover

Under the writer lock, preallocate a new segment as the exact next numbered
filename followed by `.tmp` in the same directory. Write its 128-byte header,
sync the file and check close. Install it atomically with no replacement on
macOS and Linux. Sync the directory before appending any records. A failure
at any step leaves the previous mark authoritative. A numbered file must
always have a complete header and full capacity.

On resume, inspect the entire numbered prefix, mark and snapshots first.
Only an unpublished candidate for the very next segment is eligible for
cleanup. Require a regular, single-link file at most one segment long, after
the prior segment's final planned record. Its contents must be a zero
allocation or a prefix of the planned header followed by zeros at full
capacity. Reject wrong names, links, ahead data and damaged numbered files.
Discard the candidate only when resuming, with the lock still held. Replay
never changes files. A missing GENESIS mark still requires a fresh run.

Anchor inspection and publication to the locked directory descriptor.
Opening a journal entry by concatenating the original pathname can switch
the writer to another run if the directory moves. The parent directory
must be synced when creating a run, including paths with a trailing slash.
Keep snapshots found in the inspected prefix even when their record is
newer than the durable mark. Invalid snapshot contents are diagnostic
evidence. Rebuild from verified records and never overwrite that evidence.
Reject a checkpoint for a sequence beyond the verified records.

The fault binary can stop just after staging starts, after preallocation,
after sync and checked close, and after installation before directory sync.
Use the incoming segment's first sequence number for each hook. For every
interruption require an unchanged mark, no successful output, refusal to
replay the incomplete run, and identical final bytes after resume.

Check close on each writable numbered segment after its final sync, before
starting the next segment or returning success. A delayed error at close
stops the writer without a report or success statistics. Retain the last
published mark, even when it covers the full run. The fault binary injects
failure at `after-segment-close-N`, where N is the segment's last sequence.
Exercise both a roll inside a command and a resumed writer at its final
close. A retry must verify existing bytes and avoid repeating durable work.

## Instrumentation

Append `--journal-stats` to a successful run or resume to emit one JSON object on standard error after the normal output. On resume an existing invalid snapshot can also emit a diagnostic. Durations are local monotonic nanoseconds, excluded from deterministic evidence.

| Field | Meaning |
|---|---|
| `commit_groups` | Requested command group bound |
| `groups` | Commands newly covered by a published mark, excluding GENESIS |
| `commits` | Durable mark publications, including GENESIS on a new run |
| `segments` | Total segments in the completed journal |
| `write_ns` | New record writes |
| `sync_ns` | Segment data flushes for records and incomplete prefixes before rollover |
| `mark_ns` | Mark publication including its file and directory sync |
| `persist_ns` | Full persistence call, including validation, creation, snapshot publication and other overhead |

Stats do not measure per-command service latency. The local contract covers one writer. Cross-host promotion and synchronous replication remain outside this mode.

## Reproduction

Run `ctest --preset release -R '^exchange_recovery$' --output-on-failure` after building the exchange and its test binary. The [campaign](../../tests/chaos/simulator.py) uses 27 process kills, including 14 with grouped commits. For the 16-command fixture in a single 65,536-byte segment the default makes 17 mark publications. A bound of 64 makes three, covering GENESIS, the midpoint and the final snapshot. At 4,096 bytes the same grouping requires seven publications. Counts include duplicate and rejected commands since those outcomes are journaled too. The final files at like capacity must be byte-identical across group sizes.

The fault binary alone can pause at a boundary while the test checks for premature output, snapshots, advancement of the mark and a second writer. An explicit failure or release then tests recovery or successful publication. These are process-level fault simulations. They do not emulate physical power loss. A separate 512-command script exercises `--events --commit-groups=16` across multiple segments, checks every one of 256 fills and requires exact journal-only replay.
