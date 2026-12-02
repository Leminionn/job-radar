from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timezone
from urllib.parse import quote, urlsplit

from job_radar.http import FetchError, request_json
from job_radar.models import FitResult
from job_radar.scoring import score_job
from job_radar.storage import Store, job_from_row

TELEGRAM_HOSTS = {"api.telegram.org"}
MAX_MESSAGE_LENGTH = 3900
MAX_TIER1_ITEMS = 8
MAX_TIER2_ITEMS = 3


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


def send_telegram(token: str, chat_id: str, message: str) -> None:
    if not chat_id or len(chat_id) > 256 or any(char.isspace() for char in chat_id):
        raise NotificationError("Telegram chat ID is missing or invalid")
    response = request_json(
        _token_url(token, "sendMessage"),
        TELEGRAM_HOSTS,
        method="POST",
        data=json.dumps({"chat_id": chat_id, "text": message}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        retries=0,
        max_bytes=200_000,
    )
    if not isinstance(response, dict) or response.get("ok") is not True:
        raise NotificationError("Telegram rejected the message; check the bot, chat ID, and bot permissions")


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

    tier1.sort(key=lambda pair: (pair[0].score or 0, pair[1]["last_seen"]), reverse=True)
    tier2.sort(key=lambda pair: (pair[0].score or 0, pair[1]["last_seen"]), reverse=True)

    if mode == "on-new" and not tier1 and not tier2:
        return False, 0
    if not token:
        raise NotificationError("Set JOB_RADAR_TELEGRAM_BOT_TOKEN in the environment or GitHub Actions secrets")
    if not chat_id:
        raise NotificationError("Set JOB_RADAR_TELEGRAM_CHAT_ID in the environment or GitHub Actions secrets")

    all_matches = tier1 + tier2
    message = _build_message(
        tier1,
        tier2,
        run_date,
        mode=mode,
        source_errors=source_errors,
        report_url=report_url,
    )
    send_telegram(token, chat_id, message)
    store.record_daily_notification(run_date, [str(row["job_key"]) for _, row in all_matches])
    return True, len(all_matches)


send_notifications = send_daily_digest


def _clean(value: object, max_length: int = 120) -> str:
    text = " ".join(str(value).split())
    return text[:max_length] if text else "Unknown"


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


def _build_message(
    tier1: list[tuple[FitResult, sqlite3.Row]],
    tier2: list[tuple[FitResult, sqlite3.Row]],
    run_date: str,
    mode: str = "daily",
    source_errors: bool = False,
    report_url: str | None = None,
) -> str:
    header_label = "daily digest" if mode == "daily" else "new matches"
    total_matches = len(tier1) + len(tier2)
    lines = [
        f"Job Radar VN — {header_label} ({run_date})",
        f"New matching jobs: {len(tier1)} Tier 1 | {len(tier2)} Cần xem JD (total {total_matches})",
    ]
    if source_errors:
        lines.append("Some sources failed; this digest may be partial.")
    if not tier1 and not tier2:
        lines.append("No new matching jobs found in successful board scans.")

    footer: list[str] = []
    extra_tier1 = max(0, len(tier1) - MAX_TIER1_ITEMS)
    extra_tier2 = max(0, len(tier2) - MAX_TIER2_ITEMS)
    if extra_tier1 or extra_tier2:
        footer.append(
            f"\n+{extra_tier1} more Tier 1 and +{extra_tier2} more Cần xem JD in the workflow report."
        )
    safe_report = _safe_link(report_url) if report_url else "Apply link unavailable"
    if safe_report != "Apply link unavailable":
        footer.append(f"\nReport: {safe_report}")
    footer_len = len("\n".join(footer)) + (1 if footer else 0)

    shown_tier1 = 0
    for index, (fit, row) in enumerate(tier1[:MAX_TIER1_ITEMS], start=1):
        mode_text = row["workplace_type"] or (
            "Remote-compatible" if row["remote"] == 1 else "On-site" if row["remote"] == 0 else "Unknown work mode"
        )
        exp_text = fit.experience_label or "Unknown"
        block = [
            "",
            f"{index}. {_clean(row['title'])} — {_clean(row['company'])}{_badges(fit)}",
            (
                f"Fit: {fit.score}/100 | Exp: {_clean(exp_text, 40)} | "
                f"Source: {_source_label(row)} | {_clean(row['location'] or 'Location unknown', 40)} | {_clean(mode_text, 30)}"
            ),
            f"Apply: {_safe_link(row['apply_url'] or row['job_url'])}",
        ]
        if len("\n".join(lines + block)) + footer_len > MAX_MESSAGE_LENGTH:
            break
        lines.extend(block)
        shown_tier1 += 1

    if tier2 and len("\n".join(lines)) + footer_len + 30 <= MAX_MESSAGE_LENGTH:
        tier2_header = ["", f"Cần xem JD ({len(tier2)}):"]
        if len("\n".join(lines + tier2_header)) + footer_len <= MAX_MESSAGE_LENGTH:
            added_tier2 = False
            candidate_lines = list(lines) + tier2_header
            for fit, row in tier2[:MAX_TIER2_ITEMS]:
                item = (
                    f"- {_clean(row['title'], 70)} — {_clean(row['company'], 40)}{_badges(fit)} "
                    f"(Fit: {fit.score}/100 | {_source_label(row)}) {_safe_link(row['apply_url'] or row['job_url'])}"
                )
                if len("\n".join(candidate_lines + [item])) + footer_len > MAX_MESSAGE_LENGTH:
                    break
                candidate_lines.append(item)
                added_tier2 = True
            if added_tier2:
                lines = candidate_lines

    if footer:
        remaining = MAX_MESSAGE_LENGTH - len("\n".join(lines)) - 1
        if remaining > 0:
            footer_text = "\n".join(footer)
            if len(footer_text) <= remaining:
                lines.extend(footer)
            elif safe_report != "Apply link unavailable":
                report_line = f"\nReport: {safe_report}"
                if len(report_line) <= remaining:
                    lines.append(report_line)

    message = "\n".join(lines)
    return message[:MAX_MESSAGE_LENGTH]
