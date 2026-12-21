"""Validate the acceptance harness without substituting a DOM for a real browser."""
from html.parser import HTMLParser
from unittest import TestCase

if __package__:
    from . import browser_check
else:
    import browser_check


class Frames(HTMLParser):
    def __init__(self):
        super().__init__()
        self.pages = []

    def handle_starttag(self, tag, attrs):
        if tag == "iframe":
            attributes = dict(attrs)
            self.pages.append((int(attributes["width"]), attributes["srcdoc"]))


class BrowserHarness(TestCase):
    def test_developer_explorer_requires_its_own_finished_result(self):
        result = "PASS api explorer 1440,1024,768,390,320"
        self.assertEqual(browser_check.check(f"<body>{result}</body>", explorer=True), result)
        with self.assertRaises(ValueError):
            browser_check.check("<body>PASS markets 1440,1024,768,390,320</body>", explorer=True)
        self.assertIn("PASS api explorer", browser_check.markets_document("demo", explorer=True))

    def test_exact_page_appears_at_every_size(self):
        page = """<!doctype html><body aria-label='"৳" &amp; <>'><script>1 < 2</script></body>"""
        frames = Frames()
        test = browser_check.document(page, "retained")
        frames.feed(test)
        frames.close()
        self.assertEqual(frames.pages, [(w, view) for view in (page, "retained")
                                        for w in (1440, 1024, 768, 390, 320)])
        with self.assertRaises(ValueError):
            browser_check.check(test)

    def test_only_a_finished_render_passes(self):
        offline = "PASS 1440,1024,768,390,320"
        result = offline + " retained 1440,1024,768,390,320"
        self.assertEqual(browser_check.check(f"<html><body>{result}</body></html>"), result)
        for failure in ("", "FAIL 320 px · inactive confirm", "PASS 1440", result + ",320", "PASS", offline):
            with self.subTest(output=failure), self.assertRaises(ValueError):
                browser_check.check(f"<body>{failure}</body>")
