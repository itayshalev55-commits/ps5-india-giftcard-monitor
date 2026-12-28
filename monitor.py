#!/usr/bin/env python3
"""Monitor public community feeds for Amazon India PlayStation/PS5 gift card restocks.

Polls Reddit Atom feeds, Arctic Shift public Reddit archive API, and Google News RSS.
When a fresh restock report for Amazon India is detected, opens a GitHub Issue
(deduplicated by post ID) so the repository owner receives an automatic notification.
"""

from __future__ import annotations

import argparse
import email.utils
import html
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

USER_AGENT = "ps5-india-giftcard-monitor/1.0 (+https://github.com/itayshalev55-commits/ps5-india-giftcard-monitor)"
HTTP_TIMEOUT_SECONDS = 20
DEFAULT_LOOKBACK_HOURS = 6
ISRAEL_TZ = ZoneInfo("Asia/Jerusalem")

REDDIT_RSS_FEEDS = [
    ("r/ps5india (RSS)", "https://www.reddit.com/r/ps5india/new/.rss?limit=25"),
    ("r/IndianGaming (RSS)", "https://www.reddit.com/r/IndianGaming/new/.rss?limit=25"),
]

ARCTIC_SHIFT_FEEDS = [
    (
        "r/ps5india (Arctic Shift)",
        "https://arctic-shift.photon-reddit.com/api/posts/search?subreddit=ps5india&limit=25&sort=desc",
    ),
    (
        "r/IndianGaming (Arctic Shift)",
        "https://arctic-shift.photon-reddit.com/api/posts/search?subreddit=IndianGaming&limit=25&sort=desc",
    ),
]

GOOGLE_NEWS_RSS_FEEDS = [
    (
        "Google News IN",
        "https://news.google.com/rss/search?q="
        + urllib.parse.quote('"PlayStation" "gift card" "Amazon" India when:1d')
        + "&hl=en-IN&gl=IN&ceid=IN:en",
    ),
]

PS_PATTERN = re.compile(
    r"\b(?:playstation|ps\s*5|ps5|psn|ps\s*store|ps\s*gift|ps\s*wallet|ps\s*voucher|sony\s*ps)\b",
    re.IGNORECASE,
)

GIFT_CARD_PATTERN = re.compile(
    r"\b(?:gift\s*cards?|giftcards?|e-?gift|vouchers?|wallet\s*top[\s-]*ups?|top[\s-]*ups?|psn\s*cards?|ps\s*cards?|ps\s*gift|psn\s*gift)\b",
    re.IGNORECASE,
)

AMAZON_PATTERN = re.compile(r"\bamazon(?:\.in)?\b", re.IGNORECASE)

OTHER_AMAZON_REGION_PATTERN = re.compile(
    r"\bamazon\s*(?:us|usa|uk|eu|de|ca|au|jp)\b|\bamazon\.com\b",
    re.IGNORECASE,
)

POSITIVE_STOCK_PATTERN = re.compile(
    r"\b(?:"
    r"back\s+in\s+stock|"
    r"in\s+stock|"
    r"restock(?:ed|s)?|"
    r"available(?:\s+(?:now|again|on|at|in))?|"
    r"(?:is|are|now|went)\s+live|"
    r"live\s+on\s+amazon|"
    r"grab\s+(?:it|them|as\s+soon|now|fast|quick)|"
    r"get\s+it\s+before|"
    r"finally\s+back|"
    r"back\s+on\s+amazon"
    r")\b",
    re.IGNORECASE,
)

STRONG_POSITIVE_PATTERN = re.compile(
    r"\b(?:back\s+in\s+stock|in\s+stock|available\s+(?:now|on\s+amazon|at\s+amazon|in\s+amazon)|get\s+it\s+before|finally\s+back|restocked|live\s+on\s+amazon)\b",
    re.IGNORECASE,
)

QUESTION_START_PATTERN = re.compile(
    r"^(?:is|are|when|anyone|has\s+anyone|did|does|do|can|could|will|how)\b",
    re.IGNORECASE,
)

