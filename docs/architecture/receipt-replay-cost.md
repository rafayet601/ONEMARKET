# Reducing repeat work in settlement recovery

2026-12-15 · P06-E01, P06-E05 · Design for review · SYNTHETIC_REFERENCE

Each changed receipt recomputes a complete settlement projection. Two costs repeat inside the writer lock. One is reconstructing the same verified order histories and trade balances. The other is marshaling, reparsing and sorting the full typed report to compute its canonical digest.

* Prepare the schedule, validated fills, projected balances and gross obligations once per invocation, from the pinned portfolio and pack, before opening the receipt archive. Keep execution order for projected balances and the existing stable due-date order for settlement. No cache survives the invocation.
* For every changed prefix, start with private copies of obligations and fresh settled balances. Recheck the date, receipt matches, paired dispositions, exceptions and conservation against the verified close. An earlier acknowledgement must remain immutable, including after a conflicting retry. Check every archived revision through the end even on historical reads.
* For internal receipt projections only, precompute lexicographically ordered field names from closed Go types. Use the existing OM-CJSON/1 key and string rules, signed decimal integers, booleans and non-null slices. Refuse optional, embedded, untagged, custom-marshaled and unsupported fields. Reuse one scratch byte slice per replay for hash input, never for persisted data. Keep all external decoding, archive checks and writes, and the original one-shot canonical path intact.
* Compare each prefix and prior snapshot with the original canonical path. Check adversarial schemas, control characters, UTF-8 and integer limits. Compare persisted bytes and final outputs with a preserved executable on identical deliveries, including cold process replay. No checkpoint trust, reduced durability or external service is introduced.

The archive still scales with revisions. A sequence of changing prefixes still requires work proportional to the sum of the full projection sizes. Independent local timings do not establish networked recovery objectives.

## Full history replay

2026-12-16 · P06-E01, P06-E05 · Proposed extension

The 512-trade projection allocates temporary maps for each obligation and sorts the whole confirmation set on each change. Give each verified trade one slot after the stable due-date sort. In each projection, collect the two possible legs in that slot and check the trade, date, type, amounts and duplicates. A reusable two-account workspace belongs to a single sequential pass. It must be empty before reading a new pair. Keep balances and published obligations private to each revision.

Maintain a separate ordered list of distinct receipts inside the replay. Insert a single new leg at its binary search position. Sort once for a larger batch. This preserves canonical trade and leg order for the scenario digest regardless of arrival order or duplication. No index is persisted. A historical acknowledgement still requires all later records to pass verification.

Recompute outstanding cash and shares directly from the final dispositions, in due-date order for each instrument. Refuse an unknown instrument or disposition even if the round trip balances. Preserve checked integer addition. For canonical JSON strings, copy consecutive unescaped bytes together after validating UTF-8 and forbidden values. The [measurements](../certification/M4-evidence.md#full-history-and-restart) separate projection cost from process startup and durable publication.

Compare the preserved controller, revised controller, independently computed history and one-shot settlement at the 1,024-revision ceiling. Count the opening separately. Exercise interrupted publication, competing writers, rejected over-capacity appends, and conflicts in an already committed prefix. Keep single-delivery and grouped costs separate. A grouped acknowledgement still requires the writer to publish and sync each numbered record before advancing.
