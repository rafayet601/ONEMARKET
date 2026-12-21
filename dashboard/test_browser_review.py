"""Check offline packaging and result handling independently of browser acceptance."""
from html.parser import HTMLParser
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

if __package__:
    from . import browser_review as review
else:
    import browser_review as review


class Suites(HTMLParser):
    def __init__(self):
        super().__init__()
        self.expected = []
        self.documents = []

    def handle_starttag(self, tag, attrs):
        if tag == "section":
            self.expected.append(dict(attrs)["data-expected"])
        if tag == "iframe":
            self.documents.append(dict(attrs)["srcdoc"])


class BrowserReview(unittest.TestCase):
    def test_sim_required_before_reading_assets(self):
        for mode in ("", "DEV", "PROD"):
            with patch.dict(os.environ, ONEMARKET_ENV=mode), patch.object(review, "render") as render:
                with self.assertRaises(SystemExit):
                    review.main()
                render.assert_not_called()

    def test_all_documents_match_headless_harness_and_exact_markers(self):
        checks = review.checks
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp).resolve() / "dashboard"
            folder.mkdir()
            pages = ["""<p>তথ্য &amp; '"</p>""", "<script>1 < 2</script>", "</iframe></template>"]
            for name, page in zip(("OneMarket", "Markets", "Developer"), pages):
                (folder / (name + ".html")).write_text(page, encoding="utf-8")
            with patch.dict(os.environ, ONEMARKET_ENV="SIM"), patch.object(checks, "OUT", folder), \
                    patch.object(checks, "retained_fixture", return_value="desk") as fixture, \
                    patch("builtins.print"):
                review.main()
                fixture.assert_called_once_with(pages[0])
            output = folder.parent / "verification/BrowserReview.html"
            self.assertEqual(output.stat().st_mode & 0o777, 0o600)
            page = output.read_text(encoding="utf-8")
            self.assertIn("connect-src 'none'", page)
            suites = Suites()
            suites.feed(page)
            suites.close()
            self.assertEqual(suites.documents, [checks.document(pages[0], "desk"),
                                                checks.markets_document(pages[1]),
                                                checks.markets_document(pages[2], explorer=True)])
            self.assertEqual(len(suites.expected), 3)
            for i, marker in enumerate(suites.expected):
                self.assertEqual(checks.check(f"<body>{marker}</body>", markets=i == 1, explorer=i == 2), marker)

    def test_runner_refuses_partial_invalid_or_timed_out_results(self):
        # Exercise only the parent result collector, with deterministic timers.
        script = review.RUNNER.split("<script>")[1].split("</script>")[0]
        stub = """
const assert=require('node:assert/strict');
const summary={}, sections=[];
let poll,expire,frame;
const document={querySelector:()=>summary, querySelectorAll:()=>sections, body:{append:f=>frame=f}};
const setInterval=f=>poll=f, setTimeout=f=>expire=f;
const clearInterval=()=>poll=null, clearTimeout=()=>expire=null;
const cases=[
 ['PASS all',0,'passed'], ['PASS',0,'incomplete'], ['PASS all extra',0,'incomplete'],
 ['FAIL width',0,'failed'], ['PASS all',1,'incomplete'], ['',0,'incomplete'],
 ['INCOMPLETE Tab hidden',0,'incomplete']
];
for(const [textContent,childElementCount] of cases){
 const body={textContent,childElementCount}, state={dataset:{}};
 const test={contentDocument:{body},remove(){assert.equal(frame,this);frame=null}};
 const template={content:{firstElementChild:{cloneNode:()=>test}}};
 sections.push({dataset:{expected:'PASS all'},state,querySelector:k=>k==='strong'?state:k==='h2'?{textContent:'Desk'}:template});
}
"""
        verify = """
(async()=>{
 for(const [i,[,,want]] of cases.entries()){
  assert.equal(sections[i].state.textContent,'Running');
  poll();
  if(expire)expire();
  assert.equal(sections[i].state.dataset.result,want);
  assert(!frame&&!poll&&!expire);
  await Promise.resolve();
 }
 assert.equal(sections[6].state.textContent,'INCOMPLETE Tab hidden');
 assert.equal(summary.textContent,'1 of 7 sections passed');
 assert.match(document.title,/Desk · Incomplete · unexpected result · 1 of 7 sections passed/);
})();
"""
        subprocess.run(["node", "--unhandled-rejections=strict", "-e", stub + script + verify],
                       check=True, timeout=10)
