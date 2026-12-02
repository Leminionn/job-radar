from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Sequence

from job_radar import pipeline
from job_radar.config import ConfigError, load_dotenv, load_profile, load_sources
from job_radar.http import FetchError
from job_radar.models import Board, Job
from job_radar.notifications import (
    NotificationError,
    discover_chats,
    get_bot_token,
    get_chat_id,
    send_daily_digest,
    send_telegram,
)
from job_radar.report import write_report
from job_radar.storage import Store

ROOT = Path.cwd()
DEFAULT_PROFILE = ROOT / "config" / "profile.local.json"
DEFAULT_SOURCES = ROOT / "config" / "sources.local.json"
DEFAULT_BOARDS = ROOT / "config" / "boards.local.json"
DEFAULT_DB = ROOT / "data" / "job-radar.sqlite3"
DEFAULT_REPORT = ROOT / "reports" / "latest.md"


def _default_sources_path() -> Path:
    return DEFAULT_SOURCES if DEFAULT_SOURCES.exists() else DEFAULT_BOARDS


def _add_config_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--profile", type=Path, default=DEFAULT_PROFILE)
    parser.add_argument(
        "--sources",
        "--boards",
        dest="sources",
        type=Path,
        default=None,
        help="Path to sources.json or legacy boards.json configuration",
    )


def _demo_jobs() -> tuple[list[Board], list[Job]]:
    board = Board("demo", "synthetic", "Example Synthetic Co.")
    now = datetime.now(timezone.utc)
    jobs = [
        Job(
            provider="demo",
            board_slug="synthetic",
            source_id="demo-001",
            company=board.company,
            title="Junior Python Backend Engineer",
            location="Remote - Vietnam",
            remote=True,
            workplace_type="Remote",
            job_url="https://careers.example.invalid/jobs/demo-001",
            apply_url="https://careers.example.invalid/jobs/demo-001/apply",
            posted_at=now,
            employment_type="Full-time",
            description="Python, SQL, REST API, testing",
            provenance={"demo": True},
        ),
        Job(
            provider="demo",
            board_slug="synthetic",
            source_id="demo-002",
            company="Example Synthetic Labs",
            title="Senior Product Director",
            location=None,
            description="Synthetic sample; role and level do not match.",
            provenance={"demo": True},
        ),
    ]
    return [board], jobs


