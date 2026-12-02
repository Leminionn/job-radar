from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any
from urllib.parse import quote, urlencode

from job_radar.http import FetchError, MAX_BOARD_RESPONSE_BYTES, request_json
from job_radar.models import Board, Job
from job_radar.providers.common import (
    nested_text,
    optional_text,
    parse_datetime,
    plain_text,
    required_text,
)

HOSTS = {"api.smartrecruiters.com"}
PAGE_LIMIT = 100
DEFAULT_MAX_PAGES = 4
DEFAULT_MAX_DETAILS = 15

_ENTRY_PRIORITY_TERMS = (
    "intern",
    "fresher",
    "junior",
    "graduate",
    "trainee",
    "student",
    "entry",
    "thực tập",
    "software",
    "developer",
    "engineer",
    "backend",
    "fullstack",
    "full-stack",
    "java",
    ".net",
    "qa",
    "sdet",
)
_SENIOR_SKIP_TERMS = (
    "senior",
    "principal",
    "staff engineer",
    "director",
    "head of",
    "manager",
    "architect",
    "vp",
    "chief",
)


def _format_location(loc: Any) -> tuple[str | None, bool | None, str | None]:
    if not isinstance(loc, dict):
        return None, None, None
    parts: list[str] = []
    for key in ("city", "region", "country"):
        val = optional_text(loc.get(key))
        if not val:
            continue
        if key == "country" and val.lower() == "vn":
            val = "Vietnam"
        if val not in parts:
            parts.append(val)
    location_str = ", ".join(parts) if parts else optional_text(loc.get("fullLocation"))
    remote = loc.get("remote") if isinstance(loc.get("remote"), bool) else None
    hybrid = loc.get("hybrid") if isinstance(loc.get("hybrid"), bool) else None
    workplace_type = "Remote" if remote is True else ("Hybrid" if hybrid is True else None)
    return location_str, remote, workplace_type


def _extract_job_ad_text(job_ad: Any) -> str:
    if not isinstance(job_ad, dict):
        return ""
    sections = job_ad.get("sections")
    if not isinstance(sections, dict):
        return ""
    chunks: list[str] = []
    for key in ("jobDescription", "qualifications", "additionalInformation", "companyDescription"):
        section = sections.get(key)
        if isinstance(section, dict):
            text = plain_text(section.get("text"))
            if text:
                chunks.append(text)
    return "\n".join(chunks)


def _metadata_description(
    item: dict[str, Any],
    location_str: str | None,
    employment_type: str | None,
) -> str:
    parts: list[str] = []
    department = nested_text(item.get("department"), "label")
    function = nested_text(item.get("function"), "label")
    experience = nested_text(item.get("experienceLevel"), "label")
    if department:
        parts.append(f"Department: {department}")
    if function:
        parts.append(f"Function: {function}")
    if experience:
        parts.append(f"Experience Level: {experience}")
    if employment_type:
        parts.append(f"Employment Type: {employment_type}")
    if location_str:
        parts.append(f"Location: {location_str}")
    return " | ".join(parts)


def _should_fetch_detail(item: dict[str, Any]) -> bool:
    title = str(item.get("name") or "").casefold()
    if any(term in title for term in _SENIOR_SKIP_TERMS):
        return False
    return True


def _detail_priority(item: dict[str, Any]) -> int:
    title = str(item.get("name") or "").casefold()
    return 0 if any(term in title for term in _ENTRY_PRIORITY_TERMS) else 1


