from __future__ import annotations

import json
import time
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Any

from job_radar.http import MAX_BOARD_RESPONSE_BYTES, FetchError, request_json, request_text
from job_radar.jd_parser import html_to_text
from job_radar.models import Board, Job
from job_radar.providers.common import optional_text, parse_datetime, plain_text, required_text

UIT_HOSTS = {"forum.uit.edu.vn"}
UIT_CATEGORY_URL = "https://forum.uit.edu.vn/c/ho-tro-doi-song/viec-lam-thuc-tap/32.json"

FIT_HCMUS_HOSTS = {"www.fit.hcmus.edu.vn"}
FIT_HCMUS_URL = "https://www.fit.hcmus.edu.vn/vn/Default.aspx?tabid=265"

HCMUTE_HOSTS = {"api.hcmute.edu.vn"}
HCMUTE_PORTS: set[int | None] = {8443}
HCMUTE_URL = (
    "https://api.hcmute.edu.vn:8443/viec-lam/rest/thong-tin-tuyen-dung/paging"
    "?page=0&size=100&search=&sort=&column="
)

ICT = timezone(timedelta(hours=7))


def parse_uit_topics(payload: Any, board: Board) -> list[Job]:
    """Parse UIT Forum Discourse category JSON into Job instances."""
    if not isinstance(payload, dict) or not isinstance(payload.get("topic_list"), dict):
        raise ValueError("UIT Forum response must contain topic_list")
    topics = payload["topic_list"].get("topics")
    if not isinstance(topics, list):
        raise ValueError("UIT Forum topic_list must contain a topics list")
    jobs: list[Job] = []
    for topic in topics:
        if not isinstance(topic, dict) or topic.get("pinned"):
            continue
        if topic.get("id") is None:
            raise ValueError("UIT Forum topic is missing id")
        topic_id = str(topic["id"])
        slug = optional_text(topic.get("slug")) or "topic"
        title = required_text(plain_text(topic.get("title")), "title")
        job_url = f"https://forum.uit.edu.vn/t/{slug}/{topic_id}"
        jobs.append(
            Job(
                provider="uit_forum",
                board_slug=board.slug,
                source_id=topic_id,
                company="N/A",
                title=title,
                location="Ho Chi Minh City",
                job_url=job_url,
                apply_url=job_url,
                posted_at=parse_datetime(topic.get("created_at")),
                provenance={
                    "provider": "uit_forum",
                    "board_slug": board.slug,
                    "generic_it_source": True,
                },
            )
        )
    return jobs


def parse_uit_topic_description(payload: Any) -> str:
    """Extract the opening post HTML as plain text from a Discourse topic JSON."""
    if not isinstance(payload, dict):
        return ""
    posts = payload.get("post_stream", {}).get("posts", [])
    if not isinstance(posts, list) or not posts or not isinstance(posts[0], dict):
        return ""
    return html_to_text(str(posts[0].get("cooked") or ""))


def fetch_uit_forum(
    board: Board,
    *,
    request_fn: Callable[..., object] = request_json,
    sleep: Callable[[float], None] = time.sleep,
) -> list[Job]:
    """Fetch UIT Forum recruitment topics and optionally hydrate up to 10 newest topic JSONs."""
    max_pages = max(1, int(board.options.get("max_pages", 2)))
    max_topic_fetches = max(0, int(board.options.get("max_topic_fetches", 10)))
    delay_seconds = float(board.options.get("delay_seconds", 0.5))

    jobs: list[Job] = []
    seen_ids: set[str] = set()
    for page in range(max_pages):
        if page > 0 and delay_seconds > 0:
            sleep(delay_seconds)
        url = UIT_CATEGORY_URL + (f"?page={page}" if page else "")
        payload = request_fn(url, UIT_HOSTS, max_bytes=MAX_BOARD_RESPONSE_BYTES)
        page_jobs = parse_uit_topics(payload, board)
        if not page_jobs:
            break
        for job in page_jobs:
            if job.source_id not in seen_ids:
                seen_ids.add(job.source_id)
                jobs.append(job)

    if max_topic_fetches > 0 and jobs:
        newest = sorted(
            jobs,
            key=lambda j: j.posted_at or datetime.min.replace(tzinfo=timezone.utc),
            reverse=True,
        )
        for index, job in enumerate(newest[:max_topic_fetches]):
            if index > 0 and delay_seconds > 0:
                sleep(delay_seconds)
            topic_url = f"https://forum.uit.edu.vn/t/{job.source_id}.json"
            try:
                topic_payload = request_fn(topic_url, UIT_HOSTS, max_bytes=MAX_BOARD_RESPONSE_BYTES)
            except (FetchError, ValueError):
                continue
            description = parse_uit_topic_description(topic_payload)
            if description:
                job.description = description
    return jobs


