from __future__ import annotations

import re
import time
from collections.abc import Callable
from datetime import datetime, timedelta, timezone

from job_radar.http import MAX_BOARD_RESPONSE_BYTES, request_text
from job_radar.models import Board, Job
from job_radar.providers.common import plain_text

HOSTS = {"itviec.com"}
DEFAULT_QUERIES = ["java-intern", "java-fresher", "backend-fresher", "software-engineer-intern", "fresher"]

_CARD_SPLIT_RE = re.compile(r'class=["\']job-card[\s"\']')
_SLUG_RE = re.compile(r'data-search--job-selection-job-slug-value=["\']([^"\']+)["\']')
_TITLE_RE = re.compile(r"<h3[^>]*>\s*(.*?)\s*</h3>", re.DOTALL)
_COMPANY_RE = re.compile(r'class=["\']text-rich-grey["\'][^>]*>\s*(.*?)\s*</a>', re.DOTALL)
_TIME_RE = re.compile(r"Posted\s*(.*?)\s*</span>", re.DOTALL | re.I)
_REL_TIME_RE = re.compile(r"(\d+)\s+(second|minute|hour|day|week|month)s?\s+ago", re.I)


def _parse_relative_time(text: str, now: datetime | None = None) -> datetime | None:
    cleaned = text.strip().lower()
    if not cleaned:
        return None
    reference = now or datetime.now(timezone.utc)
    if cleaned in {"just now", "today"}:
        return reference
    match = _REL_TIME_RE.search(cleaned)
    if not match:
        return None
    value = int(match.group(1))
    unit = match.group(2).lower()
    deltas = {
        "second": timedelta(seconds=value),
        "minute": timedelta(minutes=value),
        "hour": timedelta(hours=value),
        "day": timedelta(days=value),
        "week": timedelta(weeks=value),
        "month": timedelta(days=value * 30),
    }
    return reference - deltas[unit]


def parse_cards(html_text: str, board: Board, *, now: datetime | None = None) -> list[Job]:
    """Parse ITviec search-result HTML job cards directly without proxy relays."""
    jobs: list[Job] = []
    for card in _CARD_SPLIT_RE.split(html_text)[1:]:
        slug_match = _SLUG_RE.search(card)
        if not slug_match:
            continue
        slug = slug_match.group(1).strip()
        if not slug:
            continue
        title_match = _TITLE_RE.search(card)
        company_match = _COMPANY_RE.search(card)
        time_match = _TIME_RE.search(card)
        title = plain_text(title_match.group(1)) if title_match else ""
        if not title:
            continue
        company = plain_text(company_match.group(1)) if company_match else ""
        posted_text = plain_text(time_match.group(1)) if time_match else ""
        job_url = f"https://itviec.com/it-jobs/{slug}"
        provenance = {"provider": "itviec", "board_slug": board.slug}
        if posted_text:
            provenance["posted_text"] = posted_text
        jobs.append(
            Job(
                provider="itviec",
                board_slug=board.slug,
                source_id=slug,
                company=company or "N/A",
                title=title,
                location="Ho Chi Minh City",
                job_url=job_url,
                apply_url=job_url,
                posted_at=_parse_relative_time(posted_text, now=now),
                provenance=provenance,
            )
        )
    return jobs


parse_jobs = parse_cards


def fetch(
    board: Board,
    *,
    request_fn: Callable[..., str] = request_text,
    sleep: Callable[[float], None] = time.sleep,
) -> list[Job]:
    """Fetch ITviec job cards directly; FetchError propagates cleanly on 403/block."""
    queries = list(board.options.get("queries") or DEFAULT_QUERIES)
    slug_suffix = str(board.options.get("slug_suffix", "-ho-chi-minh"))
    delay_seconds = float(board.options.get("delay_seconds", 1.0))

    jobs: list[Job] = []
    seen_ids: set[str] = set()
    for index, query in enumerate(queries):
        if index > 0 and delay_seconds > 0:
            sleep(delay_seconds)
        url = f"https://itviec.com/it-jobs/{query}{slug_suffix}"
        html_text = request_fn(url, HOSTS, max_bytes=MAX_BOARD_RESPONSE_BYTES)
        for job in parse_cards(html_text, board):
            if job.source_id not in seen_ids:
                seen_ids.add(job.source_id)
                jobs.append(job)
    return jobs
