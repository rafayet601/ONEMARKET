# OneMarket offline demo

**SYNTHETIC_REFERENCE · SIM only.** Explore one recording of five fictional symbols. All prices are in Bangladeshi taka. The examples need no account, key, server or exchange connection.

Extract the archive into an empty folder. Keep the files together. To check for damage, run `shasum -a 256 -c SHA256SUMS` on macOS or `sha256sum -c SHA256SUMS` on Linux. These checks detect changed files. They cannot authenticate the sender.

## Explore the recording

1. Open **Markets.html** in a current browser with JavaScript and Web Crypto enabled. At update 240 select **Simulate gap** and then **Recover**. NEXA stays at BDT 125.75 while its traded volume increases by 1,710 shares.
2. Open **Developer.html**. Choose **Candles** at **#255** and select AXIS. The latest minute is partial. Choose **Updates** to see the next two frames for FLUX, VELA and AXIS. Their combined share count increases from 1,047,250 to 1,053,890.
3. Select **View #257** for the matching quotes and cursor, then **Candles** to return to AXIS. Update 256 closed the previous minute. Update 257 opened a new partial candle. In **Updates**, switch the watchlist to NEXA and ORBT to compare their recovery.

To try an interrupted connection, select **Restart replay**, **Simulate disconnect** and **Recover** in Markets. The viewer verifies the saved snapshot, ignores a repeated trade at update 240 and pauses at 241. The drill runs entirely in this tab.

## Reproduce the recovery in Python

With Python 3.9 or later, open a terminal in the extracted folder. The example uses only the standard library and the included SDK.

```sh
ONEMARKET_ENV=SIM python3 -B demo.py
```

On Windows PowerShell, run `$env:ONEMARKET_ENV = 'SIM'` and then `py -3 -B demo.py`.

The script loads the JSON from Developer.html and applies updates 256 and 257 once each to both watchlists. Look for **Matched snapshot 257**. It checks the last prices, cumulative shares, turnover, one-minute candles and resume cursor against the saved responses before printing the trades.

## Select any of the 31 saved requests

In **Developer.html**, choose a request and open **Quickstart**. Change **Full repository** to **Extracted ZIP**. Copy the displayed CLI or Python SDK example. You can also click **Copy path** and pass the path as a single quoted argument for formatted JSON. Both `/api/v1/` and `/v1/` work. Keep the parameters in the recorded order.

```sh
ONEMARKET_ENV=SIM python3 -B demo.py '/api/v1/quotes?symbols=NEXA,ORBT&at=255'
ONEMARKET_ENV=SIM python3 -B demo.py '/v1/candles?symbol=NEXA&interval=1m&at=257'
```

To try the Python SDK interactively, start `ONEMARKET_ENV=SIM python3 -B` in the extracted folder and run the following.

```python
from demo import offline_client
client = offline_client()
snapshot = client.quotes(["NEXA", "ORBT"], at=255)
print(client.updates(["NEXA", "ORBT"], snapshot["cursor"], limit=2))
```

The adapter reads only saved responses. In the extracted folder, `sdk/python/onemarket.py` contains the client and `contracts/openapi/market-data.v1.yaml` describes the fields and units. Rebuilding the simulation or starting an optional service requires the full repository.
