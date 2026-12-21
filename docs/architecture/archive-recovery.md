# Archive recovery at the publication boundary

P02, P06 and P07 draft design, SYNTHETIC_REFERENCE, local SIM only.

The [continuous controller](continuous-risk.md) and the [settlement controller](posttrade-recovery.md) use separate private directories. The caller retains each head outside the archives. The archive checks numbering and canonical bytes. The controller checks the chain, reconstructs the state and rejects a missing or divergent head.

## Ownership

All participants must cooperate with the advisory lock on the same directory. [`WithArchive`](../../go/internal/reference/archive.go) takes an exclusive lock for a writer or a shared lock for a reader. A writer syncs and closes the parent before entering the callback. Calls on one handle run serially. Finish all work before the callback returns. Subsequent reads and writes on that handle fail.

Keep the parent trusted and the path stable. The archive compares the private directory at that path with the locked inode on entry, before reading or publishing, and after directory sync. It skips temporary file cleanup if it detects a replacement directory. These checks cannot prevent a concurrent rename between filesystem calls.

## Publication

1. Write the canonical bytes to a private temporary file. Reject incomplete writes. Sync and close the file before creating the numbered hard link.
2. Publish using a non-overwriting link. The numbered record is now visible on this host. If the link reports an error, count the new record only when both names identify the same inode. Even identical bytes in another file cannot establish that this writer synced it.
3. Sync the directory before returning the digest. An ambiguous link or failed directory sync returns an error without a digest. Once a visible revision is unconfirmed, that handle refuses further appends until a read or exact retry successfully syncs the directory. An exact retry compares the complete bytes and repeats the sync without replacing the file. A conflicting retry fails.
4. On reopening a nonempty archive, confirm the directory sync under the lock before returning the first digest from `Get`. A failed sync leaves this check pending. Counting visible names alone cannot establish durability. An interior gap fails the numbering check. A deleted final record leaves a valid shorter prefix, so the caller must present its retained head.

`WithArchive` propagates close errors even if the callback also failed. The OMS emits each synced wave under the lock, so a later directory close failure can follow a valid receipt. `RunReceipts` waits for successful archive close before returning its single reply. A missing reply may leave any prefix of the batch on disk, including the whole batch.

On an I/O failure, stop the session and preserve the archive and caller receipts. After resolving the storage fault, replay from the trusted head with the exact original suffix. Investigate any gap or disagreement before resuming. See the [settlement recovery procedure](../runbooks/posttrade.md#recover-a-missing-acknowledgement).

## Recovery checks

The test writer pauses inside the file operations of `PutDigest` or just after receiving its digest. The parent waits for an explicit pipe message, checks lock exclusion, kills the writer, verifies the signal and reopens the directory. The two preceding acknowledged records must always match their retained digests.

| Writer stopped | Expected third record after process death |
| --- | --- |
| Partial temporary write or synced temporary file before link | Absent. Retry publishes the record. |
| Numbered link before directory sync | Visible on this running host. Confirm the directory before trusting a digest. |
| Successful directory sync before return | Present. Exact retry recovers the same digest. |
| Successful directory sync during retry after a link error, before return | Present. Repeating the retry recovers the same digest. |
| Digest received by the parent | Present. Its bytes must match that receipt. |

Only the Go test binary can pause inside publication. The separate [receipt restart drill](../../tools/scripts/check_receipt_restart.py) observes a numbered file from outside the controller and kills its own child process. More records can appear before the signal arrives. The drill checks the actual prefix against independent expectations, resubmits the original group and verifies both the final and historical replies.

Tests use fresh private directories. The archive ignores pending names left by a kill. They can consume space and may be hard links to published bytes. Never edit their contents.

Run from the repository root on a host that supports directory sync, hard links and advisory file locks.

```bash
ONEMARKET_ENV=SIM GOCACHE="$PWD/build/gocache" go test -race -count=3 -v ./go/internal/reference
```

[Process tests](../../go/internal/reference/archive_recovery_test.go) verify both lock modes are excluded until the writer dies. [I/O tests](../../go/internal/reference/archive_io_test.go) inject disk-full, incomplete writes and sync errors without filling the disk. They stall each sync with a channel and require the receipt to wait until the actual sync completes. [Publication tests](../../go/internal/reference/archive_publication_test.go) cover errors after successful links and syncs, unrelated files, close failures, expired handles, directory replacement and concurrent retries. The [OMS tests](../../go/oms/continuous_test.go) exercise the separate lost-reply and retained-head checks with the local workers.

These checks cover process death on a running host and errors delivered at the file API. They cannot establish power-loss behavior, media integrity, remote replication, distributed fencing or a production recovery objective.