def parse_jobs(payload: Any, board: Board) -> list[Job]:
    """Parse SmartRecruiters postings payload into normalized Job objects."""
    if not isinstance(payload, dict) or not isinstance(payload.get("content"), list):
        raise ValueError("SmartRecruiters response must contain a content list")
    jobs: list[Job] = []
    for item in payload["content"]:
        if not isinstance(item, dict) or item.get("id") is None:
            raise ValueError("SmartRecruiters posting is missing its id")
        posting_id = str(item["id"]).strip()
        if not posting_id:
            raise ValueError("SmartRecruiters posting is missing its id")
        company_obj = item.get("company") if isinstance(item.get("company"), dict) else {}
        company_id = optional_text(company_obj.get("identifier")) or board.slug
        posting_url = (
            f"https://jobs.smartrecruiters.com/{quote(company_id, safe='')}/{quote(posting_id, safe='')}"
        )
        location_str, remote, workplace_type = _format_location(item.get("location"))
        employment_type = nested_text(item.get("typeOfEmployment"), "label")
        department = nested_text(item.get("department"), "label")
        detail_text = _extract_job_ad_text(item.get("jobAd"))
        meta_text = _metadata_description(item, location_str, employment_type)
        description = (
            f"{detail_text}\n{meta_text}"
            if (detail_text and meta_text)
            else (detail_text or meta_text)
        )
        provenance: dict[str, Any] = {"provider": "smartrecruiters", "board_slug": board.slug}
        if department:
            provenance["department"] = department
        jobs.append(
            Job(
                provider="smartrecruiters",
                board_slug=board.slug,
                source_id=posting_id,
                company=board.company,
                title=required_text(item.get("name"), "name"),
                location=location_str,
                remote=remote,
                workplace_type=workplace_type,
                job_url=posting_url,
                apply_url=posting_url,
                posted_at=parse_datetime(item.get("releasedDate")),
                employment_type=employment_type,
                description=description,
                provenance=provenance,
            )
        )
    return jobs


def fetch(
    board: Board,
    *,
    sleep: Callable[[float], None] = time.sleep,
) -> list[Job]:
    """Fetch public postings (and bounded detail descriptions) from SmartRecruiters."""
    options = board.options if isinstance(board.options, dict) else {}
    raw_country = options.get("country", "vn")
    country = str(raw_country).strip().lower() if raw_country is not None else ""
    max_pages = max(1, int(options.get("max_pages", DEFAULT_MAX_PAGES)))
    fetch_details = bool(options.get("fetch_details", True))
    max_details = max(0, int(options.get("max_details", DEFAULT_MAX_DETAILS)))

    slug = quote(board.slug, safe="")
    seen_ids: set[str] = set()
    items: list[dict[str, Any]] = []

    for page in range(max_pages):
        if page > 0:
            sleep(0.15)
        offset = page * PAGE_LIMIT
        params: dict[str, Any] = {"limit": PAGE_LIMIT, "offset": offset}
        if country:
            params["country"] = country
        url = f"https://api.smartrecruiters.com/v1/companies/{slug}/postings?{urlencode(params)}"
        payload = request_json(url, HOSTS, max_bytes=MAX_BOARD_RESPONSE_BYTES)
        if not isinstance(payload, dict) or not isinstance(payload.get("content"), list):
            raise ValueError("SmartRecruiters response must contain a content list")
        page_items = payload["content"]
        if not page_items:
            break
        for item in page_items:
            if not isinstance(item, dict) or item.get("id") is None:
                raise ValueError("SmartRecruiters posting is missing its id")
            pid = str(item["id"]).strip()
            if pid not in seen_ids:
                seen_ids.add(pid)
                items.append(item)
        total_found = payload.get("totalFound")
        if len(page_items) < PAGE_LIMIT:
            break
        if isinstance(total_found, int) and offset + len(page_items) >= total_found:
            break

    if fetch_details and max_details > 0 and items:
        candidates = [it for it in items if not it.get("jobAd") and _should_fetch_detail(it)]
        candidates.sort(key=_detail_priority)
        for idx, item in enumerate(candidates[:max_details]):
            if idx > 0:
                sleep(0.1)
            pid = quote(str(item["id"]).strip(), safe="")
            detail_url = f"https://api.smartrecruiters.com/v1/companies/{slug}/postings/{pid}"
            try:
                detail = request_json(detail_url, HOSTS, max_bytes=MAX_BOARD_RESPONSE_BYTES)
                if isinstance(detail, dict) and isinstance(detail.get("jobAd"), dict):
                    item["jobAd"] = detail["jobAd"]
            except FetchError:
                continue

    return parse_jobs({"content": items}, board)
