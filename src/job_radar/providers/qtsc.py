from __future__ import annotations

import re
import time
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

from job_radar.http import FetchError, MAX_BOARD_RESPONSE_BYTES, request_text
from job_radar.models import Board, Job
from job_radar.providers.common import optional_text, plain_text

HOSTS = {"www.qtsc.com.vn"}
LIST_URL = "https://www.qtsc.com.vn/tin-tuyen-dung"
DEFAULT_MAX_DETAILS = 15
ICT = timezone(timedelta(hours=7))

_COMPANY_RE = re.compile(r"^(.+?)\s+tuyển(?:\s+dụng)?\b", re.IGNORECASE)


class _QTSCListParser(HTMLParser):
    """Extract news-item cards (link, title, DD/MM/YYYY date) from QTSC listing HTML."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._in_card = False
        self._card_depth = 0
        self._in_time = False
        self._time_parts: list[str] = []
        self._in_anchor = False
        self._anchor_href: str | None = None
        self._anchor_parts: list[str] = []
        self._card_href: str | None = None
        self._card_title: str | None = None
        self._card_date: str | None = None
        self.cards: list[dict[str, str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        classes = (attr_map.get("class") or "").split()
        if not self._in_card and tag == "div" and "news-item" in classes:
            self._in_card = True
            self._card_depth = 1
            self._card_href = None
            self._card_title = None
            self._card_date = None
            return
        if not self._in_card:
            return
        if tag == "div":
            self._card_depth += 1
        elif tag == "time":
            self._in_time = True
            self._time_parts = []
        elif tag == "a":
            self._in_anchor = True
            self._anchor_href = attr_map.get("href")
            self._anchor_parts = []

    def handle_endtag(self, tag: str) -> None:
        if not self._in_card:
            return
        if tag == "time" and self._in_time:
            self._in_time = False
            date_str = "".join(self._time_parts).strip()
            if date_str:
                self._card_date = date_str
        elif tag == "a" and self._in_anchor:
            self._in_anchor = False
            title = re.sub(r"\s+", " ", " ".join(self._anchor_parts)).strip()
            if self._anchor_href and "tin-tuc/" in self._anchor_href:
                self._card_href = self._anchor_href
                if title:
                    self._card_title = title
            self._anchor_href = None
        elif tag == "div":
            self._card_depth -= 1
            if self._card_depth <= 0:
                self._in_card = False
                if self._card_href and self._card_title:
                    self.cards.append(
                        {
                            "href": self._card_href,
                            "title": self._card_title,
                            "date": self._card_date or "",
                        }
                    )

    def handle_data(self, data: str) -> None:
        if not self._in_card:
            return
        if self._in_time:
            self._time_parts.append(data)
        if self._in_anchor and data.strip():
            self._anchor_parts.append(data.strip())


class _VSContentParser(HTMLParser):
    """Extract text inside <div class="vs-content ..."> respecting nested divs."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._capturing = False
        self._depth = 0
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        classes = (attr_map.get("class") or "").split()
        if not self._capturing:
            if tag == "div" and "vs-content" in classes:
                self._capturing = True
                self._depth = 1
        elif tag == "div":
            self._depth += 1

    def handle_endtag(self, tag: str) -> None:
        if self._capturing and tag == "div":
            self._depth -= 1
            if self._depth <= 0:
                self._capturing = False

    def handle_data(self, data: str) -> None:
        if self._capturing:
            cleaned = data.replace("\xa0", " ").strip()
            if cleaned:
                self.parts.append(cleaned)


def _normalize_article_url(href: str) -> str | None:
    absolute = urljoin(LIST_URL, href.strip())
    parsed = urlsplit(absolute)
    if parsed.scheme != "https" or parsed.hostname not in HOSTS or "/tin-tuc/" not in parsed.path:
        return None
    return f"https://{parsed.hostname}{parsed.path}"


