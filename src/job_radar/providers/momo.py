from __future__ import annotations

import json
import re
import time
from collections.abc import Callable
from typing import Any
from urllib.parse import quote

from job_radar.http import FetchError, MAX_BOARD_RESPONSE_BYTES, request_text
from job_radar.models import Board, Job
from job_radar.providers.common import optional_text, plain_text, required_text

HOSTS = {"momo.careers"}
BASE_URL = "https://momo.careers/jobs-opening"
TALENT_URL = "https://momo.careers/momo-talent"
DEFAULT_MAX_PAGES = 10

_NEXT_DATA_RE = re.compile(
    r'<script\b[^>]*\bid=["\']__NEXT_DATA__["\'][^>]*>(.*?)</script>',
    re.IGNORECASE | re.DOTALL,
)


def _extract_page_props(html: str) -> dict[str, Any]:
    match = _NEXT_DATA_RE.search(html)
    if not match:
        raise ValueError("MoMo careers page is missing __NEXT_DATA__ JSON")
    try:
        payload = json.loads(match.group(1))
    except json.JSONDecodeError as exc:
        raise ValueError(f"MoMo __NEXT_DATA__ is invalid JSON: {exc}") from exc
    if not isinstance(payload, dict):
        raise ValueError("MoMo __NEXT_DATA__ must be a JSON object")
    page_props = payload.get("props", {}).get("pageProps")
    if not isinstance(page_props, dict):
        raise ValueError("MoMo __NEXT_DATA__ is missing props.pageProps")
    return page_props


def _extract_listing_block(html: str) -> dict[str, Any]:
    page_props = _extract_page_props(html)
    listing = page_props.get("dataListJobsWithFilter")
    if isinstance(listing, dict) and isinstance(listing.get("Items"), list):
        return listing
    talent_jobs = page_props.get("talentJobs")
    if isinstance(talent_jobs, list):
        return {"Items": talent_jobs, "PageCount": 1}
    raise ValueError("MoMo __NEXT_DATA__ is missing dataListJobsWithFilter.Items")


def parse_jobs(html_or_payload: str | dict[str, Any], board: Board) -> list[Job]:
    """Parse MoMo careers HTML (__NEXT_DATA__) or listing dict into Job objects."""
    if isinstance(html_or_payload, str):
        listing = _extract_listing_block(html_or_payload)
        items = listing["Items"]
    elif isinstance(html_or_payload, dict) and isinstance(html_or_payload.get("Items"), list):
        items = html_or_payload["Items"]
    else:
        raise ValueError("MoMo input must be HTML string or dict containing Items list")

    jobs: list[Job] = []
    for item in items:
        if not isinstance(item, dict) or item.get("jobId") is None:
            raise ValueError("MoMo job item is missing its jobId")
        job_id = str(item["jobId"]).strip()
        if not job_id:
            raise ValueError("MoMo job item is missing its jobId")
        subdir = required_text(item.get("subdirectory"), "subdirectory").lstrip("/")
        job_url = f"https://momo.careers/jobs/{quote(subdir, safe='/')}"
        location = optional_text(item.get("location"))
        job_type = optional_text(item.get("jobType"))
        is_talent = bool(item.get("isMoMoTalent"))

        desc_parts: list[str] = []
        if is_talent:
            desc_parts.append("MoMo Talent program (fresher / trainee / student friendly)")
        if job_type:
            desc_parts.append(f"Type: {job_type}")
        if location:
            desc_parts.append(f"Location: {location}")
        job_detail = item.get("jobDetail")
        if isinstance(job_detail, dict):
            detail_text = plain_text(job_detail.get("jobDesc"))
            if detail_text:
                desc_parts.append(detail_text)

        jobs.append(
            Job(
                provider="momo",
                board_slug=board.slug,
                source_id=job_id,
                company=board.company,
                title=required_text(item.get("jobTitle"), "jobTitle"),
                location=location,
                job_url=job_url,
                apply_url=job_url,
                employment_type=job_type,
                description=" | ".join(desc_parts),
                provenance={
                    "provider": "momo",
                    "board_slug": board.slug,
                    "is_momo_talent": is_talent,
                },
            )
        )
    return jobs


def fetch(
    board: Board,
    *,
    sleep: Callable[[float], None] = time.sleep,
) -> list[Job]:
    """Fetch paginated job openings and MoMo Talent jobs from momo.careers."""
    options = board.options if isinstance(board.options, dict) else {}
    max_pages = max(1, int(options.get("max_pages", DEFAULT_MAX_PAGES)))
    include_talent = bool(options.get("include_talent", True))

    first_html = request_text(BASE_URL, HOSTS, max_bytes=MAX_BOARD_RESPONSE_BYTES)
    first_listing = _extract_listing_block(first_html)
    page_count = max(1, int(first_listing.get("PageCount") or 1))

    items_by_id: dict[str, dict[str, Any]] = {}

    def _collect(items: list[Any], *, overwrite: bool = False) -> int:
        added = 0
        for item in items:
            if not isinstance(item, dict) or item.get("jobId") is None:
                raise ValueError("MoMo job item is missing its jobId")
            jid = str(item["jobId"]).strip()
            if jid not in items_by_id:
                items_by_id[jid] = item
                added += 1
            elif overwrite:
                items_by_id[jid] = item
        return added

    _collect(first_listing["Items"])
    for page in range(2, min(page_count, max_pages) + 1):
        sleep(0.25)
        html = request_text(f"{BASE_URL}?page={page}", HOSTS, max_bytes=MAX_BOARD_RESPONSE_BYTES)
        listing = _extract_listing_block(html)
        if not listing["Items"] or _collect(listing["Items"]) == 0:
            break

    if include_talent:
        sleep(0.25)
        try:
            talent_html = request_text(TALENT_URL, HOSTS, max_bytes=MAX_BOARD_RESPONSE_BYTES)
            talent_props = _extract_page_props(talent_html)
            talent_jobs = talent_props.get("talentJobs")
            if isinstance(talent_jobs, list) and talent_jobs:
                _collect(talent_jobs, overwrite=True)
        except (FetchError, ValueError):
            pass

    return parse_jobs({"Items": list(items_by_id.values())}, board)
