"""Refresh only the delimited README sections from the firm's public pages."""
from datetime import date, datetime
from email.utils import parsedate_to_datetime
from hashlib import sha256
from html import escape
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import subprocess
from urllib.parse import quote, urlsplit
from xml.etree import ElementTree as ET
from zoneinfo import ZoneInfo

SITE = "https://www.cipher.law/"
TRACKER = SITE + "post-quantum-cryptography/requirements"
RAW = "https://raw.githubusercontent.com/CipherLaw/CipherLaw/main/assets/"
EASTERN = ZoneInfo("America/New_York")
ROOT = Path(__file__).resolve().parents[1]


def fetch(url):
    return subprocess.check_output([
        "curl", "--fail", "--silent", "--show-error", "--location",
        "--proto", "=https", "--retry", "3", "--max-time", "25",
        "--max-filesize", "4000000", "--user-agent",
        "CipherLaw-Profile/1.0 (+https://github.com/CipherLaw/CipherLaw)", url
    ])


def checked_url(url, *, article=False):
    parsed = urlsplit(url)
    if (parsed.scheme != "https" or not parsed.hostname or "@" in parsed.netloc
            or (article and not url.startswith(SITE + "research/"))):
        raise ValueError("Unexpected link in profile data")
    return quote(url, safe=":/?&=+#%.,_-~")


def plain(text):
    # Keep feed text literal in GitHub Markdown, including any brackets or HTML.
    clean = " ".join(text.split())
    if not clean:
        raise ValueError("Missing profile text")
    return re.sub(r"([\\\[\]_*~\x60|])", r"\\\1", escape(clean, quote=False)).replace("@", "&#64;")


def label(d):
    return f"{d:%b} {d.day}, {d.year}"


def research(xml, now):
    posts = {}
    for item in ET.fromstring(xml).findall("./channel/item"):
        stamp = parsedate_to_datetime(item.findtext("pubDate"))
        if stamp > now:
            continue
        link = checked_url(item.findtext("link"), article=True)
        posts.setdefault(link, (stamp, plain(item.findtext("title"))))
    if len(posts) < 3:
        raise ValueError("Incomplete research feed")
    newest = sorted(posts.items(), key=lambda pair: pair[1][0], reverse=True)[:3]
    return "\n".join(f"- [{title}]({link}) &nbsp; <sub>{label(stamp.astimezone(EASTERN))}</sub>"
                     for link, (stamp, title) in newest)


class Calendar(HTMLParser):
    """The homepage embeds the tracker's data for its own interactive calendar."""
    def __init__(self):
        super().__init__()
        self.events = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if "data-transition" in attrs and "data-events" in attrs:
            self.events = json.loads(attrs["data-events"])


def deadlines(page):
    parser = Calendar()
    parser.feed(page.decode())
    rows = []
    for event in parser.events:
        if event["kind"] != "deadline":
            continue
        if not re.fullmatch("[a-z0-9-]+", event["id"]):
            raise ValueError("Invalid milestone anchor")
        rows.append({**event, "day": date.fromisoformat(event["date"])})
    if len(rows) < 4:
        raise ValueError("Incomplete transition calendar")
    return sorted(rows, key=lambda row: (row["day"], row["status"] != "binding"))


# Only concise chart captions are editorial. Dates, detailed text and links
# always come from the site. New IDs fall back to their published status.
CAPTIONS = {
    "cnsa-new-acquisitions": ("NSS acquisitions", "CNSA 2.0", "teal"),
    "niap-cnsa-1-evaluation": ("NIAP evaluation", "CNSA 1.0", "blue"),
    "cbom-elements": ("CBOM guidance", "CISA & NIST", "violet"),
    "niap-cnsa-1-listing": ("NIAP listings", "CNSA 1.0", "blue"),
    "niap-cnsa-2-evaluation": ("NIAP evaluation", "CNSA 2.0", "blue"),
    "niap-cnsa-2-listing": ("NIAP listings", "CNSA 2.0", "blue"),
    "tls13-support": ("TLS 1.3 support", "Federal agencies", "violet"),
    "eo-key-establishment": ("Key establishment", "Federal agencies", "violet"),
    "nist-deprecated": ("Deprecation", "NIST", "teal"),
    "eo-signatures": ("Signatures", "Federal agencies", "violet"),
    "nist-disallowed": ("Disallowance", "NIST", "teal"),
}
STATUS = {"binding": "Requirement", "government": "Agency action", "advisory": "Advisory",
          "standards": "Standards", "rulemaking": "Rulemaking", "expected": "Forecast"}


def milestones(rows, today):
    # Forecasts have a sort date but no exact deadline. Keep them off the axis.
    distinct = {}
    for row in rows:
        if not row.get("approximate"):
            distinct.setdefault(row["day"], row)
    past = [row for day, row in distinct.items() if day <= today]
    future = [row for day, row in distinct.items() if day > today]
    recent = past and (today - past[-1]["day"]).days <= 10
    keep = min(len(past), max(4 - len(future), 1 if recent else 0))
    selected = (past[-keep:] if keep else []) + future[:4 - keep]
    if len(selected) < 4:
        raise ValueError("Too few milestones for the chart")
    return selected


def summary(rows, today):
    for row in rows:
        if date.fromisoformat(row.get("through") or row["date"]) <= today:
            continue
        source = row["source"]
        prefix = "Forecast" if row.get("approximate") else "Up next"
        if row.get("calculated"):
            prefix += " · calculated target"
        return (f'**{prefix} · [{plain(row["display"])}]({TRACKER}#{row["id"]})** — '
                f'{plain(row["text"])} [{plain(source["title"])}]({checked_url(source["url"])})')
    return "No later milestones are currently listed in the tracker."