def _parse_vn_date(date_str: str) -> datetime | None:
    text = optional_text(date_str)
    if not text:
        return None
    try:
        return datetime.strptime(text, "%d/%m/%Y").replace(tzinfo=ICT)
    except ValueError:
        return None


def _extract_company(title: str, fallback: str) -> str:
    match = _COMPANY_RE.match(title)
    if match:
        candidate = match.group(1).strip(" -–:")
        if 2 <= len(candidate) <= 60:
            return candidate
    return fallback


def extract_articles(list_html: str) -> list[dict[str, object]]:
    """Extract deduplicated QTSC recruitment articles sorted newest-first."""
    if "<" not in list_html:
        raise ValueError("QTSC recruitment page is not valid HTML")
    parser = _QTSCListParser()
    parser.feed(list_html)
    seen: set[str] = set()
    articles: list[dict[str, object]] = []
    for idx, card in enumerate(parser.cards):
        url = _normalize_article_url(card["href"])
        if not url or url in seen:
            continue
        seen.add(url)
        articles.append(
            {
                "url": url,
                "title": card["title"],
                "posted_at": _parse_vn_date(card["date"]),
                "order": idx,
            }
        )
    articles.sort(
        key=lambda item: (
            item["posted_at"] is None,
            -(item["posted_at"].timestamp() if isinstance(item["posted_at"], datetime) else 0.0),
            int(item["order"]),  # type: ignore[arg-type]
        )
    )
    return articles


def _parse_detail_description(detail_html: str) -> str:
    parser = _VSContentParser()
    parser.feed(detail_html)
    text = re.sub(r"\s+", " ", " ".join(parser.parts)).strip()
    if text:
        return text
    meta_desc = re.search(
        r'<meta\b[^>]*name=["\']description["\'][^>]*content=["\']([^"\']*)["\']',
        detail_html,
        re.IGNORECASE | re.DOTALL,
    )
    return plain_text(meta_desc.group(1)) if meta_desc else ""


def parse_jobs(
    list_html: str,
    board: Board,
    detail_pages: dict[str, str] | None = None,
) -> list[Job]:
    """Parse QTSC recruitment listing HTML and optional detail HTMLs into Job objects."""
    articles = extract_articles(list_html)
    details = detail_pages or {}
    jobs: list[Job] = []
    for entry in articles:
        job_url = str(entry["url"])
        title = str(entry["title"])
        slug = urlsplit(job_url).path.rstrip("/").rsplit("/", 1)[-1] or job_url
        posted_at = entry["posted_at"] if isinstance(entry["posted_at"], datetime) else None
        detail_html = details.get(job_url)
        description = _parse_detail_description(detail_html) if detail_html else ""
        jobs.append(
            Job(
                provider="qtsc",
                board_slug=board.slug,
                source_id=slug,
                company=_extract_company(title, board.company),
                title=title,
                location="Ho Chi Minh City (QTSC)",
                job_url=job_url,
                apply_url=job_url,
                posted_at=posted_at,
                description=description,
                provenance={"provider": "qtsc", "board_slug": board.slug},
            )
        )
    return jobs


def fetch(
    board: Board,
    *,
    sleep: Callable[[float], None] = time.sleep,
) -> list[Job]:
    """Fetch QTSC recruitment posts and up to 15 newest detail pages."""
    options = board.options if isinstance(board.options, dict) else {}
    max_details = max(0, min(15, int(options.get("max_details", DEFAULT_MAX_DETAILS))))
    list_html = request_text(LIST_URL, HOSTS, max_bytes=MAX_BOARD_RESPONSE_BYTES)
    articles = extract_articles(list_html)

    detail_pages: dict[str, str] = {}
    for idx, entry in enumerate(articles[:max_details]):
        if idx > 0:
            sleep(0.25)
        url = str(entry["url"])
        try:
            detail_pages[url] = request_text(url, HOSTS, max_bytes=MAX_BOARD_RESPONSE_BYTES)
        except FetchError:
            continue

    return parse_jobs(list_html, board, detail_pages=detail_pages)
