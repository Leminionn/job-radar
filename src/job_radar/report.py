from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from html import escape
from pathlib import Path
from urllib.parse import quote, urlsplit

from job_radar.models import FitResult
from job_radar.providers.common import plain_text
from job_radar.scoring import score_job
from job_radar.storage import Store, job_from_row

MAX_COMPENSATION_LENGTH = 180
DEFAULT_MANUAL_LINKS: list[dict[str, str]] = [
    {
        "name": "HCMIU Tuyển dụng",
        "url": "https://hcmiu.edu.vn/tin-tuc-su-kien/tin-tuyen-dung/",
        "note": "JS cookie challenge; check thủ công",
    },
    {
        "name": "HCMUT Tuyển dụng",
        "url": "https://hcmut.edu.vn/tuyen-dung",
        "note": "Cổng thông tin tuyển dụng ĐH Bách Khoa TP.HCM",
    },
    {
        "name": "TopCV HCMC Fresher/Intern",
        "url": "https://www.topcv.vn/tim-viec-lam-fresher-it-tai-ho-chi-minh",
        "note": "Cloudflare bảo vệ; check thủ công",
    },
    {
        "name": "LinkedIn HCMC Intern/Entry fallback",
        "url": "https://www.linkedin.com/jobs/search/?keywords=software+engineer+intern+OR+fresher&location=Ho+Chi+Minh+City&f_E=1%2C2",
        "note": "Link tìm kiếm trực tiếp phòng khi JobSpy bị rate-limit",
    },
]


def _md(value: object) -> str:
    text = escape(str(value), quote=False)
    return text.replace("\\", "\\\\").replace("|", "\\|").replace("`", "\\`").replace(
        "[", "\\["
    ).replace("]", "\\]").replace("\n", " ")


def _link(value: str | None, label: str) -> str:
    if not value:
        return "Not provided"
    try:
        parsed = urlsplit(value)
    except ValueError:
        return "Invalid URL"
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        return "Unverified URL"
    safe_url = quote(value, safe=":/?#[]@!$&'*+,;=%")
    return f"[{_md(label)}](<{safe_url}>)"


def _display_fit(result: FitResult) -> str:
    if result.score is None:
        return "Unknown"
    return f"{result.score}/100 ({result.disposition})"


def _display_flags(flags: list[str]) -> str:
    labels: list[str] = []
    if "paid" in flags:
        labels.append("💰 có lương")
    if "convert" in flags:
        labels.append("🎯 chuyển chính thức")
    if "talent_program" in flags:
        labels.append("⭐ Talent")
    return ", ".join(labels) if labels else "-"


def _compensation_summary(value: object) -> str:
    text = plain_text(value)
    if len(text) > MAX_COMPENSATION_LENGTH:
        text = text[: MAX_COMPENSATION_LENGTH - 3].rstrip() + "..."
    return text


def _append_job_table(
    lines: list[str],
    entries: list[tuple[int, FitResult, sqlite3.Row]],
    demo: bool,
    empty_message: str,
) -> None:
    if not entries:
        lines.append(empty_message)
        return
    lines.extend(
        [
            "| Fit | Exp | Deadline | Flags | Role | Company | Location | Work mode | Type | Posted | Seen locally | Source | Lifecycle | Apply |",
            "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
        ]
    )
    for _, fit, row in entries[:50]:
        posted = f"{row['posted_at']} (source-provided; unverified)" if row["posted_at"] else "Unknown"
        work_mode = row["workplace_type"] or (
            "Remote-compatible" if row["remote"] == 1 else "On-site" if row["remote"] == 0 else "Unknown"
        )
        lifecycle = "stale (absent from 3 successful scans)" if row["stale"] else "active"
        marker = "DEMO · " if demo else ""
        lines.append(
            "| "
            + " | ".join(
                (
                    _md(_display_fit(fit)),
                    _md(fit.experience_label or "Unknown"),
                    _md(fit.deadline_label or "-"),
                    _md(_display_flags(fit.flags)),
                    _md(marker + row["title"]),
                    _md(row["company"]),
                    _md(row["location"] or "Unknown"),
                    _md(work_mode),
                    _md(row["employment_type"] or "Unknown"),
                    _md(posted),
                    _md(f"first: {row['first_seen']}; last: {row['source_last_seen']}"),
                    _md(row["source_labels"] or "Unknown"),
                    _md(lifecycle),
                    _link(
                        row["apply_url"] or row["job_url"],
                        "Apply" if row["apply_url"] else "Job page",
                    ),
                )
            )
            + " |"
        )
        lines.append(f"\n  Reasons: {_md('; '.join(fit.reasons))}")
        if row["compensation"]:
            lines.append(
                f"\n  Compensation (source-provided): {_md(_compensation_summary(row['compensation']))}"
            )