def positions(days, today):
    # Reserve room for adjacent labels even if deadlines are a day apart.
    gaps = [(b - a).days for a, b in zip(days, days[1:])]
    xs = [94]
    for gap in gaps:
        xs.append(xs[-1] + 150 + round(210 * gap / sum(gaps)))
    if today <= days[0]:
        gold = max(24, xs[0] - round((days[0] - today).days * 1.8))
    elif today >= days[-1]:
        gold = min(816, xs[-1] + round((today - days[-1]).days * 1.8))
    else:
        i = next(i for i in range(3) if today < days[i+1])
        gold = xs[i] + round((xs[i+1] - xs[i]) * (today - days[i]).days / gaps[i])
    return xs, gold


def chart(selected, today, dark, compact):
    if dark:
        bg, fg, muted, rule, gold = "#151b23", "#f0f6fc", "#acb5bf", "#586775", "#ffca60"
        colors = dict(teal="#68d7cc", violet="#c6a0ff", blue="#73afff")
    else:
        bg, fg, muted, rule, gold = "#f6f8fa", "#1f2328", "#59636e", "#98a9b5", "#905700"
        colors = dict(teal="#086660", violet="#7046b3", blue="#0969da")
    w, h = (358, 214) if compact else (840, 146)
    svg = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" font-family="Arial, Helvetica, sans-serif">',
           f'<title>Selected post-quantum milestones as of {label(today)}</title>',
           f'<rect width="{w}" height="{h}" rx="6" fill="{bg}"/>']

    def text(x, y, value, color, size=15, bold=False, align="middle"):
        weight = 600 if bold else 400
        svg.append(f'<text x="{x}" y="{y}" fill="{color}" font-size="{size}" font-weight="{weight}" text-anchor="{align}">{escape(value)}</text>')

    days = [r["day"] for r in selected]
    xs, marker = positions(days, today)
    if compact:
        svg.append(f'<path d="M20 41V192" stroke="{rule}" stroke-width="1.5"/>')
        text(14, 25, "As of " + label(today), gold, 14, True, "start")
        mx, my = 20, 41 + 41 * sum(d <= today for d in days)
    else:
        svg.append(f'<path d="M26 57H814" stroke="{rule}" stroke-width="1.5"/>')
        text(max(92, min(748, marker)), 23, "As of " + label(today), gold, 15, True)
        text(28 if marker > 520 else 812, 23, "Selected milestones", muted, 14, False,
             "start" if marker > 520 else "end")
        svg.append(f'<path d="M{marker} 37V57" stroke="{gold}" stroke-width="2"/>')
        mx, my = marker, 37
    svg.append(f'<path d="M{mx} {my-6}l6 6 -6 6 -6 -6z" fill="{gold}"/>')
    for i, row in enumerate(selected):
        fallback = (STATUS.get(row["status"], "Milestone"), "See tracker", "teal")
        name, detail, key = CAPTIONS.get(row["id"], fallback)
        color = colors[key]
        x, y = (20, 61 + 41*i) if compact else (xs[i], 57)
        svg.append(f'<circle cx="{x}" cy="{y}" r="6.5" fill="{color}" stroke="{bg}" stroke-width="2"/>')
        if compact:
            text(38, y+5, row["display"], color, 14, True, "start")
            text(165, y-2, name, fg, 15, False, "start")
            text(165, y+15, detail, muted, 13, False, "start")
        else:
            text(x, 86, row["display"], color, 15, True)
            text(x, 108, name, fg, 16)
            text(x, 128, detail, muted, 14)
    return "\n".join(svg + ["</svg>", ""])


def timeline(rows, today):
    selected = milestones(rows, today)
    assets = {}
    lines = [f'<a href="{TRACKER}">', '  <picture>']
    for dark, compact in [(True, True), (False, True), (True, False), (False, False)]:
        name = "transition-" + ("dark" if dark else "light") + ("-mobile" if compact else "") + ".svg"
        image = chart(selected, today, dark, compact)
        ET.fromstring(image)
        assets[name] = image
        url = RAW + name + "?v=" + sha256(image.encode()).hexdigest()[:12]
        media = []
        if compact:
            media.append("(max-width: 620px)")
        if dark:
            media.append("(prefers-color-scheme: dark)")
        if media:
            lines.append(f'    <source media="{" and ".join(media)}" srcset="{url}">')
        else:
            alt = "Selected milestones as of " + label(today) + ". " + " ".join(
                row["display"] + " — " + CAPTIONS.get(row["id"], ("See tracker",))[0] + "."
                for row in selected)
            lines.append(f'    <img src="{url}" alt="{escape(alt)}" width="100%">')
    lines.extend(["  </picture>", "</a>", "", summary(rows, today)])
    return "\n".join(lines), assets


def replace_section(readme, name, content):
    start, end = (f"<!-- {name}:{edge} -->" for edge in ["start", "end"])
    if readme.count(start) != 1 or readme.count(end) != 1 or readme.index(start) > readme.index(end):
        raise ValueError(f"Check README markers for {name}")
    return readme.split(start)[0] + start + "\n\n" + content + "\n\n" + end + readme.split(end)[1]


def main():
    now = datetime.now(EASTERN)
    readme = ROOT / "README.md"
    document = readme.read_text(encoding="utf-8")
    # Validate both sources and all images before changing the last good snapshot.
    posts = research(fetch(SITE + "research/rss.xml"), now)
    block, assets = timeline(deadlines(fetch(SITE)), now.date())
    document = replace_section(document, "research", posts)
    document = replace_section(document, "timeline", block)
    for filename, image in assets.items():
        (ROOT / "assets" / filename).write_text(image, encoding="utf-8")
    readme.write_text(document, encoding="utf-8")


if __name__ == "__main__":
    main()
