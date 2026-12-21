"""Package the desktop and mobile SIM assertions for manual offline review.

Run one suite at a time so the keyboard tests never compete for focus.
Only the harness's final plain-text body can pass. Generating this file
does not run the assertions or satisfy headless or loopback acceptance.
"""
from html import escape
import os
import tempfile
from pathlib import Path

if __package__:
    from . import browser_check as checks
else:
    import browser_check as checks


HEADER = """<!doctype html>
<html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline';
 style-src 'unsafe-inline'; frame-src 'self'; img-src data:; connect-src 'none'; form-action 'none'; base-uri 'none'">
<title>OneMarket · Offline browser review</title>
<style>
body{margin:0 auto;max-width:44rem;padding:5vw;color:#142939;background:#f5f8fb;font:1rem/1.5 system-ui}
h1,h2,p{margin:.3rem 0}h2{font-size:1.12rem}
header{margin-bottom:2rem}small{color:#365366;letter-spacing:.06em}
section{padding:1rem 0;border-top:1px solid #b6c7d1;overflow-wrap:anywhere}
strong{display:block;color:#365366}strong[data-result=passed]{color:#006749}
strong[data-result=failed],strong[data-result=incomplete]{color:#992b21}
iframe{position:fixed;top:0;left:0;opacity:0;pointer-events:none;border:0}
</style>
<main><header><small>ONEMARKET · SIM · SYNTHETIC_REFERENCE</small>
<h1>Offline browser review</h1>
<p>Keep this tab active while the keyboard and layout checks run.
Reload to repeat. Each section has a 60-second limit.</p>
<p>All data is recorded. Network connections and release approval are outside this review.</p>
<noscript>Incomplete. Enable JavaScript to run the checks.</noscript></header>
"""

RUNNER = """
<p role="status" id="summary">Waiting for checks</p></main>
<script>
"use strict";
function review(section){
 const state=section.querySelector('strong');
 const frame=section.querySelector('template').content.firstElementChild.cloneNode();
 state.textContent='Running';
 return new Promise(resolve=>{
  const stop=setTimeout(()=>finish('incomplete','Incomplete · timed out'),60000);
  const poll=setInterval(()=>{
   const body=frame.contentDocument?.body;
   if(!body||body.childElementCount||!body.textContent)return;
   const result=body.textContent;
   if(result===section.dataset.expected)finish('passed',result);
   else if(result.startsWith('FAIL '))finish('failed',result);
   else if(result.startsWith('INCOMPLETE '))finish('incomplete',result);
   else finish('incomplete','Incomplete · unexpected result');
  },100);
  function finish(kind,message){
   clearTimeout(stop);
   clearInterval(poll);
   frame.remove();
   state.dataset.result=kind;
   state.textContent=message;
   resolve(kind);
  }
  document.body.append(frame);
 });
}
(async()=>{
 const summary=document.querySelector('#summary');
 const sections=document.querySelectorAll('section');
 let passed=0,firstFailure='';
 for(const section of sections){
  const name=section.querySelector('h2').textContent;
  document.title=name+' · Running · OneMarket offline review';
  if(await review(section)==='passed')passed++;
  else if(!firstFailure){
   firstFailure=name+' · '+section.querySelector('strong').textContent.slice(0,160);
  }
  summary.textContent=passed+' of '+sections.length+' sections passed';
 }
 document.title=(firstFailure?firstFailure+' · ':'')+summary.textContent+' · OneMarket offline review';
})();
</script></html>"""


def section(name, description, document, expected):
    # Keep the iframe rendered. display:none breaks focus and layout assertions.
    return f"""<section data-expected="{escape(expected)}">
<h2>{name}</h2><p>{description}</p><strong role="status">Queued</strong>
<template><iframe title="{name}" tabindex="-1" width="1500" height="960"
 srcdoc="{escape(document)}"></iframe></template></section>"""


def render(folder):
    page = (folder / "OneMarket.html").read_text(encoding="utf-8")
    widths = ",".join(map(str, checks.WIDTHS))
    desk = checks.document(page, checks.retained_fixture(page))
    markets = checks.markets_document((folder / "Markets.html").read_text(encoding="utf-8"))
    developer = checks.markets_document((folder / "Developer.html").read_text(encoding="utf-8"), explorer=True)
    return "".join([
        HEADER, f"<p>Viewport widths in pixels · {widths.replace(',', ', ')}</p>",
        section("OneMarket and retained desk", "Inspect orders, restore a partial fill and halt trading.",
                desk, f"PASS {widths} retained {widths}"),
        section("Markets", "Inspect candles and recover from a gap and a simulated disconnect.",
                markets, f"PASS markets {widths}"),
        section("Developer", "Replay saved API responses and reject inconsistent recordings.",
                developer, f"PASS api explorer {widths}"),
        RUNNER,
    ])


def main():
    if os.environ.get("ONEMARKET_ENV") != "SIM":
        raise SystemExit("Offline browser review requires SIM")
    path = checks.OUT.parent / "verification" / "BrowserReview.html"
    if path.parent.resolve() != path.parent:
        raise SystemExit("Redirected review directory")
    page = render(checks.OUT)
    path.parent.mkdir(mode=0o700, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as staging:
        draft = Path(staging) / path.name
        draft.write_text(page, encoding="utf-8")
        draft.chmod(0o600)
        draft.replace(path)
    print(f"Prepared offline SIM checks. Open {path} in a browser to run them.")


if __name__ == "__main__":
    main()