def main(argv: Sequence[str] | None = None) -> int:
    load_dotenv(ROOT / ".env")

    parser = argparse.ArgumentParser(prog="job-radar")
    commands = parser.add_subparsers(dest="command", required=True)

    doctor = commands.add_parser("doctor", help="Validate local profile and source configuration")
    _add_config_args(doctor)

    demo = commands.add_parser("demo", help="Create an offline report from synthetic postings")
    demo.add_argument("--profile", type=Path, default=Path("config/profile.example.json"))
    demo.add_argument("--db", type=Path, default=DEFAULT_DB)
    demo.add_argument("--report", type=Path, default=DEFAULT_REPORT)

    run = commands.add_parser("run", help="Fetch configured public ATS and job-board sources")
    _add_config_args(run)
    run.add_argument("--db", type=Path, default=DEFAULT_DB)
    run.add_argument("--report", type=Path, default=DEFAULT_REPORT)
    run.add_argument("--notify", action="store_true", help="Send Telegram notification for matching jobs")
    run.add_argument(
        "--notify-mode",
        choices=("daily", "on-new"),
        default="daily",
        help="Notification frequency mode: once per local day ('daily') or only when unseen matches appear ('on-new')",
    )
    run.add_argument("--notify-min-score", type=int, choices=range(101), default=60)
    jobspy_group = run.add_mutually_exclusive_group()
    jobspy_group.add_argument(
        "--with-jobspy",
        action="store_true",
        help="Include JobSpy boards configured in sources",
    )
    jobspy_group.add_argument(
        "--no-jobspy",
        action="store_true",
        help="Exclude JobSpy boards for this run",
    )

    commands.add_parser("telegram-chats", help="List Telegram chats that have messaged your bot")
    commands.add_parser("telegram-test", help="Send a test message to the configured Telegram chat")

    args = parser.parse_args(argv)
    try:
        if args.command == "doctor":
            sources_path = args.sources if args.sources is not None else _default_sources_path()
            load_profile(args.profile)
            boards, manual_links = load_sources(sources_path)
            print(
                f"Configuration valid: profile={args.profile}; sources={sources_path}; "
                f"boards={len(boards)}; manual_links={len(manual_links)}"
            )
            return 0

        if args.command == "demo":
            profile = load_profile(args.profile)
            boards, jobs = _demo_jobs()
            store = Store(args.db)
            try:
                store.record_success(boards[0], jobs)
                write_report(store, profile, args.report, demo=True)
            finally:
                store.close()
            print(f"Offline demo complete: {len(jobs)} synthetic postings; report={args.report}")
            return 0

        if args.command == "telegram-chats":
            chats = discover_chats(get_bot_token())
            if not chats:
                print("No chats found. Open your bot in Telegram, send /start, then run this command again.")
                return 0
            for chat_id, chat_type in chats:
                print(f"Chat ID: {chat_id} ({chat_type})")
            return 0

        if args.command == "telegram-test":
            send_telegram(
                get_bot_token(),
                get_chat_id(),
                "Job Radar VN test notification. Telegram delivery is configured.",
            )
            print("Telegram test message sent.")
            return 0

        sources_path = args.sources if args.sources is not None else _default_sources_path()
        if not sources_path.exists():
            raise ConfigError(
                f"No source configuration at {sources_path}. Copy config/sources.example.json "
                "to config/sources.local.json (or config/boards.example.json to config/boards.local.json) "
                "and configure public sources. No network request was made."
            )
        boards, manual_links = load_sources(sources_path)
        if args.no_jobspy:
            boards = [board for board in boards if board.provider != "jobspy"]
        if not boards:
            raise ConfigError(
                f"No boards configured in {sources_path}. Add an enabled public source or ATS board slug. "
                "No network request was made."
            )
        profile = load_profile(args.profile)
        store = Store(args.db)
        notification_error: str | None = None
        notification_sent = False
        notification_count = 0
        try:
            summary = pipeline.scan_sources(boards, store)
            write_report(store, profile, args.report, manual_links=manual_links)
            if args.notify:
                try:
                    notification_sent, notification_count = send_daily_digest(
                        store,
                        profile,
                        get_bot_token(),
                        get_chat_id(),
                        source_errors=bool(summary.required_errors or summary.optional_errors),
                        report_url=os.environ.get("JOB_RADAR_WORKFLOW_URL"),
                        min_score=args.notify_min_score,
                        mode=args.notify_mode,
                        report_path=args.report,
                    )
                except (FetchError, NotificationError) as exc:
                    notification_error = str(exc)
        finally:
            store.close()
        print(
            f"Scan complete: {summary.succeeded} successful, "
            f"{len(summary.required_errors)} required errors, "
            f"{len(summary.optional_errors)} optional warnings; report={args.report}"
        )
        for error in summary.required_errors:
            print(error, file=sys.stderr)
        for error in summary.optional_errors:
            print(f"Optional source warning: {error}", file=sys.stderr)
        if args.notify:
            if notification_error:
                print(f"Notification error: {notification_error}", file=sys.stderr)
            elif notification_sent:
                print(f"Telegram digest sent: {notification_count} matching jobs")
            elif args.notify_mode == "on-new":
                print("No new unseen Tier 1 or Tier 2 matches; Telegram alert skipped.")
            else:
                print("Telegram digest already sent today; skipped.")
        return 1 if summary.required_errors or notification_error else 0
    except ConfigError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2
    except (FetchError, NotificationError) as exc:
        print(f"Telegram error: {exc}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"File error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
