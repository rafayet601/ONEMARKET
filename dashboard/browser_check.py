"""Run in-page assertions against the packaged dashboard in a headless test process."""
import html
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
OUT = HERE.parent / "build/dashboard"
WIDTHS = (1440, 1024, 768, 390, 320)


def retained_fixture(page):
    """Record a real partial fill and halt. The browser only replays these two replies."""
    if __package__:
        from . import build
    else:
        import build
    model = json.loads(page.split('id="dataset">', 1)[1].split("</script>", 1)[0])
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve() / "store"
        with build.practice.Store(root) as store, build.practice.Practice(model["market"], store=store) as client:
            initial = client.start()
            ticket = dict(action="BUY", key="layout", instrument_id=123456, price_ticks=12845,
                          qty_units=100, target_order=0, head=initial["head"])
            partial = client.order(ticket)
        with build.practice.Store(root) as store, build.practice.Practice(model["market"], store=store) as client:
            if client.start() != partial:
                raise ValueError("retained browser fixture changed during recovery")
            stopped = client.order(dict(action="HALT", head=partial["head"]))
            replies = [dict(state, retained=True, session_id=client.session_id, sequence=i)
                       for i, state in enumerate((partial, stopped), 2)]
    view = build.render(dict(model, standalone=False, choices={})).decode()
    # Inject only into the temporary test frame. No browser networking or
    # test hook in the application. The HTTP checks exercise the real handler.
    stub = """<script>
    window.fetch=async(route,options)=>{
      const [opened,halted]=REPLIES;
      if(route==='/api/session')return {ok:true,json:async()=>opened};
      const body=JSON.parse(options.body);
      if(route!=='/api/order'||body.action!=='HALT'||body.head!==opened.head||
         options.headers['X-Practice-Session']!==opened.session_id||
         options.headers['Idempotency-Key']!=='HALT/'+opened.head)throw Error('unexpected browser request');
      return {ok:true,json:async()=>halted};
    };
    </script>""".replace("REPLIES", build.encode(replies))
    return view.replace("<script>", stub+"<script>", 1)


def document(page, retained=None):
    frames = ""
    for mode, source in (("offline", page), ("retained", retained)):
        if source is not None:
            src = html.escape(source, quote=True)
            frames += "".join(f'<iframe data-mode="{mode}" width="{w}" height="930" srcdoc="{src}"></iframe>'
                              for w in WIDTHS)
    assertions = (HERE / "browser_check.js").read_text()
    return f'<!doctype html><meta charset="utf-8"><body>{frames}<script>{assertions}</script></body>'


def markets_document(page, *, explorer=False):
    source = html.escape(page, quote=True)
    frames = "".join(f'<iframe width="{w}" height="930" srcdoc="{source}"></iframe>' for w in WIDTHS)
    assertions = (HERE / ("api_explorer_check.js" if explorer else "markets_browser.js")).read_text()
    return f'<!doctype html><meta charset="utf-8"><body>{frames}<script>{assertions}</script></body>'


def check(output, *, markets=False, explorer=False):
    # The test replaces all body content only after every case has run.
    result = re.search(r"<body>([^<>]{1,256})</body>", output)
    widths = ",".join(map(str, WIDTHS))
    expected = f"PASS markets {widths}" if markets else f"PASS {widths} retained {widths}"
    if explorer:
        expected = f"PASS api explorer {widths}"
    if not result or result[1] != expected:
        raise ValueError(result[1] if result else "incomplete headless test document")
    return result[1]


def main():
    if os.environ.get("ONEMARKET_ENV") != "SIM":
        sys.exit("browser tests require SIM")
    chrome = shutil.which("google-chrome") or shutil.which("chromium")
    mac = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
    if chrome is None and sys.platform == "darwin" and mac.is_file():
        chrome = str(mac)
    if not chrome:
        sys.exit("Chrome or Chromium required for browser acceptance.")
    page = (OUT / "OneMarket.html").read_text()
    with tempfile.TemporaryDirectory(prefix="ui-test-", dir=OUT) as name:
        folder = Path(name)
        for name, content in [
            ("check", document(page, retained_fixture(page))),
            ("markets", markets_document((OUT / "Markets.html").read_text())),
            ("developer", markets_document((OUT / "Developer.html").read_text(), explorer=True)),
        ]:
            test = folder / (name + ".html")
            test.write_text(content)
            args = [chrome, "--headless", "--disable-background-networking", "--no-first-run",
                    "--disable-extensions", "--user-data-dir=" + str(folder / "temporary-profile")]
            if name == "markets":
                # Allow startup plus one five-second watchdog per viewport.
                args.append("--virtual-time-budget=30000")
            proc = subprocess.run([*args, "--dump-dom", test.as_uri()], capture_output=True, timeout=60)
            if proc.returncode:
                sys.exit(f"Headless test failed ({proc.returncode}). {proc.stderr.decode(errors='replace')[-600:]}")
            print(check(proc.stdout.decode(), markets=name == "markets", explorer=name == "developer"))


if __name__ == "__main__":
    main()
