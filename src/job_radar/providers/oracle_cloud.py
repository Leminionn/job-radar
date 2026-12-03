from __future__ import annotations

from typing import Any
from urllib.parse import quote, urlsplit

from job_radar.http import MAX_BOARD_RESPONSE_BYTES, request_json
from job_radar.models import Board, Job
from job_radar.providers.common import optional_text, parse_datetime, plain_text, required_text

HOSTS = {".oraclecloud.com"}
DEFAULT_LIMIT = 50


def _validate_host(raw_host: Any) -> str:
    host = optional_text(raw_host)
    if not host:
        raise ValueError("Oracle Cloud board is missing options.host")
    host = host.lower()
    parsed = urlsplit(f"https://{host}")
    if (
        parsed.hostname != host
        or parsed.port is not None
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path not in ("", "/")
        or not host.endswith(".oraclecloud.com")
        or len(host) <= len(".oraclecloud.com")
    ):
        raise ValueError(f"Invalid Oracle Cloud host: {raw_host!r}")
    return host


def _workplace_flags(code: str | None) -> tuple[bool | None, str | None]:
    if not code:
        return None, None
    upper = code.upper()
    if upper == "REMOTE":
        return True, "Remote"
    if upper in {"ONSITE", "ON_SITE"}:
        return False, "On-site"
    if upper == "HYBRID":
        return False, "Hybrid"
    return None, code


def parse_jobs(
    payload: Any,
    board: Board,
    *,
    host: str | None = None,
) -> list[Job]:
    """Parse Oracle Cloud HCM recruitingCEJobRequisitions payload into Job objects."""
    if not isinstance(payload, dict) or not isinstance(payload.get("items"), list):
        raise ValueError("Oracle Cloud response must contain an items list")
    items = payload["items"]
    if not items:
        return []
    first = items[0]
    if not isinstance(first, dict) or not isinstance(first.get("requisitionList"), list):
        raise ValueError("Oracle Cloud items[0] must contain a requisitionList list")

    options = board.options if isinstance(board.options, dict) else {}
    resolved_host = _validate_host(host if host is not None else options.get("host"))
    site_number = required_text(board.slug, "slug")
    encoded_site = quote(site_number, safe="")

    jobs: list[Job] = []
    for item in first["requisitionList"]:
        if not isinstance(item, dict) or item.get("Id") is None:
            raise ValueError("Oracle Cloud requisition is missing its Id")
        req_id = str(item["Id"]).strip()
        if not req_id:
            raise ValueError("Oracle Cloud requisition is missing its Id")

        workplace_code = optional_text(item.get("WorkplaceTypeCode")) or optional_text(
            item.get("WorkplaceType")
        )
        remote, workplace_type = _workplace_flags(workplace_code)
        location = optional_text(item.get("PrimaryLocation"))
        job_url = (
            f"https://{resolved_host}/hcmUI/CandidateExperience/en/sites/"
            f"{encoded_site}/job/{quote(req_id, safe='')}"
        )

        desc_parts: list[str] = []
        for field in ("ShortDescriptionStr", "ExternalResponsibilitiesStr", "ExternalQualificationsStr"):
            text = plain_text(item.get(field))
            if text:
                desc_parts.append(text)
        if not desc_parts:
            for label, key in (
                ("Job Family", "JobFamily"),
                ("Job Function", "JobFunction"),
                ("Location", "PrimaryLocation"),
            ):
                val = optional_text(item.get(key))
                if val:
                    desc_parts.append(f"{label}: {val}")

        employment_type = optional_text(item.get("ContractType")) or optional_text(
            item.get("JobSchedule")
        )
        provenance: dict[str, Any] = {
            "provider": "oracle_cloud",
            "board_slug": board.slug,
            "host": resolved_host,
        }
        end_dt = parse_datetime(item.get("PostingEndDate"))
        if end_dt is not None:
            provenance["deadline_at"] = end_dt.date().isoformat()
        jobs.append(
            Job(
                provider="oracle_cloud",
                board_slug=board.slug,
                source_id=req_id,
                company=board.company,
                title=required_text(item.get("Title"), "Title"),
                location=location,
                remote=remote,
                workplace_type=workplace_type,
                job_url=job_url,
                apply_url=job_url,
                posted_at=parse_datetime(item.get("PostedDate")),
                employment_type=employment_type,
                description="\n".join(desc_parts),
                provenance=provenance,
            )
        )
    return jobs


def fetch(board: Board) -> list[Job]:
    """Fetch public job requisitions from an Oracle Cloud HCM recruiting endpoint."""
    options = board.options if isinstance(board.options, dict) else {}
    host = _validate_host(options.get("host"))
    site_number = quote(required_text(board.slug, "slug"), safe="")
    limit = max(1, min(100, int(options.get("limit", DEFAULT_LIMIT))))
    url = (
        f"https://{host}/hcmRestApi/resources/latest/recruitingCEJobRequisitions"
        f"?onlyData=true&expand=requisitionList.secondaryLocations"
        f"&finder=findReqs;siteNumber={site_number},limit={limit},offset=0"
    )
    payload = request_json(url, HOSTS, max_bytes=MAX_BOARD_RESPONSE_BYTES)
    return parse_jobs(payload, board, host=host)
