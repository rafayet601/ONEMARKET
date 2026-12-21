# Configuration

The M4 draft packs include an explicit synthetic business calendar and review thresholds. The M5 access and disclosure packs specify synthetic verification keys, callback policy and a sample taxonomy. The two files in `synthetic/` pin their canonical hashes independently of submitted documents. No pack has service activation authority.

| Directory | Holds |
|---|---|
| `instruments/` | synthetic instruments |
| `calendars/` | synthetic trading calendars |
| `rules/` | effective-dated rule packs, identified by `rule_set_id` |
| `synthetic/` | M5 trust pins and the SIM-only M6 journey profile with clock, seed and review policy |

Label everything here `SYNTHETIC_REFERENCE` unless it derives from a file in `contracts/authorized/`.
