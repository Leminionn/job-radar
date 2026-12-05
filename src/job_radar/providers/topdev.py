from __future__ import annotations

import re
import time
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlencode

from job_radar.http import MAX_BOARD_RESPONSE_BYTES, FetchError, request_json
from job_radar.jd_parser import html_to_text
from job_radar.models import Board, Job
from job_radar.providers.common import optional_text, parse_datetime, plain_text, required_text
from job_radar.providers.vietnamworks import level_hint_from_vi

HOSTS = {"api.topdev.vn"}
API_URL = "https://api.topdev.vn/td/v2/jobs"
ICT = timezone(timedelta(hours=7))
DEFAULT_QUERIES = ["java", ".net", "backend", "fullstack", "developer", "fresher", "intern"]


def parse_experiences_str(exp_str: Any) -> tuple[float | None, bool]:
    """Parse TopDev experiences_str into (min_years, strict)."""
    s = str(exp_str or "").strip().lower()
    if not s:
        return None, False
    if any(k in s for k in ("không yêu cầu", "dưới 1", "chưa có")):
        return 0.0, False
    nums = [float(n.replace(",", ".")) for n in re.findall(r"\d+(?:[.,]\d+)?", s)]
    if not nums:
        return None, False
    return min(nums), ("trên" in s or "hơn" in s)


def _parse_topdev_date(published: Any) -> datetime | None:
    if isinstance(published, dict):
        date_val = optional_text(published.get("date"))
        if not date_val:
            return None
        try:
            return datetime.strptime(date_val, "%d-%m-%Y").replace(tzinfo=ICT)
        except ValueError:
            return parse_datetime(date_val)
    return parse_datetime(published)


def parse_jobs(payload: Any, board: Board) -> list[Job]:
    """Parse TopDev v2 jobs API JSON payload into Job instances."""
    if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
        raise ValueError("TopDev response must contain a data list")
    jobs: list[Job] = []
    for item in payload["data"]:
        if not isinstance(item, dict) or item.get("id") is None:
            raise ValueError("TopDev job entry is missing its id")
        job_id = str(item["id"])
        title = required_text(plain_text(item.get("title")), "title")
        company_obj = item.get("company") if isinstance(item.get("company"), dict) else {}
        company = plain_text(company_obj.get("display_name")) or "N/A"
        job_url = optional_text(item.get("detail_url"))

        min_years, strict = parse_experiences_str(item.get("experiences_str"))
        level_hint = level_hint_from_vi(item.get("job_levels_str"))
        provenance: dict[str, Any] = {"provider": "topdev", "board_slug": board.slug}
        if min_years is not None:
            provenance["site_min_years"] = min_years
            provenance["site_strict"] = strict
        if level_hint:
            provenance["level_hint"] = level_hint

        desc_parts = [
            html_to_text(str(item.get(field) or ""))
            for field in ("description", "requirements", "benefits")
        ]
        description = "\n\n".join(part for part in desc_parts if part)

        jobs.append(
            Job(
                provider="topdev",
                board_slug=board.slug,
                source_id=job_id,
                company=company,
                title=title,
                location="Ho Chi Minh City",
                job_url=job_url,
                apply_url=job_url,
                posted_at=_parse_topdev_date(item.get("published")),
                description=description,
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
    """Fetch jobs from TopDev API across configured keyword queries."""
    queries = list(board.options.get("queries") or DEFAULT_QUERIES)
    region_id = str(board.options.get("region_id", 79))
    delay_seconds = float(board.options.get("delay_seconds", 0.5))

    jobs: list[Job] = []
    seen_ids: set[str] = set()
    succeeded = 0
    errors: list[str] = []

    for index, query in enumerate(queries):
        if index > 0 and delay_seconds > 0:
            sleep(delay_seconds)
        params = {
            "fields[job]": "id,title,company,job_levels_str,experiences_str,detail_url,published",
            "fields[company]": "display_name",
            "keyword": str(query),
            "region_ids": region_id,
            "page": 1,
            "page_size": 50,
            "locale": "vi_VN",
            "ordering": "newest_job",
        }
        url = f"{API_URL}?{urlencode(params)}"
        try:
            payload = request_fn(
                url,
                HOSTS,
                headers={"Referer": "https://topdev.vn/", "Origin": "https://topdev.vn"},
                max_bytes=MAX_BOARD_RESPONSE_BYTES,
            )
            page_jobs = parse_jobs(payload, board)
        except (FetchError, ValueError) as exc:
            errors.append(f"{query}: {exc}")
            continue
        succeeded += 1
        for job in page_jobs:
            if job.source_id not in seen_ids:
                seen_ids.add(job.source_id)
                jobs.append(job)

    if succeeded == 0 and errors:
        raise FetchError("; ".join(errors))
    return jobs
