from __future__ import annotations

import html
import json
import os
import sqlite3
import time
import uuid
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote, urlsplit

from job_radar.http import FetchError, request_json
from job_radar.models import FitResult
from job_radar.scoring import score_job
from job_radar.storage import Store, job_from_row

TELEGRAM_HOSTS = {"api.telegram.org"}
MAX_MESSAGE_LENGTH = 3900
DEFAULT_MAX_MESSAGES = 12
PART_PREFIX_RESERVE = 12
ICT_TZ = timezone(timedelta(hours=7))


class NotificationError(RuntimeError):
    pass


def _token_url(token: str, method: str) -> str:
    if not token or len(token) > 256 or any(char.isspace() for char in token):
        raise NotificationError("Telegram bot token is missing or invalid")
    return f"https://api.telegram.org/bot{quote(token, safe=':')}/{method}"


def get_bot_token() -> str:
    return os.environ.get("JOB_RADAR_TELEGRAM_BOT_TOKEN", "").strip()


def get_chat_id() -> str:
    return os.environ.get("JOB_RADAR_TELEGRAM_CHAT_ID", "").strip()


def discover_chats(token: str) -> list[tuple[str, str]]:
    response = request_json(
        _token_url(token, "getUpdates") + "?limit=100&timeout=0",
        TELEGRAM_HOSTS,
        retries=0,
        max_bytes=200_000,
    )
    if not isinstance(response, dict) or response.get("ok") is not True:
        raise NotificationError("Telegram did not return chat updates; send /start to the bot and try again")
    updates = response.get("result")
    if not isinstance(updates, list):
        raise NotificationError("Telegram returned an invalid updates response")
    chats: dict[str, str] = {}
    for update in updates:
        if not isinstance(update, dict):
            continue
        message = update.get("message") or update.get("channel_post")
        chat = message.get("chat") if isinstance(message, dict) else None
        if isinstance(chat, dict) and chat.get("id") is not None:
            chats[str(chat["id"])] = str(chat.get("type") or "unknown")
    return sorted(chats.items())


def _validate_chat_id(chat_id: str) -> None:
    if not chat_id or len(chat_id) > 256 or any(char.isspace() for char in chat_id):
        raise NotificationError("Telegram chat ID is missing or invalid")


def send_telegram(
    token: str,
    chat_id: str,
    message: str,
    *,
    parse_mode: str | None = None,
    disable_web_page_preview: bool = True,
) -> None:
    _validate_chat_id(chat_id)
    payload: dict[str, object] = {
        "chat_id": chat_id,
        "text": message,
        "disable_web_page_preview": disable_web_page_preview,
    }
    if parse_mode:
        payload["parse_mode"] = parse_mode
    response = request_json(
        _token_url(token, "sendMessage"),
        TELEGRAM_HOSTS,
        method="POST",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        retries=0,
        max_bytes=200_000,
    )
    if not isinstance(response, dict) or response.get("ok") is not True:
        raise NotificationError("Telegram rejected the message; check the bot, chat ID, and bot permissions")


def send_telegram_document(
    token: str,
    chat_id: str,
    file_path: Path,
    caption: str = "",
) -> None:
    _validate_chat_id(chat_id)
    file_bytes = file_path.read_bytes()
    safe_name = file_path.name.replace('"', "_").replace("\r", "").replace("\n", "") or "report.md"
    boundary = f"----JobRadarBoundary{uuid.uuid4().hex}"
    parts: list[bytes] = []

    def _add_field(name: str, value: str) -> None:
        parts.append(
            (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="{name}"\r\n\r\n'
                f"{value}\r\n"
            ).encode("utf-8")
        )

    _add_field("chat_id", chat_id)
    if caption:
        _add_field("caption", caption[:1024])
    parts.append(
        (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="document"; filename="{safe_name}"\r\n'
            f"Content-Type: text/markdown; charset=utf-8\r\n\r\n"
        ).encode("utf-8")
        + file_bytes
        + b"\r\n"
    )
    parts.append(f"--{boundary}--\r\n".encode("utf-8"))
    body = b"".join(parts)

    response = request_json(
        _token_url(token, "sendDocument"),
        TELEGRAM_HOSTS,
        method="POST",
        data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        retries=0,
        max_bytes=200_000,
    )
    if not isinstance(response, dict) or response.get("ok") is not True:
        raise NotificationError("Telegram rejected the document; check the bot, chat ID, and bot permissions")