def parse_fit_hcmus_response(text: str, board: Board) -> list[Job]:
    """Parse FIT HCMUS getPosts response (stripping any trailing HTML fragment)."""
    cleaned = text.lstrip("\ufeff")
    cut = cleaned.find("<div")
    raw_json = cleaned[:cut] if cut > 0 else cleaned
    try:
        data = json.loads(raw_json)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid FIT HCMUS JSON response: {exc}") from exc
    if not isinstance(data, dict) or data.get("Status") != "OK":
        raise ValueError("FIT HCMUS response Status is not OK")
    results = data.get("Results")
    posts = results.get("Posts") if isinstance(results, dict) else None
    if not isinstance(posts, list):
        raise ValueError("FIT HCMUS response missing Results.Posts list")

    jobs: list[Job] = []
    for post in posts:
        if not isinstance(post, dict) or post.get("PostID") is None:
            raise ValueError("FIT HCMUS post entry is missing PostID")
        post_id = str(post["PostID"])
        title = required_text(plain_text(post.get("PostTitle")), "PostTitle")
        details_url = optional_text(post.get("PostDetailsUrl")) or ""
        if details_url.startswith("https://"):
            job_url = details_url
        else:
            job_url = "https://www.fit.hcmus.edu.vn" + details_url
        raw_date = optional_text(post.get("LastUpdate"))
        posted_at = None
        if raw_date:
            try:
                posted_at = datetime.fromisoformat(raw_date[:19]).replace(tzinfo=ICT)
            except ValueError:
                posted_at = parse_datetime(raw_date)
        summary = html_to_text(str(post.get("PostSummary") or post.get("Summary") or ""))
        jobs.append(
            Job(
                provider="fit_hcmus",
                board_slug=board.slug,
                source_id=post_id,
                company="N/A",
                title=title,
                location="Ho Chi Minh City",
                job_url=job_url,
                apply_url=job_url,
                posted_at=posted_at,
                description=summary,
                provenance={
                    "provider": "fit_hcmus",
                    "board_slug": board.slug,
                    "generic_it_source": True,
                },
            )
        )
    return jobs


def fetch_fit_hcmus(
    board: Board,
    *,
    request_fn: Callable[..., str] = request_text,
) -> list[Job]:
    """Fetch FIT HCMUS recruitment posts via multipart getPosts POST."""
    boundary = "----jobradar" + str(int(time.time()))
    payload_json = json.dumps(
        {
            "CategoryId": int(board.options.get("category_id", 9)),
            "PageSize": int(board.options.get("page_size", 30)),
            "PageIndex": 1,
            "Keyword": "",
        }
    )
    body = (
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="action"\r\n\r\n'
        "getPosts\r\n"
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="data"\r\n\r\n'
        f"{payload_json}\r\n"
        f"--{boundary}--\r\n"
    ).encode("utf-8")
    headers = {
        "Content-Type": f"multipart/form-data; boundary={boundary}",
        "X-OFFICIAL-REQUEST": "TRUE",
        "Accept": "application/json, text/plain, */*",
    }
    response_text = request_fn(
        FIT_HCMUS_URL,
        FIT_HCMUS_HOSTS,
        method="POST",
        data=body,
        headers=headers,
        timeout=30.0,
        max_bytes=MAX_BOARD_RESPONSE_BYTES,
    )
    return parse_fit_hcmus_response(response_text, board)


def _hcmute_company(item: dict[str, Any]) -> str:
    employer = item.get("nhaTuyenDung")
    if isinstance(employer, dict):
        name = employer.get("tenCongTy") or employer.get("tenNhaTuyenDung")
        if name:
            return plain_text(str(name)) or "N/A"
    brief = item.get("nhaTuyenDungSoLuoc")
    if isinstance(brief, dict) and brief.get("tenCongTy"):
        return plain_text(str(brief.get("tenCongTy"))) or "N/A"
    return "N/A"


def parse_hcmute_jobs(payload: Any, board: Board) -> list[Job]:
    """Parse HCMUTE Career Hub paging API payload, filtering for Ho Chi Minh City."""
    if not isinstance(payload, dict) or not isinstance(payload.get("content"), list):
        raise ValueError("HCMUTE response must contain a content list")
    jobs: list[Job] = []
    for item in payload["content"]:
        if not isinstance(item, dict) or item.get("id") is None:
            raise ValueError("HCMUTE entry is missing id")
        workplace = item.get("noiLamViec") if isinstance(item.get("noiLamViec"), dict) else {}
        province = workplace.get("tinhThanh") if isinstance(workplace.get("tinhThanh"), dict) else {}
        city = str(province.get("tenTinhThanh") or "").strip()
        if city and "Hồ Chí Minh" not in city and "ho chi minh" not in city.lower():
            continue
        job_id = str(item["id"])
        title = required_text(plain_text(item.get("tenCongViec")), "tenCongViec")
        job_url = f"https://careerhub.hcmute.edu.vn/get-jobs/{job_id}"
        desc_parts = [
            html_to_text(str(item.get(field) or ""))
            for field in ("moTaCongViec", "yeuCauCongViec", "phucLoi")
        ]
        description = "\n\n".join(part for part in desc_parts if part)
        provenance: dict[str, Any] = {
            "provider": "hcmute",
            "board_slug": board.slug,
            "generic_it_source": True,
        }
        exp_dt = parse_datetime(item.get("ngayHetHan")) or parse_datetime(item.get("hanNopHoSo"))
        if exp_dt is not None:
            provenance["deadline_at"] = exp_dt.date().isoformat()
        jobs.append(
            Job(
                provider="hcmute",
                board_slug=board.slug,
                source_id=job_id,
                company=_hcmute_company(item),
                title=title,
                location=city or "Ho Chi Minh City",
                job_url=job_url,
                apply_url=job_url,
                posted_at=parse_datetime(item.get("ngayDang")),
                description=description,
                provenance=provenance,
            )
        )
    return jobs


def fetch_hcmute(
    board: Board,
    *,
    request_fn: Callable[..., object] = request_json,
) -> list[Job]:
    """Fetch HCMUTE Career Hub jobs via HTTPS port 8443."""
    payload = request_fn(
        HCMUTE_URL,
        HCMUTE_HOSTS,
        headers={"Origin": "https://careerhub.hcmute.edu.vn"},
        timeout=40.0,
        max_bytes=MAX_BOARD_RESPONSE_BYTES,
        allowed_ports=HCMUTE_PORTS,
    )
    return parse_hcmute_jobs(payload, board)
