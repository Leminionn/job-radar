from __future__ import annotations

import json
import re
from collections.abc import Callable
from datetime import datetime
from typing import Any

from job_radar.http import MAX_BOARD_RESPONSE_BYTES, request_text
from job_radar.jd_parser import html_to_text
from job_radar.models import Board, Job
from job_radar.providers.common import parse_datetime, plain_text

HOSTS = {"ybox.vn"}
DEFAULT_URL = "https://ybox.vn/tuyen-dung"

_NEXTJS_CHUNK_RE = re.compile(r'self\.__next_f\.push\(\[1,("(?:[^"\\]|\\.)*")\]\)')
_POST_START_RE = re.compile(r'\{"_id":"[0-9a-f]{24}"')

_COMPANY_BRACKET_RE = re.compile(r"\]\s*([^\]]+?)\s*Tuyển(?:\s+Dụng)?\b", re.I)
_COMPANY_CONG_TY_RE = re.compile(
    r"Công Ty\s+([^\s,;|–-]+(?:\s+(?!Tuyển\b)[^\s,;|–-]+){0,3})", re.I
)
_HCM_RE = re.compile(r"(?:\bhcm\b|tp\.?\s*hcm|hồ chí minh|ho chi minh|sài gòn|saigon|thủ đức|thu duc)", re.I)
_HN_RE = re.compile(r"(?:\[hn\]|\bhn\b|hà nội|ha noi|hanoi)", re.I)
_DN_RE = re.compile(r"(?:\[đn\]|đà nẵng|da nang|danang)", re.I)


def extract_json_by_braces(text: str) -> str | None:
    """Extract the first balanced JSON object from a script fragment."""
    start = text.find("{")
    if start == -1:
        return None
    depth = 0
    in_string = False
    escape = False
    for index in range(start, len(text)):
        char = text[index]
        if escape:
            escape = False
            continue
        if char == "\\":
            escape = True
            continue
        if char == '"':
            in_string = not in_string
            continue
        if not in_string:
            if char == "{":
                depth += 1
            elif char == "}":
                depth -= 1
                if depth == 0:
                    return text[start : index + 1]
    return None


def _extract_company(title: str) -> str:
    match = _COMPANY_BRACKET_RE.search(title)
    if match:
        company = match.group(1).strip(" -–:|")
        if company:
            return company
    match2 = _COMPANY_CONG_TY_RE.search(title)
    if match2:
        return f"Công Ty {match2.group(1).strip()}"
    return "N/A"


def _infer_location(title: str) -> str:
    if _HCM_RE.search(title):
        return "Ho Chi Minh City"
    if _HN_RE.search(title):
        return "Hanoi"
    if _DN_RE.search(title):
        return "Da Nang"
    return "Vietnam"


def _parse_published_at(value: Any) -> datetime | None:
    """Parse ISO timestamps and the JavaScript Date strings Ybox uses on promoted posts."""
    parsed = parse_datetime(value)
    if parsed is not None or not isinstance(value, str):
        return parsed
    try:
        return datetime.strptime(value.split(" (")[0], "%a %b %d %Y %H:%M:%S GMT%z")
    except ValueError:
        return None


def _nextjs_posts(html_text: str) -> list[dict[str, Any]]:
    """Collect posts from the Next.js payload, which arrives as JSON strings split at any point."""
    payload = "".join(json.loads(chunk) for chunk in _NEXTJS_CHUNK_RE.findall(html_text))
    decoder = json.JSONDecoder()
    posts: list[dict[str, Any]] = []
    for match in _POST_START_RE.finditer(payload):
        try:
            post, _ = decoder.raw_decode(payload, match.start())
        except json.JSONDecodeError:
            continue
        if post.get("title") and post.get("publishedAt"):
            posts.append(post)
    if not posts:
        raise ValueError("Ybox Next.js page contains no posts")
    return posts


def _initial_state_posts(html_text: str) -> list[Any]:
    """Collect Newest/Highlight/Selective posts from the older window.__INITIAL_STATE__ page."""
    state_idx = html_text.find("window.__INITIAL_STATE__")
    if state_idx == -1:
        raise ValueError("Ybox page is missing window.__INITIAL_STATE__")
    json_str = extract_json_by_braces(html_text[state_idx:])
    if not json_str:
        raise ValueError("Ybox page contains incomplete window.__INITIAL_STATE__ JSON")
    try:
        state = json.loads(json_str)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid Ybox state JSON: {exc}") from exc
    if not isinstance(state, dict):
        raise ValueError("Ybox state root must be an object")

    initial_posts = state.get("app", {}).get("initialPosts", {})
    if not isinstance(initial_posts, dict):
        raise ValueError("Ybox state missing app.initialPosts")

    all_edges: list[Any] = []
    for bucket in ("NewestPosts", "HighlightPosts", "SelectivePosts"):
        bucket_obj = initial_posts.get(bucket)
        if isinstance(bucket_obj, dict) and isinstance(bucket_obj.get("edges"), list):
            all_edges.extend(bucket_obj["edges"])
    return all_edges


def parse_jobs(html_text: str, board: Board) -> list[Job]:
    """Parse Ybox recruitment posts from the current Next.js page or the older state page."""
    posts = _nextjs_posts(html_text) if "self.__next_f" in html_text else _initial_state_posts(html_text)

    jobs: list[Job] = []
    seen_ids: set[str] = set()
    for post in posts:
        if not isinstance(post, dict):
            continue
        raw_id = post.get("_id")
        if not raw_id:
            continue
        post_id = str(raw_id)
        if post_id in seen_ids:
            continue
        seen_ids.add(post_id)

        title = plain_text(post.get("title")) or "N/A"
        job_url = f"https://ybox.vn/tuyen-dung/job-{post_id}"
        description = html_to_text(str(post.get("description") or post.get("content") or ""))
        jobs.append(
            Job(
                provider="ybox",
                board_slug=board.slug,
                source_id=post_id,
                company=_extract_company(title),
                title=title,
                location=_infer_location(title),
                job_url=job_url,
                apply_url=job_url,
                posted_at=_parse_published_at(post.get("publishedAt")),
                description=description,
                provenance={
                    "provider": "ybox",
                    "board_slug": board.slug,
                    "generic_it_source": True,
                },
            )
        )
    return jobs


def fetch(
    board: Board,
    *,
    request_fn: Callable[..., str] = request_text,
) -> list[Job]:
    """Fetch recruitment posts from Ybox."""
    url = str(board.options.get("url") or DEFAULT_URL)
    html_text = request_fn(url, HOSTS, max_bytes=MAX_BOARD_RESPONSE_BYTES)
    return parse_jobs(html_text, board)
