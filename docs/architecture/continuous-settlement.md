# Gross settlement for a closed portfolio

Proposed · SYNTHETIC_REFERENCE · DEV and SIM only

The CLI accepts a portfolio opening document, its closed archive, an independently retained head and a scenario bound to that same head. Verify every wave with the broker's read-only replay. The scenario pins the existing effective-dated gross pack. Require the same market dependency in every lane. A missing schedule, divergent replay, unknown confirmation or position discrepancy prevents publication.

Index each fresh routed order by instrument and exchange order number. Client retries, cancels and denials cannot create new orders. Convert each unique execution into one gross obligation using fixed-point tick values. Apply projected transfers in execution order. For actual simulated transfers, consider earlier due dates first and preserve execution order within a date. Each account has one cash balance across all instruments and separate share quantities by instrument. Use the existing paired-leg disposition rules. No transfer occurs on a pending, missing, failed or corporate-action-blocked leg. Insufficient settled resources abort the candidate report.

Compare projected balances with the closed broker positions. Independently check the difference from simulated settlement against the signed movements of unresolved obligations. Preserve individual gross obligations even when their combined effect is zero. The canonical output includes a digest of state. It grants no settlement authority and updates no source account.

## Reproduce

After building the tools, pass either verified two-wave archive from the continuous session driver to the CLI. The head below is for the committed synthetic opening, instructions and rules.

```sh
ONEMARKET_ENV=SIM build/tools/settleportfolio tests/fixtures/sim/portfolio.json "$archive" \
  999989d623c080e799d3062f7c6585ddfae7dfc4942c9081f238ce77b1675c2d \
  tests/fixtures/posttrade/continuous.json
```

Both synthetic receipts for each execution are READY. The first trade transfers 20 shares against 20,000 minor units on 2026-12-15. The second transfers 60 shares against 60,000 minor units on 2026-12-16. Buyer A finishes with 20,000 minor units and holdings of 20 and 60. The expected state hash is `dd5e0fb001ca6f2abaecd14b8d5df2ea7d7fd44d143cce542153b3cb50c06998`. On the earlier date, only the first pair is due. Missing or failed securities readiness on the second date leaves A with 80,000 settled minor units and zero settled shares of the second instrument.

The [tests](../../go/settlement_mock/portfolio_test.go) compare two full replays, verify these economic outcomes and reject incorrect amounts, contradictory confirmations, unknown trade IDs, stale pins, balance mismatches and signed overflow across instruments.
