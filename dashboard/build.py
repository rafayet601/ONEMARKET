"""Build a self-contained synthetic SIM workspace or run connected local practice."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from html import escape
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

if __package__:
    from . import developer_api, evidence, feed, flow, market, market_stream, markets_page, practice, scenario
else:
    # Also resolve the repository's replay utility when invoked as a script.
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    import developer_api
    import evidence
    import feed
    import flow
    import market
    import market_stream
    import markets_page
    import practice
    import scenario

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
OUT = ROOT / "build/dashboard"
SIZES = [10, 50, 100, 250]


def encode(data):
    return json.dumps(data, allow_nan=False, sort_keys=True, separators=(",", ":")).replace("<", "\\u003c")


def benchmark(path=ROOT / "docs/certification/load/portfolio-stream.json"):
    """Keep the separate scheduled load sample out of the seeded trade timeline."""
    series = json.loads(path.read_bytes())
    run, = [r for r in series["runs"] if r["variant"] == "sustained"]
    report = run["report"]
    digest = sha256((json.dumps(report, sort_keys=True, indent=2)+"\n").encode()).hexdigest()
    if not (series["label"] == report["label"] == "SYNTHETIC_REFERENCE"
            and series["schema"] == "onemarket.sim.stream-comparison.v1"
            and report["schema"] == "onemarket.sim.stream-load.v1"
            and report["informational"] is True and digest == run["report_sha256"]
            and report["offered"] == report["completed"] + report["refused"]):
        raise ValueError("invalid local benchmark")
    fields = dict(p99_ns=report["response_ns"]["p99"], **{k: report[k] for k in (
        "window_ns", "completed", "achieved_per_s", "refused", "recovery_ns")})
    if any(type(n) is not int or n < 0 for n in fields.values()):
        raise ValueError("invalid benchmark metric")
    return dict(fields, digest=digest)


def check_cancel(before, after):
    order = before["orders"][0]
    # Cancellation releases only the unfilled remainder. Completed executions
    # and their cash and stock movements are final in this practice account.
    if (after["decision"]["status"] != "CANCELED" or after["trades"] != before["trades"]
            or after["orders"] != [dict(order, remaining=0, status="CANCELED"), *before["orders"][1:]]
            or after["account"] != dict(before["account"], held_minor=0, reserved=[0]*len(before["depth"]))):
        raise ValueError("cancellation did not release the remaining collateral")


def prepare_changes(quotes, jobs):
    """Generate isolated receipt branches. No two workers share an archive."""
    def branch(job):
        ticket, original, change = job
        with practice.Practice(quotes) as client:
            if client.reset()["head"] != ticket["head"] or client.order(ticket) != original:
                raise ValueError("amendment prefix drift")
            result = client.order(change)
            if result["decision"]["status"] != "REPLACED":
                raise ValueError("amendment preset rejected")
            choice = dict(ticket=change, result=result)
            if result["orders"][0]["remaining"]:
                cancel = dict(ticket, head=result["head"], key="cancel-"+change["key"], action="CANCEL",
                              price_ticks=0, qty_units=0, target_order=result["orders"][0]["order_id"])
                choice["cancel"] = client.order(cancel)
                check_cancel(result, choice["cancel"])
            return ticket["key"], choice

    choices = {}
    if jobs:
        with ThreadPoolExecutor(max_workers=2) as pool:
            for key, choice in pool.map(branch, jobs):
                choices.setdefault(key, []).append(choice)
    return choices


def prepare(journey, standalone):
    verified = evidence.load_journey(journey)
    recovery = feed.build(journey, verified)
    quotes = market.build_market()
    choices, jobs = {}, []
    with practice.Practice(quotes) as client:
        start = client.reset()
        if standalone:
            for symbol in quotes["instruments"]:
                for side in ("BUY", "SELL"):
                    for price in [symbol["bids"][0][0], symbol["last"], symbol["asks"][0][0]]:
                        for qty in SIZES:
                            key = f"{symbol['id']}-{side}-{price}-{qty}"
                            if client.reset() != start:
                                raise ValueError("practice reset drift")
                            ticket = dict(head=start["head"], key=key, instrument_id=symbol["id"],
                                          action=side, price_ticks=price, qty_units=qty, target_order=0)
                            result = client.order(ticket)
                            choices[key] = result
                            if result["orders"] and result["orders"][0]["remaining"]:
                                for change in practice.amendment.presets(client.instruments, quotes["limits"], result):
                                    jobs.append((ticket, result, change))
                                cancel = dict(ticket, action="CANCEL", head=result["head"], key="cancel-"+key,
                                              price_ticks=0, qty_units=0, target_order=result["orders"][0]["order_id"])
                                after = client.order(cancel)
                                check_cancel(result, after)
                                if not result["trades"] and (after["account"] != start["account"]
                                                             or after["depth"] != start["depth"]):
                                    raise ValueError("unfilled cancellation did not restore opening state")
                                choices["cancel-"+key] = after
    return dict(journey=verified, market=quotes, initial=start, choices=choices, changes=prepare_changes(quotes, jobs),
                drill=scenario.build_scenario(quotes), flow=flow.build_flow(quotes),
                sizes=SIZES, standalone=standalone, benchmark=benchmark(), recovery=recovery)


def opening_table(model):
    """A read-only snapshot stays visible if the browser cannot run the application."""
    def bdt(minor):
        return f"{minor // 100:,}.{minor % 100:02d}"

    rows = []
    for s in model["market"]["instruments"]:
        rows.append(f'<tr><td>{escape(s["symbol"])}</td><td>{bdt(s["last"])}</td>'
                    f'<td>{bdt(s["bids"][0][0])}</td><td>{bdt(s["asks"][0][0])}</td>'
                    f'<td>{s["volume"]:,}</td></tr>')
    return "".join(rows)


def desk_template():
    html = (HERE / "index.html").read_text()
    for placeholder, filename in [("/*__STYLE__*/", "style.css"), ("/*__DRILL__*/", "drill.js"),
                                  ("/*__FEED__*/", "feed.js"),
                                  ("/*__AMEND__*/", "amend.js"),
                                  ("/*__FLOW__*/", "flow.js"),
                                  ("/*__ORDER_HISTORY__*/", "order_history.js"),
                                  ("/*__APP__*/", "app.js")]:
        html = html.replace(placeholder, (HERE / filename).read_text())
    # The browser parses all six fragments as a single script. Keep the
    # separate JSON dataset out of the syntax check and never execute the JS.
    node = shutil.which("node")
    if node:
        _, inline = html.split("<script>")
        script, _ = inline.split("</script>")
        # Compile as a classic script. Node's CommonJS wrapper permits a
        # top-level return which would prevent the entire desk from loading.
        compile_script = "new (require('node:vm').Script)(require('node:fs').readFileSync(0, 'utf8'))"
        result = subprocess.run([node, "-e", compile_script], input=script.encode("utf-8"),
                                capture_output=True, timeout=10)
        if result.returncode:
            raise ValueError("Dashboard JavaScript check failed\n" + result.stderr.decode(errors="replace"))
    else:
        print("Node unavailable, skipping dashboard JavaScript syntax check.", file=sys.stderr)
    return html


def render(model, template=None):
    html = desk_template() if template is None else template
    html = html.replace("__SNAPSHOT__", opening_table(model))
    if model["standalone"]:
        html = html.replace("connect-src 'self'", "connect-src 'none'")
    return html.replace("__DATA__", encode(model)).encode("utf-8")


def publish(name, content):
    """Publish one standalone file by atomic replacement."""
    path = OUT / name
    with tempfile.NamedTemporaryFile(dir=OUT, delete=False) as tmp:
        tmp.write(content)
    try:
        os.replace(tmp.name, path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--journey", type=Path, help="reuse this verified SIM journey")
    parser.add_argument("--serve", action="store_true")
    parser.add_argument("--retain", action="store_true", help="reopen verified SIM state across server restarts")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    if args.retain and not args.serve:
        parser.error("--retain requires --serve")
    if os.getenv("ONEMARKET_ENV") != "SIM":
        sys.exit("dashboard requires SIM")
    os.chdir(ROOT)
    os.umask(0o077)
    template = desk_template()
    if args.journey is None:
        result = subprocess.check_output([sys.executable, "tools/cert-harness/journey.py"], timeout=180, text=True)
        line, = [line for line in result.splitlines() if line.startswith("Verified ")]
        args.journey = Path(line.rsplit(" in ", 1)[1])
    model = prepare(args.journey, not args.serve)
    html = render(model, template)
    viewer = markets_page.render_offline(model["market"])
    if args.serve:
        try:
            if args.retain:
                OUT.mkdir(exist_ok=True, parents=True)
            practice.serve(html, model["market"], args.port, OUT / "practice" if args.retain else None,
                           markets_html=viewer)
        except (OSError, ValueError, practice.PracticeError) as error:
            sys.exit(f"Could not serve local practice ({error}). Use make dashboard for offline replay.")
        except KeyboardInterrupt:
            print("Local practice stopped.")
    else:
        OUT.mkdir(exist_ok=True, parents=True)
        sandbox = developer_api.explorer(developer_api.Replay(market_stream.project(model["market"])))
        sandbox_path = publish("Developer.html", sandbox)
        print(sandbox_path, sha256(sandbox).hexdigest(), "offline API explorer", flush=True)
        markets_path = publish("Markets.html", viewer)
        print(markets_path, sha256(viewer).hexdigest(), "read-only SIM replay", flush=True)
        path = publish("OneMarket.html", html)
        changes = [c for options in model["changes"].values() for c in options]
        print(path, sha256(html).hexdigest(), len(model["choices"]), "verified practice outcomes,",
              len(changes), "amendments and", sum("cancel" in c for c in changes), "subsequent cancels", flush=True)


if __name__ == "__main__":
    main()
