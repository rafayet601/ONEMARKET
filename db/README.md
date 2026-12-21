# Database migrations

`postgres/migrations/` and `clickhouse/migrations/` hold forward-only SQL named `NNNN_description.sql`, applied in order. Never edit a migration once it has been merged; add another. The [offline replay tool](../docs/runbooks/market-data.md) applies 0001_synthetic_ticks.sql once per fresh embedded ClickHouse archive. The Compose stack has no migration runner.

Store money, prices and quantities as integers. `make lint` rejects `REAL`, `FLOAT`, `DOUBLE PRECISION`, `Float32` and `Float64`.

Neither database is on the synchronous order path.
