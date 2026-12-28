"""Daily sync script for SAP BTP Integration Suite Hub (sap_updates.json)."""

from datetime import datetime, timezone
import html
import json
from pathlib import Path
import re
import urllib.request
import xml.etree.ElementTree as ET

RSS_FEEDS = [
    (
        "SAP Community (Integration Suite)",
        "https://community.sap.com/khhcw49343/rss/Category?category.id=technology-blog-sap&label.name=SAP+Integration+Suite",
        "community",
    ),
    (
        "Apache Camel Blog",
        "https://camel.apache.org/blog/index.xml",
        "community",
    ),
]

OUTPUT_PATH = Path(__file__).resolve().parent.parent / "sap_updates.json"


def clean_html(raw: str) -> str:
    text = re.sub(r"<[^>]+>", " ", raw or "")
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def categorize(title: str, source_name: str) -> tuple[str, str]:
    lower = title.lower()
    if "camel" in source_name.lower():
        return "Non-SAP", "community"
    if any(k in lower for k in ("mcp", "ai ", "joule", "agent", "cointegrate")):
        return "AI & MCP", "community"
    if any(k in lower for k in ("cpi", "cloud integration", "iflow", "adapter", "groovy")):
        return "CPI", "official"
    if any(k in lower for k in ("edge integration cell", "hybrid", "kubernetes")):
        return "Hybrid", "official"
    if any(k in lower for k in ("what's new", "release", "update", "highlights")):
        return "Release", "official"
    return "Blog", "community"


def fetch_feed(source_name: str, url: str) -> list[dict]:
    req = urllib.request.Request(url, headers={"User-Agent": "SAP-BTP-Hub/1.0"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        xml_bytes = resp.read()

    root = ET.fromstring(xml_bytes)
    items = []
    for item in root.findall(".//item")[:12]:
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        pub_date = (item.findtext("pubDate") or "").strip()
        desc = clean_html(item.findtext("description") or "")
        if not title or not link:
            continue
        cat, group = categorize(title, source_name)
        items.append(
            {
                "title": title,
                "category": cat,
                "group": group,
                "source": source_name,
                "date": pub_date[:16] if pub_date else "Recent",
                "summary": (desc[:200] + "...") if len(desc) > 200 else desc,
                "url": link,
            }
        )
    return items


def main() -> None:
    collected: list[dict] = []
    for source_name, url, _ in RSS_FEEDS:
        try:
            collected.extend(fetch_feed(source_name, url))
        except Exception as exc:
            print(f"Warning: failed to fetch {source_name}: {exc}")

    payload = {
        "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "count": len(collected),
        "items": collected,
    }
    OUTPUT_PATH.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Wrote {len(collected)} updates to {OUTPUT_PATH}")


if __name__ == "__main__":
    main()
