# OneMarket market data API for Dhaka equities

Proposal for discussion · 15 December 2026 · No service launched

**Local prototype.** The [SIM sandbox](../runbooks/developer-api.md) provides four GET operations, recovery exercises, a [Python client](../../sdk/python/README.md), optional temporary keys and an [offline demo kit](../../dashboard/kit/README.md). It has no external market connection. The [broker brief](../partnerships/broker-pilot.md) and [data rights worksheet](../partnerships/data-rights.md) support parallel evaluation. No pilot or data license has been agreed.

## The first customer

Start with a broker or financial software team building a watchlist. A customer sees an unchanged price and asks whether trading is quiet or the feed stopped. Give the developer a way to answer that question, recover a missed update and explain where the number came from.

Test demand for this capability before buying data. Existing services already offer quotes. It remains an open question whether teams will pay for consistent timestamps, reliable recovery, clear usage rights and local support.

## What a developer could build

Use the [existing five-symbol simulator](market-stream.md) to demonstrate one watchlist and one chart. The [current viewer protocol](markets-transport.md) remains separate.

| Local SIM interface | First use |
|---|---|
| `GET /v1/instruments` | Discover identifiers, display names, currency and price units. Keep fictional symbols in a separate namespace. |
| `GET /v1/quotes?symbols=NEXA,ORBT` | Fetch a watchlist snapshot with last trade price, volume, source, event time, receipt time, feed health and a resume cursor. |
| `GET /v1/candles?symbol=NEXA&interval=1m` | Draw minute bars through the last accepted update. Mark partial bars explicitly. |
| `GET /v1/updates?symbols=NEXA,ORBT&cursor=CURSOR` | Fetch the next ordered page after a saved snapshot and resume after an interruption. |
| `WS /v1/stream` | Follow changes from a cursor scoped to the same session and instruments. Request a new snapshot if recovery is impossible. |

Label the origin (simulated, end-of-day, delayed or real-time) separately from feed health (healthy, stale or unknown). A delayed feed can be healthy. A healthy connection alone cannot establish the age of a quote. If neither the provider nor an independent heartbeat establishes continuity, show unknown. Never infer individual trades or order book depth from periodic price snapshots.

**First acceptance test.** Build a chart from a snapshot, drop update 256, deliver 257 twice and reconnect. Mark the last good state stale until recovery completes. Verify the same prices, volumes and candles as uninterrupted replay. Repeat across a session change and reject the old cursor. Keep all examples synthetic, read-only and separate from order entry.

## Who supplies the data

| Path | What the public material establishes | Decision |
|---|---|---|
| [StockChartBD API](https://www.stockchartbd.com/developers.php?lang=en) | Free, 120 requests per hour per IP. Its [terms](https://stockchartbd.com/terms.php) describe delayed prices and restrict republication as an independent service. | Use as a feature comparison. The API page's commercial-use language leaves redistribution unclear. |
| [Oanor regional catalog](https://www.oanor.com/categories/stocks-asia-pacific) | Five-minute delay and €16.10 per month for the entry paid plan. The catalog and [product page](https://oanor.com/api/dse-api) give different free quotas. | Benchmark the price of delayed quotes. No onward data rights verified. |
| [ICE venue list](https://www.ice.com/fixed-income-data-services/access-and-delivery/connectivity-and-feeds/consolidated-feed/coverage-list) | Dhaka is listed as end-of-day. The [developer catalog](https://developer.ice.com/fixed-income-data-services/catalog/dhaka-stock-exchange-dse) also mentions real-time service. | Request the precise feed, sample messages and fees before assuming intraday coverage. |
| [DSE data services](https://www.dse.com.bd/products) | The product listing advertises real-time data. Its [MDS sheet](https://www.dse.com.bd/api/pageDocuments/file/iMDS-1.pdf) describes delayed data. [Website terms](https://www.dse.com.bd/terms) restrict reproduction of trade data. | Ask about a technology partnership, a licensed distributor agreement and a test environment. |

For a trial, [LSEG](https://developers.lseg.com/en/api-catalog/real-time-opnsrc/rt-sdk-cc) and [SIX](https://www.six-group.com/en/products-services/financial-information/delivery-methods/api/demo.html) accept requests. Eligibility for Dhaka equities and rights to redistribute remain unconfirmed.

## Two commercial paths

1. **License software to a broker.** Run the adapter inside the broker's environment if its contract permits that processing and use. Charge for integration and support. Keep each broker's data isolated. A broker login alone supplies no evidence of permission.
2. **Distribute data to developers.** Negotiate written rights covering each data product, APIs for third parties, display, automated processing, storage, replay, derived bars, user reporting and termination. Compare minimum fees and per-user charges against what prospective customers will pay. Offer delayed or end-of-day access first if those rights are more attainable.

Start with a free, local simulator. Ask three prospective teams to build the same watchlist from the documentation. Measure time to first chart, recovery correctness and which features they would pay for. Seek one concrete pilot commitment before taking on recurring data fees. These are proposed tests. Demand and pricing remain unvalidated.

## Suggested partner inquiry

> I am developing OneMarket, a read-only market data API and dashboard for Dhaka equities. The prototype uses simulated data to help developers test pricing, charting and recovery from interrupted feeds. Could you advise whether you support a private technical trial and, separately, a commercial agreement allowing third-party developers to access data through our API? Please distinguish end-of-day, delayed and real-time coverage, including permitted uses, retention, reporting obligations, minimum fees and any broker sponsorship requirements. If direct redistribution is unavailable, could a licensed broker deploy our software internally under an approved arrangement?

The [original inquiry](../runbooks/dse-mds-inquiry.txt) remains a separate private-evaluation draft. The [SIM ceiling](../../manifests/program.yaml) and [U-009](../../manifests/unknowns.yaml) remain unchanged. No external contact, data acquisition or release is authorized by this proposal.
