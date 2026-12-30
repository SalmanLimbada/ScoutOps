"""Fetch recent NBA player news blurbs from a public RSS feed."""

from __future__ import annotations

import urllib.request
import xml.etree.ElementTree as ET
from html import unescape
import re

DEFAULT_RSS_URL = "https://www.rotoballer.com/category/nba/feed"
_TAG_RE = re.compile(r"<[^>]+>")


def _clean(text: str | None) -> str:
    """Strip HTML tags and normalize whitespace."""
    if not text:
        return ""
    return " ".join(_TAG_RE.sub(" ", unescape(text)).split())


def load_news(url: str = DEFAULT_RSS_URL, limit: int = 25) -> list[dict[str, str]]:
    """Return clean NBA news dicts: title, summary, published, source, url."""
    req = urllib.request.Request(url, headers={"User-Agent": "ScoutOps/1.0"})
    with urllib.request.urlopen(req, timeout=10) as resp:
        xml_bytes = resp.read()

    root = ET.fromstring(xml_bytes)
    items: list[dict[str, str]] = []
    for node in root.findall(".//item")[:limit]:
        items.append(
            {
                "title": _clean(node.findtext("title")),
                "summary": _clean(node.findtext("description")),
                "published": _clean(node.findtext("pubDate")),
                "source": "RotoBaller NBA",
                "url": _clean(node.findtext("link")),
            }
        )
    return items


if __name__ == "__main__":
    articles = load_news(limit=5)
    print(f"Loaded {len(articles)} NBA news articles:")
    for i, a in enumerate(articles, 1):
        print(f"{i}. {a['title']} ({a['published']})")
