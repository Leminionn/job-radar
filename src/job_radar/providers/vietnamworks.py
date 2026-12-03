from __future__ import annotations

import json
import time
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Any

from job_radar.http import MAX_BOARD_RESPONSE_BYTES, request_json
from job_radar.jd_parser import html_to_text
from job_radar.models import Board, Job
from job_radar.providers.common import optional_text, parse_datetime, plain_text, required_text

HOSTS = {"ms.vietnamworks.com"}
API_URL = "https://ms.vietnamworks.com/job-search/v1.0/search"
PAGE_SIZE = 50


def level_hint_from_vi(level_text: Any) -> str | None:
    """Map Vietnamese/English site level strings into normalized level hints."""
    t = str(level_text or "").lower()
    if not t.strip():
        return None
    if any(k in t for k in ("thực tập", "sinh viên", "intern")):
        return "Intern"
    if any(k in t for k in ("mới tốt nghiệp", "fresher", "fresh")):
        return "Fresher"
    if any(k in t for k in ("trưởng", "giám đốc", "quản lý", "cấp cao", "manager", "director", "senior")):
        return "__senior__"
    if "junior" in t:
        return "Junior"
    return None


def _build_description(item: dict[str, Any]) -> str:
    parts = [
        html_to_text(str(item.get(field) or ""))
        for field in ("jobDescription", "jobRequirement", "benefits")
    ]
    return "\n\n".join(part for part in parts if part)


def parse_jobs(payload: Any, board: Board) -> list[Job]:
    """Parse VietnamWorks search API JSON payload into Job instances."""
    if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
        raise ValueError("VietnamWorks response must contain a data list")
    jobs: list[Job] = []
    for item in payload["data"]:
        if not isinstance(item, dict) or item.get("jobId") is None:
            raise ValueError("VietnamWorks job entry is missing its jobId")
        job_id = str(item["jobId"])
        title = required_text(plain_text(item.get("jobTitle")), "jobTitle")
        company = plain_text(item.get("companyName")) or "N/A"
        alias = optional_text(item.get("alias")) or ""
        job_url = optional_text(item.get("jobUrl")) or f"https://www.vietnamworks.com/{alias}-{job_id}-jv"

        provenance: dict[str, Any] = {"provider": "vietnamworks", "board_slug": board.slug}
        years = item.get("yearsOfExperience")
        if isinstance(years, (int, float)) and not isinstance(years, bool) and years >= 0:
            provenance["site_min_years"] = float(years)
        level_hint = level_hint_from_vi(item.get("jobLevelVI"))
        if level_hint:
            provenance["level_hint"] = level_hint
        exp_dt = parse_datetime(item.get("expiredOn"))
        if exp_dt is not None:
            provenance["deadline_at"] = exp_dt.date().isoformat()

        jobs.append(
            Job(
                provider="vietnamworks",
                board_slug=board.slug,
                source_id=job_id,
                company=company,
                title=title,
                location="Ho Chi Minh City",
                job_url=job_url,
                apply_url=job_url,
                posted_at=parse_datetime(item.get("approvedOn")),
                description=_build_description(item),
                provenance=provenance,
            )
        )
    return jobs


def fetch(
    board: Board,
    *,
    request_fn: Callable[..., object] = request_json,
    sleep: Callable[[float], None] = time.sleep,
) -> list[Job]:
    """Fetch IT jobs in Ho Chi Minh City from VietnamWorks search API."""
    city_id = str(board.options.get("city_id", 29))
    it_group_id = str(board.options.get("it_group_id", 5))
    max_pages = max(1, int(board.options.get("max_pages", 4)))
    max_days = board.options.get("max_days", 14)
    cutoff = (
        datetime.now(timezone.utc) - timedelta(days=int(max_days))
        if max_days is not None
        else None
    )
    delay_seconds = float(board.options.get("delay_seconds", 0.5))

    jobs: list[Job] = []
    seen_ids: set[str] = set()
    for page in range(max_pages):
        if page > 0 and delay_seconds > 0:
            sleep(delay_seconds)
        payload = {
            "userId": 0,
            "query": "",
            "ranges": [],
            "hitsPerPage": PAGE_SIZE,
            "page": page,
            "filter": [
                {"field": "workingLocations.cityId", "value": city_id},
                {"field": "groupJobFunctionsV3.groupJobFunctionV3Id", "value": it_group_id},
            ],
            "order": [{"field": "approvedOn", "value": "desc"}],
        }
        response = request_fn(
            API_URL,
            HOSTS,
            method="POST",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            max_bytes=MAX_BOARD_RESPONSE_BYTES,
        )
        page_jobs = parse_jobs(response, board)
        raw_hits = response.get("data", []) if isinstance(response, dict) else []
        too_old = False
        for job in page_jobs:
            if cutoff is not None and job.posted_at is not None:
                posted = (
                    job.posted_at
                    if job.posted_at.tzinfo is not None
                    else job.posted_at.replace(tzinfo=timezone.utc)
                )
                if posted < cutoff:
                    too_old = True
                    continue
            if job.source_id not in seen_ids:
                seen_ids.add(job.source_id)
                jobs.append(job)
        if too_old or len(raw_hits) < PAGE_SIZE:
            break
    return jobs
