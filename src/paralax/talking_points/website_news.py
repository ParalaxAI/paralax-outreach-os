"""A company website's own news / blog / press page: find it, then pull out dated posts.

1. ``news_links``: links on the homepage whose path or text says news, blog, press, media... (internal only).
2. ``parse_listing``: the listing page split into blocks (``<article>``, ``<li>``, and elements whose class
   says post / news / entry / item / card / blog). A block becomes a post when it has a link and a title;
   its date comes from ``<time datetime>``, a ``<time>`` text, or a date written in the block's text.
3. ``post_date``: for an undated item, the post page's ``article:published_time`` / ``datePublished`` /
   ``<time datetime>`` (fetched only within the configured budget).

Nothing here guesses a date: an item without one stays undated and is never a talking point.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

from paralax.adapters.capabilities.web_fetch import Page, extract_links
from paralax.domain.normalize import normalize_domain
from paralax.talking_points.dates import find_date

_BLOCK_CLASS = re.compile(r"\b(post|news|entry|item|card|article|blog|press|story)\b", re.I)
_HEADINGS = ("h1", "h2", "h3", "h4", "h5")
_VOID = {"br", "img", "hr", "input", "meta", "link", "source", "wbr", "area", "base", "col", "embed"}


@dataclass
class WebsitePost:
    url: str
    title: str
    published: date | None
    excerpt: str = ""
    listing_url: str = ""


def news_links(page: Page, words: list[str]) -> list[str]:
    """Internal links that look like the news / blog / press section, homepage order, deduplicated."""
    out: list[str] = []
    pat = re.compile(r"(?:^|[/\-_ ])(" + "|".join(re.escape(w.lower()) for w in words) + r")(?:$|[/\-_ .?#])")
    for ln in extract_links(page):
        if not ln.internal:
            continue
        path = urlsplit(ln.url).path.lower()
        text = (ln.text or "").lower().strip()
        if pat.search(path + "/") or pat.search(" " + text + " ") or text in words:
            clean = ln.url.split("#", 1)[0]
            if clean not in out and urlsplit(clean).path.strip("/"):
                out.append(clean)
    return out


class _Blocks(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.stack: list[dict] = []  # open blocks
        self.tags: list[str] = []  # open element names (to close blocks)
        self.done: list[dict] = []
        self._a: dict | None = None
        self._h: list[str] | None = None
        self._time: dict | None = None
        self._skip = 0

    def _new(self, tag: str) -> None:
        self.stack.append(
            {"tag": tag, "depth": len(self.tags), "links": [], "heads": [], "times": [], "text": []}
        )

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {k.lower(): (v or "") for k, v in attrs}
        if tag in ("script", "style", "noscript"):
            self._skip += 1
            return
        if tag in ("nav", "header", "footer"):
            a["_nav"] = "1"
        if tag not in _VOID:
            self.tags.append(tag if not a.get("_nav") else f"{tag}#nav")
        if tag in ("article", "li") or (
            tag in ("div", "section") and _BLOCK_CLASS.search(a.get("class", ""))
        ):
            if not any(t.endswith("#nav") for t in self.tags):
                self._new(tag)
        if not self.stack:
            return
        cur = self.stack[-1]
        if tag == "a" and a.get("href"):
            self._a = {"href": a["href"], "text": []}
        elif tag in _HEADINGS:
            self._h = []
        elif tag == "time":
            self._time = {"datetime": a.get("datetime", ""), "text": []}
            cur["times"].append(self._time)

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style", "noscript"):
            self._skip = max(0, self._skip - 1)
            return
        if self.stack:
            cur = self.stack[-1]
            if tag == "a" and self._a is not None:
                cur["links"].append((self._a["href"], " ".join("".join(self._a["text"]).split())))
                self._a = None
            elif tag in _HEADINGS and self._h is not None:
                cur["heads"].append(" ".join("".join(self._h).split()))
                self._h = None
            elif tag == "time":
                self._time = None
        # close the innermost open element with this name (and any unclosed children)
        for i in range(len(self.tags) - 1, -1, -1):
            if self.tags[i].split("#")[0] == tag:
                del self.tags[i:]
                break
        while self.stack and self.stack[-1]["depth"] > len(self.tags):
            self.done.append(self.stack.pop())

    def handle_data(self, data: str) -> None:
        if self._skip or not self.stack:
            return
        self.stack[-1]["text"].append(data)
        if self._a is not None:
            self._a["text"].append(data)
        if self._h is not None:
            self._h.append(data)
        if self._time is not None:
            self._time["text"].append(data)

    def close(self) -> None:
        super().close()
        while self.stack:
            self.done.append(self.stack.pop())


def parse_listing(page: Page) -> list[WebsitePost]:
    """Dated (and undated) posts on a listing page, in page order, one per post URL."""
    base = page.final_url or page.url
    host = normalize_domain(base)
    p = _Blocks()
    try:
        p.feed(page.html or "")
        p.close()
    except Exception:  # noqa: BLE001, S110 - malformed markup: keep what was parsed
        pass
    out: dict[str, WebsitePost] = {}
    # innermost blocks first (they are completed first); an outer block never overrides an inner post
    for b in p.done:
        links = []
        for href, text in b["links"]:
            if not href or href.startswith(("#", "javascript:", "mailto:", "tel:")):
                continue
            url = urljoin(base, href.strip()).split("#", 1)[0]
            if normalize_domain(url) != host or url.rstrip("/") == base.rstrip("/"):
                continue
            links.append((url, text))
        if not links:
            continue
        title = next((h for h in b["heads"] if h), "") or max((t for _, t in links), key=len, default="")
        if not title or len(title.split()) < 2:
            continue
        url = next((u for u, t in links if t and t == title), links[0][0])
        if url in out:
            continue
        published = None
        for t in b["times"]:
            published = find_date(t["datetime"]) or find_date(" ".join("".join(t["text"]).split()))
            if published:
                break
        text = " ".join("".join(b["text"]).split())
        if published is None:
            published = find_date(text)
        excerpt = text.replace(title, "", 1).strip()[:300]
        out[url] = WebsitePost(url=url, title=title, published=published, excerpt=excerpt, listing_url=base)
    # page order: sort by first appearance of the URL path in the HTML
    html = page.html or ""

    def pos(wp: WebsitePost) -> int:
        i = html.find(urlsplit(wp.url).path or wp.url)
        return i if i >= 0 else len(html)

    return sorted(out.values(), key=pos)


_META_DATE = re.compile(
    r"""<meta[^>]+(?:property|name|itemprop)=["'](?:article:published_time|datePublished|date|"""
    r"""pubdate|publish-date|og:published_time)["'][^>]*>""",
    re.I,
)
_CONTENT = re.compile(r"""content=["']([^"']+)["']""", re.I)
_TIME_DT = re.compile(r"""<time[^>]+datetime=["']([^"']+)["']""", re.I)
_LD = re.compile(r"""<script[^>]+application/ld\+json[^>]*>(.*?)</script>""", re.I | re.S)


def post_date(page: Page) -> date | None:
    """A post page's own published date (meta tags, JSON-LD ``datePublished``, then ``<time datetime>``)."""
    html = page.html or ""
    for m in _META_DATE.finditer(html):
        c = _CONTENT.search(m.group(0))
        if c and (d := find_date(c.group(1))):
            return d
    for m in _LD.finditer(html):
        try:
            data = json.loads(m.group(1).strip())
        except ValueError:
            continue
        for node in data if isinstance(data, list) else [data]:
            if isinstance(node, dict) and node.get("datePublished"):
                if d := find_date(str(node["datePublished"])):
                    return d
    m = _TIME_DT.search(html)
    return find_date(m.group(1)) if m else None
