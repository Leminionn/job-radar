from __future__ import annotations

from typing import Any
from urllib.parse import quote

from job_radar.http import MAX_BOARD_RESPONSE_BYTES, request_json
from job_radar.models import Board, Job
from job_radar.providers.common import (
    nested_text,
    optional_text,
    parse_datetime,
    plain_text,
    required_text,
)

HOSTS = {"boards-api.greenhouse.io"}


def parse_jobs(payload: Any, board: Board) -> list[Job]:
    if not isinstance(payload, dict) or not isinstance(payload.get("jobs"), list):
        raise ValueError("Greenhouse response must contain a jobs list")
    jobs: list[Job] = []
    for item in payload["jobs"]:
        if not isinstance(item, dict) or item.get("id") is None:
            raise ValueError("Greenhouse job entry is missing its id")
        jobs.append(
            Job(
                provider="greenhouse",
                board_slug=board.slug,
                source_id=str(item["id"]),
                company=board.company,
                title=required_text(item.get("title"), "title"),
                location=nested_text(item.get("location"), "name"),
                job_url=optional_text(item.get("absolute_url")),
                apply_url=optional_text(item.get("absolute_url")),
                posted_at=parse_datetime(item.get("first_published")),
                updated_at=parse_datetime(item.get("updated_at")),
                employment_type=optional_text(item.get("employment_type")),
                description=plain_text(item.get("content")),
                provenance={"provider": "greenhouse", "board_slug": board.slug},
            )
        )
    return jobs


def fetch(board: Board) -> list[Job]:
    slug = quote(board.slug, safe="")
    payload = request_json(
        f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true",
        HOSTS,
        max_bytes=MAX_BOARD_RESPONSE_BYTES,
    )
    return parse_jobs(payload, board)
