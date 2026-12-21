# Rule packs

Rules are configuration, never compiled constants. An activated rule set is immutable: a change is a new file with a new `rule_set_id`. T+1 and scrip-netting packs stay inactive until a human clears U-006 and U-007.

The M4 offline fixtures pin syn-gross.r1.json and syn-review.r1.json by the SHA-256 of canonical JSON. The first supplies explicit synthetic dates, instruments and T+2/T+3 offsets. The second supplies the review window, size, distinct levels and cancellation thresholds. The inactive T+1 and netting files reproduce the ADR-0004 test vectors. The fixture runner cannot approve or activate any file.
