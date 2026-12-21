-- SYNTHETIC_REFERENCE. One immutable stream per archive.
CREATE TABLE synthetic_ticks
(
    raw String,
    source String MATERIALIZED JSONExtractString(raw, 'source'),
    source_seq UInt64 MATERIALIZED JSONExtractUInt(raw, 'source_seq'),
    instrument_id Int64 MATERIALIZED JSONExtractInt(raw, 'payload', 'instrument_id'),
    business_date String MATERIALIZED JSONExtractString(raw, 'business_date'),
    kind LowCardinality(String) MATERIALIZED JSONExtractString(raw, 'payload', 'kind'),
    side LowCardinality(String) MATERIALIZED JSONExtractString(raw, 'payload', 'side'),
    price_ticks Int64 MATERIALIZED JSONExtractInt(raw, 'payload', 'price_ticks'),
    qty_units Int64 MATERIALIZED JSONExtractInt(raw, 'payload', 'qty_units')
)
ENGINE = MergeTree
ORDER BY (business_date, instrument_id, source, source_seq)
