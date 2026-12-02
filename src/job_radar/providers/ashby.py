from __future__ import annotations

from typing import Any
from urllib.parse import quote

from job_radar.http import MAX_BOARD_RESPONSE_BYTES, request_json
from job_radar.models import Board, Job
from job_radar.providers.common import optional_text, parse_datetime, plain_text, required_text

HOSTS = {"api.ashbyhq.com"}


def parse_jobs(payload: Any, board: Board) -> list[Job]:
    if not isinstance(payload, dict) or not isinstance(payload.get("jobs"), list):
        raise ValueError("Ashby response must contain a jobs list")
    jobs: list[Job] = []
    for item in payload["jobs"]:
        if not isinstance(item, dict) or not item.get("jobUrl"):
            raise ValueError("Ashby job entry is missing its jobUrl identity")
        job_url = optional_text(item.get("jobUrl"))
        source_id = optional_text(item.get("id")) or job_url or ""
        if not source_id:
            raise ValueError("Ashby job entry is missing a stable identity")
        compensation = item.get("compensation")
        compensation_summary = (
            optional_text(compensation.get("compensationTierSummary"))
            if isinstance(compensation, dict)
            else None
        )
        jobs.append(
            Job(
                provider="ashby",
                board_slug=board.slug,
                source_id=source_id,
                company=board.company,
                title=required_text(item.get("title"), "title"),
                location=optional_text(item.get("location")),
                remote=item.get("isRemote") if isinstance(item.get("isRemote"), bool) else None,
                workplace_type=optional_text(item.get("workplaceType")),
                job_url=job_url,
                apply_url=optional_text(item.get("applyUrl")) or job_url,
                posted_at=parse_datetime(item.get("publishedAt")),
                employment_type=optional_text(item.get("employmentType")),
                compensation=optional_text(item.get("compensationSummary")) or compensation_summary,
                description=plain_text(item.get("descriptionPlain") or item.get("descriptionHtml")),
                provenance={"provider": "ashby", "board_slug": board.slug},
            )
        )
    return jobs


def fetch(board: Board) -> list[Job]:
    slug = quote(board.slug, safe="")
    payload = request_json(
        f"https://api.ashbyhq.com/posting-api/job-board/{slug}",
        HOSTS,
        max_bytes=MAX_BOARD_RESPONSE_BYTES,
    )
    return parse_jobs(payload, board)
