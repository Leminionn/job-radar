from __future__ import annotations

import json
import re
import time
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import quote, urlsplit

from job_radar.http import MAX_BOARD_RESPONSE_BYTES, request_json
from job_radar.models import Board, Job
from job_radar.providers.common import optional_text, parse_datetime, required_text

HOSTS = {".myworkdayjobs.com"}
PAGE_LIMIT = 20
DEFAULT_MAX_PAGES = 3

_DAYS_AGO_RE = re.compile(r"(\d+)\s+days?\s+ago", re.IGNORECASE)


def _validate_host(raw_host: Any) -> str:
    host = optional_text(raw_host)
    if not host:
        raise ValueError("Workday board is missing options.host")
    host = host.lower()
    parsed = urlsplit(f"https://{host}")
    if (
        parsed.hostname != host
        or parsed.port is not None
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path not in ("", "/")
        or not host.endswith(".myworkdayjobs.com")
        or len(host) <= len(".myworkdayjobs.com")
    ):
        raise ValueError(f"Invalid Workday host: {raw_host!r}")
    return host


def _parse_posted_on(value: Any, now: datetime | None = None) -> datetime | None:
    parsed = parse_datetime(value)
    if parsed is not None:
        return parsed
    text = optional_text(value)
    if not text:
        return None
    lowered = text.casefold()
    ref = now or datetime.now(timezone.utc)
    if "today" in lowered:
        return ref
    if "yesterday" in lowered:
        return ref - timedelta(days=1)
    if "+" in text:
        return None
    match = _DAYS_AGO_RE.search(text)
    if match:
        return ref - timedelta(days=int(match.group(1)))
    return None


def parse_jobs(
    payload: Any,
    board: Board,
    *,
    host: str | None = None,
    site: str | None = None,
    now: datetime | None = None,
) -> list[Job]:
    """Parse Workday CXS jobPostings payload into normalized Job objects."""
    if not isinstance(payload, dict) or not isinstance(payload.get("jobPostings"), list):
        raise ValueError("Workday response must contain a jobPostings list")
    options = board.options if isinstance(board.options, dict) else {}
    resolved_host = _validate_host(host if host is not None else options.get("host"))
    resolved_site = required_text(site if site is not None else options.get("site"), "site")
    encoded_site = quote(resolved_site, safe="")

    jobs: list[Job] = []
    for item in payload["jobPostings"]:
        if not isinstance(item, dict):
            raise ValueError("Workday posting entry must be an object")
        ext_path = optional_text(item.get("externalPath"))
        if not ext_path:
            raise ValueError("Workday posting is missing its externalPath")
        if not ext_path.startswith("/"):
            ext_path = f"/{ext_path}"
        bullet_raw = item.get("bulletFields")
        req_ids = (
            [str(entry).strip() for entry in bullet_raw if str(entry).strip()]
            if isinstance(bullet_raw, list)
            else []
        )
        source_id = req_ids[0] if req_ids else ext_path
        job_url = f"https://{resolved_host}/{encoded_site}{ext_path}"
        location = optional_text(item.get("locationsText"))
        posted_on_raw = optional_text(item.get("postedOn"))

        desc_parts: list[str] = []
        if location:
            desc_parts.append(f"Location: {location}")
        if posted_on_raw:
            desc_parts.append(f"Posted: {posted_on_raw}")
        if req_ids:
            desc_parts.append(f"Requisition: {', '.join(req_ids)}")

        provenance: dict[str, Any] = {
            "provider": "workday",
            "board_slug": board.slug,
            "host": resolved_host,
            "site": resolved_site,
        }
        if posted_on_raw:
            provenance["posted_on"] = posted_on_raw

        jobs.append(
            Job(
                provider="workday",
                board_slug=board.slug,
                source_id=source_id,
                company=board.company,
                title=required_text(item.get("title"), "title"),
                location=location,
                job_url=job_url,
                apply_url=job_url,
                posted_at=_parse_posted_on(posted_on_raw, now=now),
                description=" | ".join(desc_parts),
                provenance=provenance,
            )
        )
    return jobs


def fetch(
    board: Board,
    *,
    sleep: Callable[[float], None] = time.sleep,
) -> list[Job]:
    """Fetch public job postings from a Workday CXS board."""
    options = board.options if isinstance(board.options, dict) else {}
    host = _validate_host(options.get("host"))
    tenant = required_text(options.get("tenant"), "tenant")
    site = required_text(options.get("site"), "site")
    search_text = str(options.get("search_text", "Vietnam"))
    max_pages = max(1, int(options.get("max_pages", DEFAULT_MAX_PAGES)))

    url = f"https://{host}/wday/cxs/{quote(tenant, safe='')}/{quote(site, safe='')}/jobs"
    seen_paths: set[str] = set()
    postings: list[dict[str, Any]] = []

    for page in range(max_pages):
        if page > 0:
            sleep(0.4)
        offset = page * PAGE_LIMIT
        body = json.dumps(
            {
                "appliedFacets": {},
                "limit": PAGE_LIMIT,
                "offset": offset,
                "searchText": search_text,
            }
        ).encode("utf-8")
        payload = request_json(
            url,
            HOSTS,
            method="POST",
            data=body,
            headers={"Content-Type": "application/json"},
            max_bytes=MAX_BOARD_RESPONSE_BYTES,
        )
        if not isinstance(payload, dict) or not isinstance(payload.get("jobPostings"), list):
            raise ValueError("Workday response must contain a jobPostings list")
        page_posts = payload["jobPostings"]
        if not page_posts:
            break
        for item in page_posts:
            if not isinstance(item, dict) or not optional_text(item.get("externalPath")):
                raise ValueError("Workday posting is missing its externalPath")
            ext_path = str(item["externalPath"]).strip()
            if ext_path not in seen_paths:
                seen_paths.add(ext_path)
                postings.append(item)
        total = payload.get("total")
        if len(page_posts) < PAGE_LIMIT:
            break
        if isinstance(total, int) and total > 0 and offset + len(page_posts) >= total:
            break

    return parse_jobs({"jobPostings": postings}, board, host=host, site=site)