NEGATIVE_EXCLUSION_PATTERN = re.compile(
    r"\b(?:"
    r"out\s+of\s+stock|"
    r"not\s+available|"
    r"no\s+longer\s+available|"
    r"currently\s+unavailable|"
    r"unavailable|"
    r"no\s+stock|"
    r"shortage|"
    r"nowhere\s+to\s+be\s+found|"
    r"can(?:'|’)?t\s+find|"
    r"cannot\s+find|"
    r"unable\s+to\s+buy|"
    r"why\s+(?:are|is)\b|"
    r"what\s+happened|"
    r"where\s+(?:to|can\s+i)\s+buy|"
    r"where\s+can\s+i\s+get|"
    r"any\s+(?:websites?|sites?|places?)\s+where|"
    r"scam(?:med|mer|s)?|"
    r"don(?:'|’)?t\s+buy|"
    r"didn(?:'|’)?t\s+receive|"
    r"still\s+didn(?:'|’)?t|"
    r"amazon\s+pay\s+balance|"
    r"using\s+amazon\s+gift\s+card"
    r")\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class FeedItem:
    post_id: str
    title: str
    url: str
    source: str
    published_at: datetime
    snippet: str = ""


def strip_html(text: str) -> str:
    cleaned = re.sub(r"<[^>]+>", " ", text or "")
    cleaned = html.unescape(cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def is_restock_alert(title: str, body: str = "") -> bool:
    """Return True if a post looks like a genuine Amazon India PS gift card restock alert."""
    title_clean = strip_html(title)
    body_clean = strip_html(body)[:800]
    combined = f"{title_clean} {body_clean}".strip()

    if not title_clean:
        return False

    # Pure questions ("Are PS gift cards available on Amazon?") are not restock alerts.
    if title_clean.rstrip().endswith("?") or QUESTION_START_PATTERN.search(title_clean):
        return False

    if not PS_PATTERN.search(combined):
        return False
    if not GIFT_CARD_PATTERN.search(combined):
        return False
    if not AMAZON_PATTERN.search(combined):
        return False

    # Ignore posts clearly about Amazon US/UK/etc. unless Amazon.in / India is also explicitly mentioned.
    if OTHER_AMAZON_REGION_PATTERN.search(combined) and "amazon.in" not in combined.lower():
        return False

    # Reject complaints, questions about shortage, scam warnings, etc. in the title.
    if NEGATIVE_EXCLUSION_PATTERN.search(title_clean):
        return False

    # Require a positive availability signal, prioritizing the title or strong confirmation in body.
    has_positive_title = bool(POSITIVE_STOCK_PATTERN.search(title_clean))
    has_strong_body = bool(STRONG_POSITIVE_PATTERN.search(body_clean)) and not bool(
        NEGATIVE_EXCLUSION_PATTERN.search(body_clean)
    )
    if not (has_positive_title or has_strong_body):
        return False

    return True


def http_get_text(url: str, extra_headers: dict[str, str] | None = None) -> str:
    headers = {"User-Agent": USER_AGENT, "Accept": "*/*"}
    if extra_headers:
        headers.update(extra_headers)
    req = urllib.request.Request(url, headers=headers, method="GET")
    with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT_SECONDS) as resp:
        return resp.read().decode("utf-8", errors="replace")


def parse_iso_datetime(value: str) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def parse_rfc2822_datetime(value: str) -> datetime | None:
    if not value:
        return None
    try:
        dt = email.utils.parsedate_to_datetime(value)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def fetch_reddit_rss(source_name: str, url: str) -> list[FeedItem]:
    xml_text = http_get_text(url, {"Accept": "application/atom+xml, application/xml, text/xml"})
    root = ET.fromstring(xml_text)
    ns = {"atom": "http://www.w3.org/2005/Atom"}
    items: list[FeedItem] = []

    for entry in root.findall("atom:entry", ns):
        entry_id = (entry.findtext("atom:id", "", ns) or "").strip()
        title = (entry.findtext("atom:title", "", ns) or "").strip()
        link_el = entry.find("atom:link", ns)
        link = link_el.attrib.get("href", "").strip() if link_el is not None else ""
        published_raw = (
            entry.findtext("atom:published", "", ns)
            or entry.findtext("atom:updated", "", ns)
            or ""
        ).strip()
        published_at = parse_iso_datetime(published_raw) or datetime.now(timezone.utc)
        content = (entry.findtext("atom:content", "", ns) or "").strip()

        # Normalize Reddit ID (e.g. t3_abc123 -> reddit:abc123) so RSS and Arctic Shift share IDs.
        short_id = entry_id.removeprefix("t3_")
        match = re.search(r"/comments/([a-z0-9]+)/", link, re.IGNORECASE)
        if match:
            short_id = match.group(1).lower()
        post_id = f"reddit:{short_id}" if short_id else f"url:{link}"

        if title and link:
            items.append(
                FeedItem(
                    post_id=post_id,
                    title=title,
                    url=link,
                    source=source_name,
                    published_at=published_at,
                    snippet=strip_html(content)[:350],
                )
            )
    return items


def fetch_arctic_shift(source_name: str, url: str) -> list[FeedItem]:
    raw = http_get_text(url, {"Accept": "application/json"})
    payload = json.loads(raw)
    rows = payload.get("data", []) if isinstance(payload, dict) else []
    items: list[FeedItem] = []

    for row in rows:
        if not isinstance(row, dict):
            continue
        rid = str(row.get("id") or "").strip().lower()
        title = str(row.get("title") or "").strip()
        selftext = str(row.get("selftext") or "").strip()
        permalink = str(row.get("permalink") or "").strip()
        created_utc = row.get("created_utc")
        if not title or not rid:
            continue
        link = (
            f"https://www.reddit.com{permalink}"
            if permalink.startswith("/")
            else f"https://www.reddit.com/comments/{rid}/"
        )
        if isinstance(created_utc, (int, float)):
            published_at = datetime.fromtimestamp(created_utc, tz=timezone.utc)
        else:
            published_at = datetime.now(timezone.utc)

        items.append(
            FeedItem(
                post_id=f"reddit:{rid}",
                title=title,
                url=link,
                source=source_name,
                published_at=published_at,
                snippet=strip_html(selftext)[:350],
            )
        )
    return items


def fetch_google_news_rss(source_name: str, url: str) -> list[FeedItem]:
    xml_text = http_get_text(url, {"Accept": "application/rss+xml, application/xml, text/xml"})
    root = ET.fromstring(xml_text)
    items: list[FeedItem] = []

    for item in root.findall("./channel/item"):
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        guid = (item.findtext("guid") or link).strip()
        pub_raw = (item.findtext("pubDate") or "").strip()
        desc = (item.findtext("description") or "").strip()
        published_at = parse_rfc2822_datetime(pub_raw) or datetime.now(timezone.utc)
        if title and link:
            items.append(
                FeedItem(
                    post_id=f"gnews:{guid[:120]}",
                    title=title,
                    url=link,
                    source=source_name,
                    published_at=published_at,
                    snippet=strip_html(desc)[:350],
                )
            )
    return items


def collect_items() -> tuple[list[FeedItem], int, int]:
    """Fetch items from all sources; return deduplicated items plus (sources_ok, sources_failed)."""
    seen: dict[str, FeedItem] = {}
    sources_ok = 0
    sources_failed = 0

    fetchers = [
        *[(name, url, fetch_reddit_rss) for name, url in REDDIT_RSS_FEEDS],
        *[(name, url, fetch_arctic_shift) for name, url in ARCTIC_SHIFT_FEEDS],
        *[(name, url, fetch_google_news_rss) for name, url in GOOGLE_NEWS_RSS_FEEDS],
    ]

    for name, url, fn in fetchers:
        try:
            fetched = fn(name, url)
            sources_ok += 1
            print(f"[OK] {name}: fetched {len(fetched)} items")
            for item in fetched:
                if item.post_id not in seen:
                    seen[item.post_id] = item
        except Exception as exc:  # noqa: BLE001 - continue if one source rate-limits
            sources_failed += 1
            print(f"[WARN] {name} failed: {exc}", file=sys.stderr)

    return list(seen.values()), sources_ok, sources_failed


def github_api_request(
    method: str, path: str, token: str, body: dict | None = None
) -> dict | list:
    url = f"https://api.github.com{path}"
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": USER_AGENT,
    }
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT_SECONDS) as resp:
        raw = resp.read().decode("utf-8")
        return json.loads(raw) if raw else {}