def render_report(
    store: Store,
    profile: dict[str, object],
    demo: bool = False,
    manual_links: list[dict[str, str]] | None = None,
) -> str:
    jobs = store.jobs()
    tier1: list[tuple[int, FitResult, sqlite3.Row]] = []
    tier2: list[tuple[int, FitResult, sqlite3.Row]] = []
    excluded_exp: list[tuple[int, FitResult, sqlite3.Row]] = []
    expired_count = 0

    now = datetime.now(timezone.utc)
    for row in jobs:
        result = score_job(job_from_row(row), profile, now=now)
        entry = (result.score if result.score is not None else -1, result, row)
        if result.disposition == "matched" or (result.tier == "tier1" and result.disposition != "excluded"):
            tier1.append(entry)
        elif result.disposition == "review_jd" or result.tier == "tier2":
            tier2.append(entry)
        elif result.disposition == "excluded_experience":
            excluded_exp.append(entry)
        elif result.disposition == "expired":
            expired_count += 1

    for bucket in (tier1, tier2, excluded_exp):
        bucket.sort(
            key=lambda entry: (entry[0], entry[2]["posted_at"] or "", entry[2]["last_seen"]),
            reverse=True,
        )

    highlights = [
        entry
        for entry in (tier1 + tier2)
        if any(flag in entry[1].flags for flag in ("paid", "convert", "talent_program"))
    ]

    heading = "Job Radar VN - synthetic demo results" if demo else "Job Radar VN - job digest"
    lines = [
        f"# {heading}",
        "",
        f"Generated: {now.isoformat()}",
        "",
        (
            f"Summary: {len(tier1)} Tier 1 (Khớp rõ) | "
            f"{len(tier2)} Tier 2 (Cần xem JD) | "
            f"{len(excluded_exp)} Excluded by Experience | "
            f"{expired_count} Expired/Old | "
            f"{len(jobs)} total stored"
        ),
        "",
        "> Scores are deterministic guidance, not a hiring prediction. Missing source data is shown as unknown.",
        "",
        "## Priority highlights (💰 có lương / 🎯 chuyển chính thức)",
        "",
    ]
    if not highlights:
        lines.append("No priority-flagged matches in this scan.")
    else:
        for _, fit, row in highlights[:15]:
            link_md = _link(row["apply_url"] or row["job_url"], "Apply" if row["apply_url"] else "Job page")
            deadline_part = f" | {_md(fit.deadline_label)}" if fit.deadline_label else ""
            lines.append(
                f"- **{_md(row['title'])}** — {_md(row['company'])} "
                f"({_md(_display_flags(fit.flags))} | Fit {_md(_display_fit(fit))} | "
                f"Exp: {_md(fit.experience_label or 'Unknown')}{deadline_part}) — {link_md}"
            )

    lines.extend(["", "## Tier 1 (Khớp rõ)", ""])
    _append_job_table(lines, tier1, demo, "No Tier 1 matches in this scan.")

    lines.extend(["", "## Tier 2 (Cần xem JD)", ""])
    _append_job_table(lines, tier2, demo, "No Tier 2 (Cần xem JD) matches in this scan.")

    lines.extend(["", "## Excluded by Experience", ""])
    if not excluded_exp:
        lines.append("No roles excluded by experience threshold.")
    else:
        lines.extend(
            [
                "| Role | Company | Experience | Reason | Source | Link |",
                "| --- | --- | --- | --- | --- | --- |",
            ]
        )
        for _, fit, row in excluded_exp[:50]:
            lines.append(
                "| "
                + " | ".join(
                    (
                        _md(row["title"]),
                        _md(row["company"]),
                        _md(fit.experience_label or "Unknown"),
                        _md("; ".join(fit.reasons)),
                        _md(row["source_labels"] or "Unknown"),
                        _link(row["apply_url"] or row["job_url"], "Job page"),
                    )
                )
                + " |"
            )

    lines.extend(["", "## Source health", "", "| Provider / board | Status | Last success | Jobs | Error |", "| --- | --- | --- | ---: | --- |"])
    health = store.health()
    if not health:
        lines.append("| None | Not scanned | Unknown | 0 | No sources configured |")
    for row in health:
        lines.append(
            "| "
            + " | ".join(
                (
                    _md(f"{row['provider']}/{row['board_slug']} ({row['company']})"),
                    _md(row["status"]),
                    _md(row["last_success"] or "Unknown"),
                    _md(row["last_job_count"] if row["last_job_count"] is not None else "Unknown"),
                    _md(row["last_error"] or "None"),
                )
            )
            + " |"
        )

    links = DEFAULT_MANUAL_LINKS if manual_links is None else manual_links
    lines.extend(["", "## Manual links", ""])
    if not links:
        lines.append("No manual links configured.")
    else:
        for item in links:
            name = item.get("name") or "Link"
            url = item.get("url")
            note = item.get("note")
            note_suffix = f" — {_md(note)}" if note else ""
            lines.append(f"- {_link(url, name)}{note_suffix}")

    lines.extend(
        [
            "",
            "Only public ATS and job-board data is displayed. The report omits full job descriptions and personal profile data.",
            "",
        ]
    )
    return "\n".join(lines)


def write_report(
    store: Store,
    profile: dict[str, object],
    path: Path,
    demo: bool = False,
    manual_links: list[dict[str, str]] | None = None,
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render_report(store, profile, demo=demo, manual_links=manual_links), encoding="utf-8")
