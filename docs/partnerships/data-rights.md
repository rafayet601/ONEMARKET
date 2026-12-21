# DSE data rights and offer comparison

**Keep OneMarket on simulated data.** No written offer or distribution grant is on file. The [distribution inquiry](dse-distribution.txt) and [private evaluation draft](../runbooks/dse-mds-inquiry.txt) are unsent. This worksheet supports commercial review. It gives no permission to contact a provider, purchase data or connect.

## What to clarify with DSE

Checked 15 December 2026 against DSE's public materials.

- Use the [official contact directory](https://www.dse.com.bd/contact) to identify the team responsible for licensing.
- [Data Services](https://www.dse.com.bd/products) describes MDS as real-time. The [MDS sheet](https://www.dse.com.bd/api/pageDocuments/file/iMDS-1.pdf) describes delayed data, a one-minute calculation interval and a 10–20 second delay. Ask what each interval measures and which tier the quote covers. The [end-of-day sheet](https://www.dse.com.bd/api/pageDocuments/file/EOD-1.pdf) lists closing statistics. Confirm historical coverage separately.
- [Website terms](https://www.dse.com.bd/terms) restrict reproduction of trade data and the live ticker. Exclude website collection from the plan. Ask for explicit rights covering the proposed service.

## Compare written offers

Copy this table for each product and tier. Enter **permitted**, **excluded** or **unresolved** for each use, with the clause and document date. Treat silence and conflicting terms as unresolved. Keep confidential agreements in controlled storage and record references here.

| Evidence or use | Offer A | Offer B |
|---|---|---|
| Provider, contracting entity, quote ID, expiry, evidence location | | |
| DSE agreement or authority to sublicense this product and territory | | |
| Product, instruments, fields, history range, update interval and delay | | |
| Private trial, one developer, duration and sample retention | | |
| Broker installation, staff access, vendor support and hosting location | | |
| Commercial developer API, raw quotes, customer display and automated use | | |
| Historical downloads, storage, replay and publication of derived bars | | |
| Subscriber categories, access controls, attribution, reports and audits | | |
| Term, renewal, cancellation, revocation and deletion deadlines | | |
| Specification version, test access, corrections and gap recovery | | |
| Currency, setup, minimums, variable rates, taxes and quote assumptions | | |
| First-year cost, binding term cost, open questions and owner | | |

Compare the same number of firms, users and requests for both offers. Calculate the minimum commitment with zero customers and the cost of one paying pilot. Add setup, recurring charges, usage, taxes, hosting and support. Apply each fee floor once, checking whether usage counts toward it. Leave missing prices unknown. Compare the pilot's expected revenue with its full cost before committing.

## Next decisions

1. **The project owner** can review the draft and choose whether to send it. Start with a synthetic watchlist demo and establish what one pilot customer would pay.
2. **Commercial and legal reviewers** should check the provider's authority, resolve exclusions in writing and compare fees. If API distribution is unavailable, assess a broker-hosted pilot under explicit broker and vendor permissions. If real-time access is too costly, evaluate separately licensed delayed or end-of-day data.
3. **Engineering** should request authorized samples and verify timestamps, missed updates, corrections, access revocation and deletion under the agreed test scope. Keep [U-009](../../manifests/unknowns.yaml) and [GAP-1](../architecture/context-map.md) open pending evidence and owner review. A quote or trial account cannot lift the [SIM ceiling](../../manifests/program.yaml). Continue synthetic testing until the required agreements and human approvals are in place.