def fetch_already_alerted_ids(repo: str, token: str) -> set[str]:
    alerted: set[str] = set()
    issues = github_api_request(
        "GET",
        f"/repos/{repo}/issues?state=all&labels=restock-alert&per_page=100",
        token,
    )
    if not isinstance(issues, list):
        return alerted
    for issue in issues:
        body = str(issue.get("body") or "")
        for match in re.findall(r"<!--\s*post_id:\s*([^\s]+)\s*-->", body):
            alerted.add(match.strip())
    return alerted


def ensure_alert_label(repo: str, token: str) -> None:
    try:
        github_api_request(
            "POST",
            f"/repos/{repo}/labels",
            token,
            {
                "name": "restock-alert",
                "color": "d93f0b",
                "description": "Automatic PlayStation India Amazon gift card restock alert",
            },
        )
    except urllib.error.HTTPError as exc:
        if exc.code != 422:  # 422 = label already exists
            raise


def open_alert_issue(repo: str, token: str, assignee: str, item: FeedItem) -> str:
    il_time = item.published_at.astimezone(ISRAEL_TZ).strftime("%Y-%m-%d %H:%M (%Z)")
    utc_time = item.published_at.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    mention = f"@{assignee} " if assignee else ""

    title = f"🚨 מלאי גיפט קארד PS5 באמזון הודו: {item.title[:120]}"
    body_lines = [
        f"{mention}נמצא דיווח חדש על חזרה למלאי של גיפט קארד ל-PlayStation באמזון הודו!",
        "",
        f"- **כותרת הדיווח:** {item.title}",
        f"- **מקור:** {item.source}",
        f"- **זמן פרסום:** {il_time} (`{utc_time}`)",
        f"- **קישור לדיווח:** {item.url}",
    ]
    if item.snippet:
        body_lines.extend(["", f"> {item.snippet}"])

    body_lines.extend(
        [
            "",
            "### קישורים מהירים לבדיקה באמזון הודו",
            "- [Rs. 1,000 PlayStation Store Gift Card (Amazon.in)](https://www.amazon.in/dp/B07K6RYVHR)",
            "- [Rs. 1,200 PlayStation Store Gift Card (Amazon.in)](https://www.amazon.in/dp/B0B3D62Q66)",
            "- [חיפוש כל כרטיסי PlayStation Gift Card באמזון הודו](https://www.amazon.in/s?k=Sony+PlayStation+Store+Gift+Card)",
            "",
            f"<!-- post_id: {item.post_id} -->",
        ]
    )

    payload: dict = {
        "title": title,
        "body": "\n".join(body_lines),
        "labels": ["restock-alert"],
    }
    if assignee:
        payload["assignees"] = [assignee]

    created = github_api_request("POST", f"/repos/{repo}/issues", token, payload)
    return str(created.get("html_url", ""))


