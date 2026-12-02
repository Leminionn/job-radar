from __future__ import annotations

from typing import Any
from urllib.parse import quote

from job_radar.http import MAX_BOARD_RESPONSE_BYTES, request_json
from job_radar.models import Board, Job
from job_radar.providers.common import optional_text, parse_datetime, plain_text, required_text

HOSTS = {"api.lever.co"}


def parse_jobs(payload: Any, board: Board) -> list[Job]:
    if not isinstance(payload, list):
        raise ValueError("Lever response must be a list of postings")
    jobs: list[Job] = []
    for item in payload:
        if not isinstance(item, dict) or not item.get("id"):
            raise ValueError("Lever posting is missing its id")
        categories = item.get("categories")
        categories = categories if isinstance(categories, dict) else {}
        jobs.append(
            Job(
                provider="lever",
                board_slug=board.slug,
                source_id=str(item["id"]),
                company=board.company,
                title=required_text(item.get("text"), "title"),
                location=optional_text(categories.get("location")),
                remote=None,
                job_url=optional_text(item.get("hostedUrl")),
                apply_url=optional_text(item.get("applyUrl")),
                posted_at=parse_datetime(item.get("createdAt")),
                updated_at=None,
                employment_type=optional_text(categories.get("commitment")),
                compensation=optional_text(item.get("salaryDescription")),
                description=plain_text(item.get("descriptionPlain") or item.get("description")),
                provenance={"provider": "lever", "board_slug": board.slug},
            )
        )
    return jobs


def fetch(board: Board) -> list[Job]:
    slug = quote(board.slug, safe="")
    payload = request_json(
        f"https://api.lever.co/v0/postings/{slug}?mode=json",
        HOSTS,
        max_bytes=MAX_BOARD_RESPONSE_BYTES,
    )
    return parse_jobs(payload, board)