def send_daily_digest(
    store: Store,
    profile: dict[str, object],
    token: str,
    chat_id: str,
    source_errors: bool = False,
    report_url: str | None = None,
    min_score: int = 60,
    now: datetime | None = None,
    mode: str = "daily",
    report_path: Path | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> tuple[bool, int]:
    if mode not in {"daily", "on-new"}:
        raise NotificationError(f"Unsupported notification mode: {mode}")
    local_now = now.astimezone() if now else datetime.now().astimezone()
    run_date = local_now.date().isoformat()
    if mode == "daily" and store.daily_notification_sent(run_date):
        return False, 0

    tier1: list[tuple[FitResult, sqlite3.Row]] = []
    tier2: list[tuple[FitResult, sqlite3.Row]] = []
    scoring_time = now or datetime.now(timezone.utc)
    for row in store.pending_notification_jobs():
        fit = score_job(job_from_row(row), profile, now=scoring_time)
        if fit.disposition == "matched" and fit.score is not None and fit.score >= min_score:
            tier1.append((fit, row))
        elif fit.disposition == "review_jd":
            tier2.append((fit, row))

    tier1.sort(
        key=lambda pair: (pair[0].score or 0, pair[1]["posted_at"] or "", pair[1]["last_seen"]),
        reverse=True,
    )
    tier2.sort(
        key=lambda pair: (pair[0].score or 0, pair[1]["posted_at"] or "", pair[1]["last_seen"]),
        reverse=True,
    )

    if mode == "on-new" and not tier1 and not tier2:
        return False, 0
    if not token:
        raise NotificationError("Set JOB_RADAR_TELEGRAM_BOT_TOKEN in the environment or GitHub Actions secrets")
    if not chat_id:
        raise NotificationError("Set JOB_RADAR_TELEGRAM_CHAT_ID in the environment or GitHub Actions secrets")

    all_matches = tier1 + tier2
    messages, delivered_keys = _build_messages(
        tier1,
        tier2,
        run_date,
        mode=mode,
        source_errors=source_errors,
        report_url=report_url,
        reference=scoring_time,
    )
    for index, message in enumerate(messages):
        if index > 0:
            sleep(0.3)
        send_telegram(
            token,
            chat_id,
            message,
            parse_mode="HTML",
            disable_web_page_preview=True,
        )
    store.record_daily_notification(run_date, delivered_keys)

    if report_path is not None and report_path.is_file() and all_matches:
        try:
            send_telegram_document(
                token,
                chat_id,
                report_path,
                caption=f"Job Radar VN ({run_date}) — full report ({len(all_matches)} jobs)",
            )
        except (FetchError, NotificationError, OSError):
            pass

    return True, len(delivered_keys)


send_notifications = send_daily_digest


def _clean(value: object, max_length: int = 120) -> str:
    text = " ".join(str(value).split())
    return text[:max_length] if text else "Unknown"


def _html(value: object) -> str:
    return html.escape(str(value), quote=True)


def _safe_link(value: str | None) -> str:
    if not value:
        return "Apply link unavailable"
    try:
        parsed = urlsplit(value)
    except ValueError:
        return "Apply link unavailable"
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        return "Apply link unavailable"
    return quote(value, safe=":/?#[]@!$&'*+,;=%")[:500]


def _badges(fit: FitResult) -> str:
    icons: list[str] = []
    if "paid" in fit.flags:
        icons.append("💰")
    if "convert" in fit.flags:
        icons.append("🎯")
    return (" " + "".join(icons)) if icons else ""


def _source_label(row: sqlite3.Row) -> str:
    if "source_labels" in row.keys() and row["source_labels"]:
        return _clean(row["source_labels"], max_length=60)
    return "Unknown"


def _posted_label(posted_at: str | None, reference: datetime) -> str:
    if not posted_at:
        return ""
    try:
        parsed = datetime.fromisoformat(posted_at.replace("Z", "+00:00"))
    except ValueError:
        return ""
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    ref_utc = reference if reference.tzinfo is not None else reference.replace(tzinfo=timezone.utc)
    days_ago = (ref_utc.astimezone(ICT_TZ).date() - parsed.astimezone(ICT_TZ).date()).days
    if days_ago <= 0:
        return "📅 Hôm nay"
    if days_ago <= 6:
        return f"📅 {days_ago}d ago"
    return f"📅 {parsed.astimezone(ICT_TZ).strftime('%d/%m')}"


def _format_tier1_entry(
    index: int, fit: FitResult, row: sqlite3.Row, reference: datetime
) -> str:
    link = _safe_link(row["apply_url"] or row["job_url"])
    title_html = _html(_clean(row["title"]))
    if link != "Apply link unavailable":
        title_part = f'<a href="{_html(link)}"><b>{title_html}</b></a>'
    else:
        title_part = f"<b>{title_html}</b>"
    company_html = _html(_clean(row["company"]))
    meta_parts = [
        f"Fit: {fit.score}/100",
        _html(_clean(fit.experience_label or "Unknown", 40)),
        _html(_source_label(row)),
        _html(_clean(row["location"] or "Location unknown", 40)),
    ]
    posted_lbl = _posted_label(row["posted_at"], reference)
    if posted_lbl:
        meta_parts.append(_html(posted_lbl))
    if fit.deadline_label:
        meta_parts.append(_html(fit.deadline_label))
    return (
        f"{index}. {title_part} — {company_html}{_badges(fit)}\n"
        f"   {' | '.join(meta_parts)}"
    )


def _format_tier2_entry(fit: FitResult, row: sqlite3.Row, reference: datetime) -> str:
    link = _safe_link(row["apply_url"] or row["job_url"])
    title_html = _html(_clean(row["title"], 90))
    if link != "Apply link unavailable":
        title_part = f'<a href="{_html(link)}">{title_html}</a>'
    else:
        title_part = title_html
    company_html = _html(_clean(row["company"], 50))
    meta_parts = [f"Fit: {fit.score}/100", _html(_source_label(row))]
    posted_lbl = _posted_label(row["posted_at"], reference)
    if posted_lbl:
        meta_parts.append(_html(posted_lbl))
    if fit.deadline_label:
        meta_parts.append(_html(fit.deadline_label))
    return f"• {title_part} — {company_html}{_badges(fit)} ({' | '.join(meta_parts)})"


def _build_messages(
    tier1: list[tuple[FitResult, sqlite3.Row]],
    tier2: list[tuple[FitResult, sqlite3.Row]],
    run_date: str,
    mode: str = "daily",
    source_errors: bool = False,
    report_url: str | None = None,
    max_messages: int = DEFAULT_MAX_MESSAGES,
    reference: datetime | None = None,
) -> tuple[list[str], list[str]]:
    ref_time = reference or datetime.now(timezone.utc)
    header_label = "daily digest" if mode == "daily" else "new matches"
    total_matches = len(tier1) + len(tier2)

    first_header_lines = [
        f"<b>Job Radar VN — {_html(header_label)} ({_html(run_date)})</b>",
        f"New matching jobs: {len(tier1)} Tier 1 | {len(tier2)} Cần xem JD (total {total_matches})",
    ]
    if source_errors:
        first_header_lines.append("Some sources failed; this digest may be partial.")

    cont_header_lines = [
        f"<b>Job Radar VN — {_html(header_label)} ({_html(run_date)})</b>",
    ]

    safe_report = _safe_link(report_url) if report_url else "Apply link unavailable"
    report_footer = (
        f'\nReport: <a href="{_html(safe_report)}">{_html(safe_report)}</a>'
        if safe_report != "Apply link unavailable"
        else ""
    )

    if not tier1 and not tier2:
        lines = list(first_header_lines)
        lines.append("No new matching jobs found in successful board scans.")
        if report_footer:
            lines.append(report_footer)
        return ["\n".join(lines)[:MAX_MESSAGE_LENGTH]], []

    budget = MAX_MESSAGE_LENGTH - PART_PREFIX_RESERVE
    chunks: list[list[str]] = [list(first_header_lines)]
    delivered_keys: list[str] = []

    def _append_block(block_lines: list[str], job_key: str | None = None) -> bool:
        current = chunks[-1]
        candidate = "\n".join(current + block_lines)
        if len(candidate) <= budget:
            current.extend(block_lines)
            if job_key is not None:
                delivered_keys.append(job_key)
            return True
        if len(chunks) >= max_messages:
            return False
        new_chunk = list(cont_header_lines) + block_lines
        if len("\n".join(new_chunk)) > budget:
            return False
        chunks.append(new_chunk)
        if job_key is not None:
            delivered_keys.append(job_key)
        return True

    for index, (fit, row) in enumerate(tier1, start=1):
        entry = _format_tier1_entry(index, fit, row, ref_time)
        if not _append_block(["", entry], job_key=str(row["job_key"])):
            break

    if tier2:
        tier2_header_added = False
        for fit, row in tier2:
            entry = _format_tier2_entry(fit, row, ref_time)
            if not tier2_header_added:
                header_line = f"<b>Cần xem JD ({len(tier2)}):</b>"
                if _append_block(["", header_line, entry], job_key=str(row["job_key"])):
                    tier2_header_added = True
                else:
                    break
            else:
                prev_chunk_count = len(chunks)
                if len("\n".join(chunks[-1] + [entry])) <= budget:
                    chunks[-1].append(entry)
                    delivered_keys.append(str(row["job_key"]))
                elif prev_chunk_count < max_messages:
                    cont_block = ["", "<b>Cần xem JD (tiếp):</b>", entry]
                    if len("\n".join(cont_header_lines + cont_block)) <= budget:
                        chunks.append(list(cont_header_lines) + cont_block)
                        delivered_keys.append(str(row["job_key"]))
                    else:
                        break
                else:
                    break

    if report_footer:
        if len("\n".join(chunks[-1] + [report_footer])) <= budget:
            chunks[-1].append(report_footer)
        elif len(chunks) < max_messages:
            chunks.append(list(cont_header_lines) + [report_footer])

    total_parts = len(chunks)
    messages: list[str] = []
    for idx, chunk in enumerate(chunks, start=1):
        if total_parts > 1:
            chunk_lines = list(chunk)
            chunk_lines[0] = f"[{idx}/{total_parts}] " + chunk_lines[0]
            text = "\n".join(chunk_lines)
        else:
            text = "\n".join(chunk)
        messages.append(text[:MAX_MESSAGE_LENGTH])

    return messages, delivered_keys