def main() -> int:
    parser = argparse.ArgumentParser(description="Monitor Amazon India PS5 gift card restock reports.")
    parser.add_argument("--dry-run", action="store_true", help="Do not create GitHub issues.")
    parser.add_argument(
        "--lookback-hours",
        type=float,
        default=float(os.environ.get("LOOKBACK_HOURS", DEFAULT_LOOKBACK_HOURS)),
        help="Only alert on posts published within this many hours.",
    )
    args = parser.parse_args()

    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(hours=args.lookback_hours)

    items, sources_ok, sources_failed = collect_items()
    print(
        f"Collected {len(items)} unique items ({sources_ok} sources OK, {sources_failed} failed). "
        f"Cutoff: {cutoff.isoformat()}"
    )
    if sources_ok == 0:
        print("ERROR: All feed sources failed.", file=sys.stderr)
        return 1

    matches = [
        item
        for item in items
        if item.published_at >= cutoff and is_restock_alert(item.title, item.snippet)
    ]
    print(f"Matched {len(matches)} fresh restock alert(s).")

    if not matches:
        return 0

    if args.dry_run:
        for item in matches:
            print(f"[DRY-RUN MATCH] ({item.source}) {item.title} -> {item.url}")
        return 0

    token = os.environ.get("GITHUB_TOKEN", "").strip()
    repo = os.environ.get("GITHUB_REPOSITORY", "").strip()
    assignee = os.environ.get("ALERT_ASSIGNEE", "").strip()
    if not token or not repo:
        print("ERROR: GITHUB_TOKEN and GITHUB_REPOSITORY must be set.", file=sys.stderr)
        return 1

    ensure_alert_label(repo, token)
    alerted_ids = fetch_already_alerted_ids(repo, token)

    created_count = 0
    for item in matches:
        if item.post_id in alerted_ids:
            print(f"[SKIP] Already alerted for {item.post_id}")
            continue
        issue_url = open_alert_issue(repo, token, assignee, item)
        print(f"[ALERT OPENED] {issue_url} ({item.title})")
        alerted_ids.add(item.post_id)
        created_count += 1

    print(f"Done. Opened {created_count} new alert issue(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
