from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from job_radar.models import Board, Job

SCHEMA = """
PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS jobs (
    job_key TEXT PRIMARY KEY,
    company TEXT NOT NULL,
    title TEXT NOT NULL,
    location TEXT,
    remote INTEGER,
    workplace_type TEXT,
    job_url TEXT,
    apply_url TEXT,
    posted_at TEXT,
    updated_at TEXT,
    employment_type TEXT,
    compensation TEXT,
    description TEXT NOT NULL,
    provenance TEXT NOT NULL,
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS job_sources (
    provider TEXT NOT NULL,
    board_slug TEXT NOT NULL,
    source_id TEXT NOT NULL,
    job_key TEXT NOT NULL REFERENCES jobs(job_key),
    missing_scans INTEGER NOT NULL DEFAULT 0,
    stale INTEGER NOT NULL DEFAULT 0,
    last_seen TEXT NOT NULL,
    PRIMARY KEY (provider, board_slug, source_id)
);
CREATE INDEX IF NOT EXISTS idx_job_sources_job_key ON job_sources(job_key);
CREATE TABLE IF NOT EXISTS board_health (
    provider TEXT NOT NULL,
    board_slug TEXT NOT NULL,
    company TEXT NOT NULL,
    status TEXT NOT NULL,
    last_success TEXT,
    last_error TEXT,
    last_job_count INTEGER,
    PRIMARY KEY (provider, board_slug)
);
CREATE TABLE IF NOT EXISTS notification_state (
    job_key TEXT PRIMARY KEY REFERENCES jobs(job_key),
    notified_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS daily_notifications (
    run_date TEXT PRIMARY KEY,
    notified_at TEXT NOT NULL
);
"""


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _canonical_url(url: str | None) -> str | None:
    if not url:
        return None
    try:
        parsed = urlsplit(url)
        if parsed.scheme != "https" or not parsed.hostname:
            return None
        host = parsed.hostname.lower()
        port = f":{parsed.port}" if parsed.port and parsed.port != 443 else ""
        return urlunsplit(("https", host + port, parsed.path.rstrip("/") or "/", parsed.query, ""))
    except ValueError:
        return None


