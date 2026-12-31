from __future__ import annotations

import re
import time
from collections.abc import Callable
from html import unescape
from urllib.parse import urlencode

from job_radar.http import MAX_BOARD_RESPONSE_BYTES, request_text
from job_radar.models import Board, Job
from job_radar.providers.common import parse_datetime

HOSTS = {"www.careerlink.vn"}
SEARCH_URL = "https://www.careerlink.vn/tim-viec-lam-tai/ho-chi-minh/HCM"
DEFAULT_QUERIES = ["java", "backend", "lập trình viên", "thực tập IT", "fresher IT"]

_ROW_SPLIT_RE = re.compile(r'data-testid=["\']job-result-row["\']')
_ANCHOR_RE = re.compile(r"<a\b[^>]*>", re.I)
_NEW_TAB_BUTTON = "job-row-new-tab"
_LINK_RE = re.compile(
    r'title=["\']([^"\']*)["\'][^>]*href=["\'](/tim-viec-lam/[^"\']+/(\d+))["\']'
    r'|href=["\'](/tim-viec-lam/[^"\']+/(\d+))["\'][^>]*title=["\']([^"\']*)["\']'
)
_TIME_RE = re.compile(r'<time[^>]*\bdateTime=["\']([^"\']+)["\']', re.I)
_COMPANY_RE = re.compile(r'__company["\'][^>]*title=["\']([^"\']*)["\']')


def _clean_attr(value: str | None) -> str:
    return re.sub(r"\s+", " ", unescape(value or "")).strip()


def _find_title_link(row: str) -> re.Match[str] | None:
    """Return the job title link, skipping the "open in new tab" button that points to the same job."""
    for anchor in _ANCHOR_RE.findall(row):
        if _NEW_TAB_BUTTON in anchor:
            continue
        match = _LINK_RE.search(anchor)
        if match:
            return match
    return None


def parse_jobs(html_text: str, board: Board) -> list[Job]:
    """Parse CareerLink search results HTML into Job instances."""
    rows = _ROW_SPLIT_RE.split(html_text)[1:]
    jobs: list[Job] = []
    for row in rows:
        link_match = _find_title_link(row)
        time_match = _TIME_RE.search(row)
        if not (link_match and time_match):
            continue
        if link_match.group(1) is not None:
            raw_title, path, job_id = link_match.group(1), link_match.group(2), link_match.group(3)
        else:
            path, job_id, raw_title = link_match.group(4), link_match.group(5), link_match.group(6)
        title = _clean_attr(raw_title)
        if not title:
            continue
        company_match = _COMPANY_RE.search(row)
        company = _clean_attr(company_match.group(1)) if company_match else ""
        job_url = f"https://www.careerlink.vn{path}"
        jobs.append(
            Job(
                provider="careerlink",
                board_slug=board.slug,
                source_id=job_id,
                company=company or "N/A",
                title=title,
                location="Ho Chi Minh City",
                job_url=job_url,
                apply_url=job_url,
                posted_at=parse_datetime(time_match.group(1)),
                provenance={"provider": "careerlink", "board_slug": board.slug},
            )
        )
    return jobs


def fetch(
    board: Board,
    *,
    request_fn: Callable[..., str] = request_text,
    sleep: Callable[[float], None] = time.sleep,
) -> list[Job]:
    """Fetch Ho Chi Minh City jobs from CareerLink HTML search pages."""
    queries = list(board.options.get("queries") or DEFAULT_QUERIES)
    delay_seconds = float(board.options.get("delay_seconds", 1.0))

    jobs: list[Job] = []
    seen_ids: set[str] = set()
    for index, query in enumerate(queries):
        if index > 0 and delay_seconds > 0:
            sleep(delay_seconds)
        url = f"{SEARCH_URL}?{urlencode({'keyword': str(query)})}"
        html_text = request_fn(url, HOSTS, max_bytes=MAX_BOARD_RESPONSE_BYTES)
        page_jobs = parse_jobs(html_text, board)
        if not page_jobs and 'data-testid="job-results"' not in html_text and "data-testid='job-results'" not in html_text:
            break
        for job in page_jobs:
            if job.source_id not in seen_ids:
                seen_ids.add(job.source_id)
                jobs.append(job)
    return jobs
