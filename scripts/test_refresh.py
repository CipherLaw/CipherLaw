from datetime import date, datetime
import json
from html import escape
import unittest

import refresh as r


def event(day, name, **extra):
    return dict(id=name, date=day, kind="deadline", status="binding",
                display=r.label(date.fromisoformat(day)), text="Published text.",
                source={"title": "Source", "url": "https://example.org/"}, **extra)


class ProfileTests(unittest.TestCase):
    def test_research(self):
        entries = "".join(
            f"<item><title>Study [{i}]</title><link>{r.SITE}research/{i}</link>"
            f"<pubDate>0{i} Dec 2026 12:00:00 GMT</pubDate></item>"
            for i in (1, 3, 2, 4, 3, 5)
        )
        feed = f"<rss><channel>{entries}</channel></rss>"
        result = r.research(feed, datetime(2026, 12, 4, 14, tzinfo=r.EASTERN))
        self.assertEqual([line.split("/research/")[1][0] for line in result.splitlines()], list("432"))
        self.assertIn(r"Study \[4\]", result)

    def test_incomplete_data(self):
        with self.assertRaises(ValueError):
            r.research("<rss/>", datetime.now(r.EASTERN))
        with self.assertRaises(ValueError):
            r.deadlines(b"<html></html>")
        with self.assertRaises(ValueError):
            r.checked_url("https://example.org/research/story", article=True)
        with self.assertRaises(ValueError):
            r.replace_section("missing markers", "timeline", "news")

    def test_rotation(self):
        entries = [
            event("2027-01-01", "cnsa-new-acquisitions"),
            event("2027-01-01", "niap-cnsa-1-evaluation"),
            event("2027-03-19", "cbom-elements", calculated=True),
            event("2027-07-01", "niap-cnsa-1-listing"),
            event("2027-10-01", "niap-archiving", approximate=True, through="2027-12-31"),
            event("2028-01-01", "niap-cnsa-2-evaluation"),
            event("2029-01-01", "niap-cnsa-2-listing"),
        ]
        page = f'<div data-transition data-events="{escape(json.dumps(entries))}"></div>'
        rows = r.deadlines(page.encode())
        block, assets = r.timeline(rows, date(2026, 12, 30))
        self.assertIn("#cnsa-new-acquisitions", block)
        self.assertIn("Jan 1, 2028", block)
        self.assertNotIn("Oct 1, 2027", block)
        self.assertEqual(len(assets), 4)
        for svg in assets.values():
            self.assertIn("CISA &amp; NIST", svg)
        after, new_assets = r.timeline(rows, date(2027, 1, 1))
        self.assertIn("#cbom-elements", after)
        self.assertNotEqual(assets, new_assets)
        self.assertIn("Forecast", r.summary(rows, date(2027, 11, 3)))
        self.assertNotIn("Forecast", r.summary(rows, date(2027, 12, 31)))

    def test_readme(self):
        text = "head\n<!-- research:start -->\n<!-- research:end -->\ntail"
        result = r.replace_section(text, "research", "article")
        self.assertTrue(result.startswith("head\n"))
        self.assertTrue(result.endswith("\ntail"))
        self.assertEqual(r.replace_section(result, "research", "article"), result)