class Store:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(path)
        self.connection.row_factory = sqlite3.Row
        self.connection.executescript(SCHEMA)
        columns = {
            row["name"] for row in self.connection.execute("PRAGMA table_info(jobs)")
        }
        if "workplace_type" not in columns:
            self.connection.execute("ALTER TABLE jobs ADD COLUMN workplace_type TEXT")
            self.connection.commit()

    def close(self) -> None:
        self.connection.close()

    def record_success(self, board: Board, jobs: list[Job]) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self.connection:
            seen: set[str] = set()
            for job in jobs:
                source_key = (job.provider, job.board_slug, job.source_id)
                existing = self.connection.execute(
                    "SELECT job_key FROM job_sources WHERE provider=? AND board_slug=? AND source_id=?",
                    source_key,
                ).fetchone()
                job_key = existing["job_key"] if existing else self._find_or_create_key(job)
                seen.add(job.source_id)
                self.connection.execute(
                    """
                    INSERT INTO jobs (
                        job_key, company, title, location, remote, workplace_type, job_url, apply_url,
                        posted_at, updated_at, employment_type, compensation, description,
                        provenance, first_seen, last_seen
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(job_key) DO UPDATE SET
                        company=excluded.company, title=excluded.title, location=excluded.location,
                        remote=excluded.remote, workplace_type=excluded.workplace_type,
                        job_url=excluded.job_url, apply_url=excluded.apply_url,
                        posted_at=excluded.posted_at, updated_at=excluded.updated_at,
                        employment_type=excluded.employment_type, compensation=excluded.compensation,
                        description=excluded.description, provenance=excluded.provenance,
                        last_seen=excluded.last_seen
                    """,
                    (
                        job_key, job.company, job.title, job.location,
                        None if job.remote is None else int(job.remote), job.workplace_type,
                        job.job_url, job.apply_url,
                        _iso(job.posted_at), _iso(job.updated_at), job.employment_type,
                        job.compensation, job.description, json.dumps(job.provenance, sort_keys=True),
                        now, now,
                    ),
                )
                self.connection.execute(
                    """
                    INSERT INTO job_sources (provider, board_slug, source_id, job_key, missing_scans, stale, last_seen)
                    VALUES (?, ?, ?, ?, 0, 0, ?)
                    ON CONFLICT(provider, board_slug, source_id) DO UPDATE SET
                        missing_scans=0, stale=0, last_seen=excluded.last_seen
                    """,
                    (*source_key, job_key, now),
                )

            old_sources = self.connection.execute(
                "SELECT source_id, missing_scans FROM job_sources WHERE provider=? AND board_slug=?",
                (board.provider, board.slug),
            ).fetchall()
            for row in old_sources:
                if row["source_id"] not in seen:
                    misses = row["missing_scans"] + 1
                    self.connection.execute(
                        """
                        UPDATE job_sources SET missing_scans=?, stale=?
                        WHERE provider=? AND board_slug=? AND source_id=?
                        """,
                        (misses, int(misses >= 3), board.provider, board.slug, row["source_id"]),
                    )

            self.connection.execute(
                """
                INSERT INTO board_health (provider, board_slug, company, status, last_success, last_error, last_job_count)
                VALUES (?, ?, ?, 'ok', ?, NULL, ?)
                ON CONFLICT(provider, board_slug) DO UPDATE SET
                    company=excluded.company, status='ok', last_success=excluded.last_success,
                    last_error=NULL, last_job_count=excluded.last_job_count
                """,
                (board.provider, board.slug, board.company, now, len(jobs)),
            )

    def record_error(self, board: Board, error: str) -> None:
        with self.connection:
            self.connection.execute(
                """
                INSERT INTO board_health (provider, board_slug, company, status, last_error)
                VALUES (?, ?, ?, 'error', ?)
                ON CONFLICT(provider, board_slug) DO UPDATE SET
                    company=excluded.company, status='error', last_error=excluded.last_error
                """,
                (board.provider, board.slug, board.company, error[:500]),
            )

    def _find_or_create_key(self, job: Job) -> str:
        canonical = _canonical_url(job.job_url)
        if canonical:
            row = self.connection.execute(
                """
                SELECT job_key FROM jobs WHERE
                    lower(job_url)=lower(?) OR lower(apply_url)=lower(?)
                LIMIT 1
                """,
                (canonical, canonical),
            ).fetchone()
            if row:
                return str(row["job_key"])
            digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
            return f"url:{digest}"
        return job.identity

    def jobs(self) -> list[sqlite3.Row]:
        return self.connection.execute(
            """
            SELECT j.*,
                CASE WHEN MIN(s.stale)=1 THEN 1 ELSE 0 END AS stale,
                MIN(s.missing_scans) AS min_missing_scans,
                MAX(s.last_seen) AS source_last_seen,
                GROUP_CONCAT(DISTINCT s.provider || '/' || s.board_slug) AS source_labels
            FROM jobs j JOIN job_sources s ON s.job_key=j.job_key
            GROUP BY j.job_key
            ORDER BY j.last_seen DESC
            """
        ).fetchall()

    def health(self) -> list[sqlite3.Row]:
        return self.connection.execute(
            "SELECT * FROM board_health ORDER BY provider, board_slug"
        ).fetchall()

    def pending_notification_jobs(self) -> list[sqlite3.Row]:
        return self.connection.execute(
            """
            SELECT j.*,
                (
                    SELECT GROUP_CONCAT(DISTINCT s2.provider || '/' || s2.board_slug)
                    FROM job_sources s2
                    WHERE s2.job_key = j.job_key
                ) AS source_labels
            FROM jobs j
            WHERE EXISTS (
                SELECT 1 FROM job_sources s
                WHERE s.job_key=j.job_key AND s.stale=0
            )
            AND NOT EXISTS (
                SELECT 1 FROM notification_state n WHERE n.job_key=j.job_key
            )
            ORDER BY j.last_seen DESC
            """
        ).fetchall()

    def daily_notification_sent(self, run_date: str) -> bool:
        return self.connection.execute(
            "SELECT 1 FROM daily_notifications WHERE run_date=?",
            (run_date,),
        ).fetchone() is not None

    def record_daily_notification(self, run_date: str, job_keys: list[str]) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self.connection:
            self.connection.execute(
                "INSERT OR IGNORE INTO daily_notifications (run_date, notified_at) VALUES (?, ?)",
                (run_date, now),
            )
            self.connection.executemany(
                "INSERT OR IGNORE INTO notification_state (job_key, notified_at) VALUES (?, ?)",
                [(key, now) for key in job_keys],
            )


def _parse_provenance(value: object) -> dict[str, Any]:
    if not isinstance(value, str) or not value.strip():
        return {}
    try:
        parsed = json.loads(value)
    except (ValueError, TypeError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def job_from_row(row: sqlite3.Row) -> Job:
    provider = "stored"
    board_slug = "stored"
    if "source_labels" in row.keys() and row["source_labels"]:
        first_label = str(row["source_labels"]).split(",", 1)[0].strip()
        if "/" in first_label:
            parsed_provider, parsed_slug = first_label.split("/", 1)
            if parsed_provider and parsed_slug:
                provider, board_slug = parsed_provider, parsed_slug
    return Job(
        provider=provider,
        board_slug=board_slug,
        source_id=str(row["job_key"]),
        company=row["company"],
        title=row["title"],
        location=row["location"],
        remote=None if row["remote"] is None else bool(row["remote"]),
        workplace_type=row["workplace_type"],
        job_url=row["job_url"],
        apply_url=row["apply_url"],
        posted_at=_parse_datetime(row["posted_at"]),
        updated_at=_parse_datetime(row["updated_at"]),
        employment_type=row["employment_type"],
        compensation=row["compensation"],
        description=row["description"],
        provenance=_parse_provenance(row["provenance"]),
    )


def _parse_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
