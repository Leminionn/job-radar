from __future__ import annotations

import re
import time
from collections.abc import Callable
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

from job_radar.http import FetchError, MAX_BOARD_RESPONSE_BYTES, request_text
from job_radar.models import Board, Job
from job_radar.providers.common import optional_text, plain_text

HOSTS = {"netcompany.com"}
LIST_URL = "https://netcompany.com/careers/vacancies/"
DEFAULT_MAX_DETAILS = 15

_VN_LOCATIONS = ("ho-chi-minh", "ho chi minh", "vietnam")
_JOB_SLUG_RE = re.compile(r"/job/([^/?#]+)")
_H1_RE = re.compile(r"<h1\b[^>]*>(.*?)</h1>", re.IGNORECASE | re.DOTALL)
_APPLY_RE = re.compile(
    r'<a\b[^>]*\bhref=["\'](https://[^"\']*smartrecruiters\.com/[^"\']+)["\']',
    re.IGNORECASE,
)


class _VacancyListParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._in_anchor = False
        self._current_href: str | None = None
        self._current_parts: list[str] = []
        self._in_h6 = False
        self._h6_parts: list[str] = []
        self._in_city = False
        self._city_parts: list[str] = []
        self.links: list[dict[str, str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        if tag == "a":
            href = attr_map.get("href") or ""
            if "/job/" in href:
                self._in_anchor = True
                self._current_href = href
                self._current_parts = []
                self._h6_parts = []
                self._city_parts = []
        elif self._in_anchor and tag == "h6":
            self._in_h6 = True
        elif self._in_anchor and tag == "p" and "job-city" in (attr_map.get("class") or ""):
            self._in_city = True

    def handle_endtag(self, tag: str) -> None:
        if tag == "h6":
            self._in_h6 = False
        elif tag == "p":
            self._in_city = False
        elif tag == "a" and self._in_anchor:
            self._in_anchor = False
            href = self._current_href or ""
            full_text = re.sub(r"\s+", " ", " ".join(self._current_parts)).strip()
            title = re.sub(r"\s+", " ", " ".join(self._h6_parts)).strip() or full_text
            city = re.sub(r"\s+", " ", " ".join(self._city_parts)).strip()
            self.links.append({"href": href, "title": title, "city": city, "text": full_text})
            self._current_href = None

    def handle_data(self, data: str) -> None:
        if not self._in_anchor:
            return
        stripped = data.strip()
        if not stripped:
            return
        self._current_parts.append(stripped)
        if self._in_h6:
            self._h6_parts.append(stripped)
        if self._in_city:
            self._city_parts.append(stripped)


class _ContainerTextParser(HTMLParser):
    """Extract inner HTML text for the first element matching a target class or tag."""

    def __init__(self, target_class: str | None = None, target_tag: str | None = None) -> None:
        super().__init__(convert_charrefs=True)
        self.target_class = target_class
        self.target_tag = target_tag
        self._depth = 0
        self._capturing = False
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        if not self._capturing:
            classes = (attr_map.get("class") or "").split()
            matched_class = self.target_class and self.target_class in classes
            matched_tag = self.target_tag and tag == self.target_tag
            if matched_class or matched_tag:
                self._capturing = True
                self._depth = 1
        else:
            self._depth += 1

    def handle_endtag(self, tag: str) -> None:
        if self._capturing:
            self._depth -= 1
            if self._depth <= 0:
                self._capturing = False

    def handle_data(self, data: str) -> None:
        if self._capturing and data.strip():
            self.parts.append(data.strip())


def _normalize_job_url(href: str) -> str | None:
    absolute = urljoin(LIST_URL, href.strip())
    parsed = urlsplit(absolute)
    if parsed.scheme != "https" or parsed.hostname not in HOSTS or "/job/" not in parsed.path:
        return None
    return f"https://{parsed.hostname}{parsed.path}"


def extract_vietnam_links(list_html: str) -> list[dict[str, str]]:
    """Extract deduplicated Vietnam / Ho Chi Minh City vacancy links from Netcompany vacancies HTML."""
    if "<" not in list_html:
        raise ValueError("Netcompany vacancies response is not valid HTML")
    parser = _VacancyListParser()
    parser.feed(list_html)
    seen: set[str] = set()
    results: list[dict[str, str]] = []
    for entry in parser.links:
        combined = f"{entry['href']} {entry['city']} {entry['text']}".casefold()
        if not any(marker in combined for marker in _VN_LOCATIONS):
            continue
        norm_url = _normalize_job_url(entry["href"])
        if not norm_url or norm_url in seen:
            continue
        seen.add(norm_url)
        results.append(
            {
                "url": norm_url,
                "title": entry["title"],
                "city": entry["city"] or "Ho Chi Minh City",
            }
        )
    return results


def _parse_detail(detail_html: str) -> tuple[str | None, str | None, str]:
    h1_match = _H1_RE.search(detail_html)
    title = plain_text(h1_match.group(1)) if h1_match else None
    apply_match = _APPLY_RE.search(detail_html)
    apply_url = optional_text(apply_match.group(1)) if apply_match else None

    body_parser = _ContainerTextParser(target_class="max-w-75ch")
    body_parser.feed(detail_html)
    description = re.sub(r"\s+", " ", " ".join(body_parser.parts)).strip()
    if not description:
        main_parser = _ContainerTextParser(target_tag="main")
        main_parser.feed(detail_html)
        description = re.sub(r"\s+", " ", " ".join(main_parser.parts)).strip()
    return title or None, apply_url, description


def parse_jobs(
    list_html: str,
    board: Board,
    detail_pages: dict[str, str] | None = None,
) -> list[Job]:
    """Parse Netcompany vacancies HTML and optional detail page HTMLs into Job objects."""
    links = extract_vietnam_links(list_html)
    details = detail_pages or {}
    jobs: list[Job] = []
    for entry in links:
        job_url = entry["url"]
        slug_match = _JOB_SLUG_RE.search(job_url)
        source_id = slug_match.group(1) if slug_match else job_url
        title = optional_text(entry["title"]) or source_id
        apply_url = job_url
        description = f"Location: {entry['city']}, Vietnam"

        detail_html = details.get(job_url)
        if detail_html:
            det_title, det_apply, det_desc = _parse_detail(detail_html)
            if det_title:
                title = det_title
            if det_apply:
                apply_url = det_apply
            if det_desc:
                description = det_desc

        city = entry["city"]
        location = city if "vietnam" in city.casefold() else f"{city}, Vietnam"
        jobs.append(
            Job(
                provider="netcompany",
                board_slug=board.slug,
                source_id=source_id,
                company=board.company,
                title=title,
                location=location,
                job_url=job_url,
                apply_url=apply_url,
                description=description,
                provenance={"provider": "netcompany", "board_slug": board.slug},
            )
        )
    return jobs


def fetch(
    board: Board,
    *,
    sleep: Callable[[float], None] = time.sleep,
) -> list[Job]:
    """Fetch Netcompany Vietnam vacancies and up to 15 detail pages."""
    options = board.options if isinstance(board.options, dict) else {}
    max_details = max(0, min(15, int(options.get("max_details", DEFAULT_MAX_DETAILS))))
    list_html = request_text(LIST_URL, HOSTS, max_bytes=MAX_BOARD_RESPONSE_BYTES)
    links = extract_vietnam_links(list_html)

    detail_pages: dict[str, str] = {}
    for idx, entry in enumerate(links[:max_details]):
        if idx > 0:
            sleep(0.3)
        try:
            detail_pages[entry["url"]] = request_text(
                entry["url"], HOSTS, max_bytes=MAX_BOARD_RESPONSE_BYTES
            )
        except FetchError:
            continue

    return parse_jobs(list_html, board, detail_pages=detail_pages)
