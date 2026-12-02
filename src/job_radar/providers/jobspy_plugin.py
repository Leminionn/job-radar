from __future__ import annotations

import hashlib
import time
from collections.abc import Callable
from datetime import date, datetime, timezone
from typing import Any
from urllib.parse import urlsplit

from job_radar.jd_parser import html_to_text
from job_radar.models import Board, Job
from job_radar.providers.common import optional_text, parse_datetime

DEFAULT_QUERIES = ["software engineer intern", "fresher developer"]


def _load_scrape_jobs() -> Callable[..., Any]:
    try:
        from jobspy import scrape_jobs
    except ImportError as exc:
        raise RuntimeError(
            "python-jobspy is not installed; install with pip install -e '.[jobspy]'"
        ) from exc
    return scrape_jobs


def _clean_cell(value: Any) -> Any:
    if value is None:
        return None
    if type(value).__name__ in {"NAType", "NaTType"}:
        return None
    try:
        if value != value:  # NaN check
            return None
    except Exception:
        return None
    return value


def _safe_https_url(value: Any) -> str | None:
    text = optional_text(_clean_cell(value))
    if not text:
        return None
    try:
        parsed = urlsplit(text)
    except ValueError:
        return None
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
    ):
        return None
    return text


def _parse_posted_at(value: Any) -> datetime | None:
    cleaned = _clean_cell(value)
    if cleaned is None:
        return None
    if isinstance(cleaned, datetime):
        return cleaned if cleaned.tzinfo is not None else cleaned.replace(tzinfo=timezone.utc)
    if isinstance(cleaned, date):
        return datetime(cleaned.year, cleaned.month, cleaned.day, tzinfo=timezone.utc)
    if isinstance(cleaned, str):
        parsed = parse_datetime(cleaned)
        if parsed is not None:
            return parsed
        try:
            return datetime.strptime(cleaned[:10], "%Y-%m-%d").replace(tzinfo=timezone.utc)
        except ValueError:
            return None
    if hasattr(cleaned, "to_pydatetime"):
        dt = cleaned.to_pydatetime()
        if isinstance(dt, datetime):
            return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)
    return None


def _format_compensation(row: dict[str, Any]) -> str | None:
    min_amt = _clean_cell(row.get("min_amount"))
    max_amt = _clean_cell(row.get("max_amount"))
    if min_amt is None and max_amt is None:
        return None
    currency = optional_text(_clean_cell(row.get("currency"))) or ""
    interval = optional_text(_clean_cell(row.get("interval"))) or ""
    if min_amt is not None and max_amt is not None:
        amount = f"{min_amt}-{max_amt}"
    else:
        amount = str(min_amt if min_amt is not None else max_amt)
    parts = [amount, currency, f"/{interval}" if interval else ""]
    return " ".join(p for p in parts if p).strip() or None


def _to_records(df: Any) -> list[dict[str, Any]]:
    if df is None:
        return []
    if isinstance(df, list):
        return [r for r in df if isinstance(r, dict)]
    if hasattr(df, "to_dict"):
        records = df.to_dict("records")
        return [r for r in records if isinstance(r, dict)]
    raise ValueError("JobSpy scraper must return a DataFrame or list of records")


def parse_dataframe(df: Any, board: Board, site: str) -> list[Job]:
    """Convert a JobSpy DataFrame (or list of record dicts) into Job instances."""
    records = _to_records(df)
    jobs: list[Job] = []
    for row in records:
        title = optional_text(_clean_cell(row.get("title")))
        if not title:
            continue
        company = optional_text(_clean_cell(row.get("company"))) or "N/A"
        job_url = _safe_https_url(row.get("job_url")) or _safe_https_url(row.get("job_url_direct"))
        apply_url = _safe_https_url(row.get("job_url_direct")) or job_url

        raw_id = optional_text(_clean_cell(row.get("id")))
        if raw_id:
            source_id = raw_id
        elif job_url:
            source_id = hashlib.sha256(job_url.encode("utf-8")).hexdigest()[:16]
        else:
            digest = hashlib.sha256(f"{site}:{company}:{title}".encode("utf-8")).hexdigest()[:16]
            source_id = f"{site}-{digest}"

        raw_remote = _clean_cell(row.get("is_remote"))
        remote = raw_remote if isinstance(raw_remote, bool) else None

        raw_desc = _clean_cell(row.get("description"))
        description = ""
        if isinstance(raw_desc, str) and raw_desc.strip():
            description = html_to_text(raw_desc) if "<" in raw_desc and ">" in raw_desc else raw_desc.strip()

        jobs.append(
            Job(
                provider="jobspy",
                board_slug=board.slug,
                source_id=source_id,
                company=company,
                title=title,
                location=optional_text(_clean_cell(row.get("location"))),
                remote=remote,
                workplace_type=optional_text(_clean_cell(row.get("work_from_home_type"))),
                job_url=job_url,
                apply_url=apply_url,
                posted_at=_parse_posted_at(row.get("date_posted")),
                employment_type=optional_text(_clean_cell(row.get("job_type"))),
                compensation=_format_compensation(row),
                description=description,
                provenance={
                    "provider": "jobspy",
                    "board_slug": board.slug,
                    "site": site,
                },
            )
        )
    return jobs


def fetch(
    board: Board,
    *,
    scrape_fn: Callable[..., Any] | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> list[Job]:
    """Fetch jobs via python-jobspy without proxies, isolating per-query errors."""
    if scrape_fn is None:
        scrape_fn = _load_scrape_jobs()

    site = str(board.options.get("site") or board.slug).strip().lower()
    queries = list(board.options.get("queries") or DEFAULT_QUERIES)
    location = str(board.options.get("location") or "Ho Chi Minh City, Vietnam")
    results_wanted = int(board.options.get("results_wanted", 15))
    hours_old = int(board.options.get("hours_old", 168))
    country_indeed = str(
        board.options.get("country_indeed") or board.options.get("country") or "Vietnam"
    )
    delay_seconds = float(board.options.get("delay_seconds", 0.5))

    jobs: list[Job] = []
    seen_keys: set[str] = set()
    succeeded = 0
    errors: list[str] = []

    for index, query in enumerate(queries):
        if index > 0 and delay_seconds > 0:
            sleep(delay_seconds)
        query_str = str(query)
        try:
            df = scrape_fn(
                site_name=[site],
                search_term=query_str,
                google_search_term=f"{query_str} {location}",
                location=location,
                results_wanted=results_wanted,
                hours_old=hours_old,
                country_indeed=country_indeed,
                linkedin_fetch_description=bool(
                    board.options.get("linkedin_fetch_description", False)
                ),
            )
            parsed = parse_dataframe(df, board, site)
            df_errors = getattr(df, "attrs", {}).get("errors") if hasattr(df, "attrs") else None
            if not parsed and isinstance(df_errors, dict) and df_errors:
                errors.append(f"{query_str}: {df_errors}")
                continue
        except Exception as exc:
            errors.append(f"{query_str}: {exc}")
            continue

        succeeded += 1
        for job in parsed:
            dedupe_key = job.job_url or job.source_id
            if dedupe_key in seen_keys or job.source_id in seen_keys:
                continue
            seen_keys.add(job.source_id)
            if job.job_url:
                seen_keys.add(job.job_url)
            jobs.append(job)

    if succeeded == 0 and errors:
        raise RuntimeError(f"JobSpy ({site}) failed for all queries: {'; '.join(errors)}")
    return jobs
