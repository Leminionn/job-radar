import _support

import sqlite3
import subprocess
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from job_radar import cli
from job_radar.config import load_profile
from job_radar.models import Board, Job
from job_radar.pipeline import scan_boards
from job_radar.providers.common import plain_text
from job_radar.report import render_report
from job_radar.storage import Store, job_from_row


def sample_job(
    source_id="job-1",
    title="Junior Backend Engineer",
    url="https://careers.example.com/jobs/1",
):
    return Job(
        provider="greenhouse",
        board_slug="acme",
        source_id=source_id,
        company="Acme | [Hiring]",
        title=title,
        location="Vietnam",
        job_url=url,
        apply_url=url + "/apply",
        posted_at=datetime(2026, 11, 29, tzinfo=timezone.utc),
        description="Python SQL testing",
    )


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "test.sqlite3"
        self.store = Store(self.db_path)
        self.board = Board("greenhouse", "acme", "Acme")

    def tearDown(self):
        self.store.close()
        self.temp.cleanup()

    def test_repeat_scan_is_idempotent_and_same_url_shares_one_job(self):
        job = sample_job()
        self.store.record_success(self.board, [job])
        first_seen = self.store.jobs()[0]["first_seen"]
        self.store.record_success(self.board, [job])
        second_board = Board("lever", "acme", "Acme")
        second_source = Job(
            "lever", "acme", "lever-1", "Acme", "Different title from source",
            job_url=job.job_url, apply_url=job.apply_url,
        )
        self.store.record_success(second_board, [second_source])
        rows = self.store.jobs()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["first_seen"], first_seen)
        count = self.store.connection.execute("SELECT COUNT(*) FROM job_sources").fetchone()[0]
        self.assertEqual(count, 2)

    def test_three_successful_misses_make_stale_but_not_closed(self):
        self.store.record_success(self.board, [sample_job()])
        for _ in range(3):
            self.store.record_success(self.board, [])
        row = self.store.jobs()[0]
        self.assertEqual(row["stale"], 1)
        self.assertEqual(row["min_missing_scans"], 3)
        self.assertNotIn("closed", render_report(self.store, load_test_profile()).casefold())

    def test_failed_board_does_not_count_as_miss(self):
        self.store.record_success(self.board, [sample_job()])
        self.store.record_error(self.board, "HTTP 403")
        row = self.store.jobs()[0]
        self.assertEqual(row["stale"], 0)
        self.assertEqual(row["min_missing_scans"], 0)
        self.assertEqual(self.store.health()[0]["status"], "error")

    def test_existing_database_gets_workplace_type_column(self):
        legacy_path = Path(self.temp.name) / "legacy.sqlite3"
        connection = sqlite3.connect(legacy_path)
        try:
            connection.execute(
                """
                CREATE TABLE jobs (
                    job_key TEXT PRIMARY KEY, company TEXT NOT NULL, title TEXT NOT NULL,
                    location TEXT, remote INTEGER, job_url TEXT, apply_url TEXT,
                    posted_at TEXT, updated_at TEXT, employment_type TEXT, compensation TEXT,
                    description TEXT NOT NULL, provenance TEXT NOT NULL,
                    first_seen TEXT NOT NULL, last_seen TEXT NOT NULL
                )
                """
            )
        finally:
            connection.close()
        migrated = Store(legacy_path)
        try:
            names = {
                row["name"] for row in migrated.connection.execute("PRAGMA table_info(jobs)")
            }
            self.assertIn("workplace_type", names)
        finally:
            migrated.close()

    def test_provenance_survives_sqlite_round_trip_and_invalid_json_falls_back(self):
        momo_board = Board("momo", "momo", "MoMo")
        job = Job(
            provider="momo",
            board_slug="momo",
            source_id="20494",
            company="MoMo",
            title="Operations Engineering",
            location="Ho Chi Minh City",
            job_url="https://momo.careers/jobs/20494",
            description="MoMo Talent program",
            provenance={"is_momo_talent": True, "site_min_years": 0, "level_hint": "Intern"},
        )
        self.store.record_success(momo_board, [job])

        restored_from_jobs = job_from_row(self.store.jobs()[0])
        self.assertEqual(restored_from_jobs.provider, "momo")
        self.assertTrue(restored_from_jobs.provenance["is_momo_talent"])
        self.assertEqual(restored_from_jobs.provenance["site_min_years"], 0)
        self.assertEqual(restored_from_jobs.provenance["level_hint"], "Intern")

        restored_from_pending = job_from_row(self.store.pending_notification_jobs()[0])
        self.assertEqual(restored_from_pending.provenance, restored_from_jobs.provenance)

        with self.store.connection:
            self.store.connection.execute("UPDATE jobs SET provenance = '{invalid-json'")
        corrupted = job_from_row(self.store.jobs()[0])
        self.assertEqual(corrupted.provenance, {})

    def test_markdown_is_escaped_and_omits_full_description(self):
        job = sample_job()
        job.company = "<script>alert(1)</script> | Company"
        job.title = "Junior [Backend] | Engineer"
        job.description = "PRIVATE FULL JOB DESCRIPTION"
        job.compensation = "<div><p>" + ("Benefits and compensation details " * 20) + "</p></div>"
        self.store.record_success(self.board, [job])
        output = render_report(self.store, load_test_profile())
        self.assertNotIn("<script>", output)
        self.assertNotIn("<div>", output)
        self.assertIn("&lt;script&gt;", output)
        self.assertIn("\\|", output)
        self.assertNotIn("PRIVATE FULL JOB DESCRIPTION", output)
        self.assertNotIn("Benefits and compensation details " * 10, output)
        self.assertIn("...", output)
        self.assertIn("[Apply](<https://careers.example.com/jobs/1/apply>)", output)

    def test_report_renders_tiers_highlights_excluded_experience_and_manual_links(self):
        future_deadline = (datetime.now(timezone.utc) + timedelta(days=5)).date().isoformat()
        self.store.record_success(
            self.board,
            [
                Job(
                    provider="greenhouse",
                    board_slug="acme",
                    source_id="t1",
                    company="Acme",
                    title="Backend Intern",
                    location="Ho Chi Minh City",
                    job_url="https://careers.example.com/jobs/t1",
                    description="Paid internship with chance to convert to full-time. Python SQL.",
                    provenance={"deadline_at": future_deadline},
                ),
                Job(
                    provider="greenhouse",
                    board_slug="acme",
                    source_id="t2",
                    company="Acme",
                    title="Software Engineer",
                    location="Ho Chi Minh City",
                    job_url="https://careers.example.com/jobs/t2",
                    description="Python SQL REST API",
                ),
                Job(
                    provider="greenhouse",
                    board_slug="acme",
                    source_id="exp",
                    company="Acme",
                    title="Backend Developer",
                    location="Ho Chi Minh City",
                    job_url="https://careers.example.com/jobs/exp",
                    description="Requires 4+ years of backend experience.",
                ),
                Job(
                    provider="greenhouse",
                    board_slug="acme",
                    source_id="expired-1",
                    company="Acme",
                    title="Backend Intern (Expired)",
                    location="Ho Chi Minh City",
                    job_url="https://careers.example.com/jobs/expired-1",
                    description="Python SQL.",
                    provenance={"deadline_at": "2020-01-01"},
                ),
            ],
        )
        output = render_report(self.store, load_test_profile())
        self.assertIn("1 Expired/Old", output)
        self.assertIn("| Fit | Exp | Deadline |", output)
        self.assertIn("⏳ Còn ", output)
        self.assertNotIn("Backend Intern (Expired)", output)
        self.assertIn("## Priority highlights", output)
        self.assertIn("💰 có lương", output)
        self.assertIn("🎯 chuyển chính thức", output)
        self.assertIn("## Tier 1 (Khớp rõ)", output)
        self.assertIn("Backend Intern", output)
        self.assertIn("## Tier 2 (Cần xem JD)", output)
        self.assertIn("Software Engineer", output)
        self.assertIn("## Excluded by Experience", output)
        self.assertIn("Backend Developer", output)
        self.assertIn("## Manual links", output)
        self.assertIn("HCMIU", output)
        self.assertIn("HCMUT", output)
        self.assertIn("TopCV", output)
        self.assertIn("LinkedIn", output)

    def test_plain_text_flushes_trailing_ampersand_without_semicolon(self):
        self.assertEqual(
            plain_text("Nhân viên phát triển sản phẩm (R&D)"),
            "Nhân viên phát triển sản phẩm (R&D)",
        )
        self.assertEqual(plain_text("<p>Product (R&D)</p>"), "Product (R&D)")


class CliTests(unittest.TestCase):
    def test_demo_end_to_end_creates_labeled_report_and_sqlite(self):
        with TemporaryDirectory() as directory:
            db = Path(directory) / "demo.sqlite3"
            report = Path(directory) / "reports" / "demo.md"
            result = cli.main([
                "demo",
                "--profile", str(_support.ROOT / "config" / "profile.example.json"),
                "--db", str(db),
                "--report", str(report),
            ])
            self.assertEqual(result, 0)
            self.assertTrue(db.exists())
            text = report.read_text(encoding="utf-8")
            self.assertIn("synthetic demo results", text)
            self.assertIn("DEMO", text)
            connection = sqlite3.connect(db)
            try:
                self.assertEqual(connection.execute("SELECT COUNT(*) FROM jobs").fetchone()[0], 2)
            finally:
                connection.close()

    def test_empty_boards_fail_clearly_before_any_fetch(self):
        with TemporaryDirectory() as directory:
            boards = Path(directory) / "boards.json"
            boards.write_text('{"boards":[]}', encoding="utf-8")
            with patch("job_radar.pipeline.scan_sources") as scan:
                result = cli.main([
                    "run",
                    "--profile", str(_support.ROOT / "config" / "profile.example.json"),
                    "--boards", str(boards),
                    "--db", str(Path(directory) / "db.sqlite3"),
                    "--report", str(Path(directory) / "report.md"),
                ])
            self.assertEqual(result, 2)
            scan.assert_not_called()

    def test_missing_local_boards_gives_setup_guidance_without_fetch(self):
        with TemporaryDirectory() as directory:
            missing = Path(directory) / "boards.local.json"
            with patch("job_radar.pipeline.scan_sources") as scan:
                result = cli.main([
                    "run",
                    "--profile", str(_support.ROOT / "config" / "profile.example.json"),
                    "--boards", str(missing),
                    "--db", str(Path(directory) / "db.sqlite3"),
                    "--report", str(Path(directory) / "report.md"),
                ])
            self.assertEqual(result, 2)
            scan.assert_not_called()

    def test_source_error_is_reported_and_run_returns_nonzero(self):
        with TemporaryDirectory() as directory:
            boards_file = Path(directory) / "boards.json"
            boards_file.write_text(
                '{"boards":[{"provider":"greenhouse","slug":"acme","company":"Acme"}]}',
                encoding="utf-8",
            )
            with patch.dict(
                "job_radar.pipeline.ADAPTERS",
                {"greenhouse": lambda _board: (_ for _ in ()).throw(RuntimeError("source refused"))},
            ):
                result = cli.main([
                    "run",
                    "--profile", str(_support.ROOT / "config" / "profile.example.json"),
                    "--boards", str(boards_file),
                    "--db", str(Path(directory) / "db.sqlite3"),
                    "--report", str(Path(directory) / "report.md"),
                ])
            self.assertEqual(result, 1)
            report = (Path(directory) / "report.md").read_text(encoding="utf-8")
            self.assertIn("source refused", report)
            self.assertNotIn("No sources configured", report)

    def test_notify_without_token_fails_after_scan_without_network(self):
        with TemporaryDirectory() as directory:
            boards_file = Path(directory) / "boards.json"
            boards_file.write_text(
                '{"boards":[{"provider":"greenhouse","slug":"acme","company":"Acme"}]}',
                encoding="utf-8",
            )
            with (
                patch.dict("job_radar.pipeline.ADAPTERS", {"greenhouse": lambda _board: []}),
                patch("job_radar.cli.get_bot_token", return_value=""),
                patch("job_radar.cli.get_chat_id", return_value=""),
                patch("job_radar.notifications.request_json") as request,
            ):
                result = cli.main([
                    "run",
                    "--notify",
                    "--profile", str(_support.ROOT / "config" / "profile.example.json"),
                    "--boards", str(boards_file),
                    "--db", str(Path(directory) / "db.sqlite3"),
                    "--report", str(Path(directory) / "report.md"),
                ])
            self.assertEqual(result, 1)
            self.assertTrue((Path(directory) / "report.md").exists())
            request.assert_not_called()

    def test_one_board_error_does_not_hide_another_boards_jobs(self):
        boards = [Board("greenhouse", "ok", "Working Co"), Board("lever", "down", "Broken Co")]
        job = sample_job()
        job.board_slug = "ok"
        job.company = "Working Co"
        with TemporaryDirectory() as directory:
            store = Store(Path(directory) / "db.sqlite3")
            try:
                with patch.dict(
                    "job_radar.pipeline.ADAPTERS",
                    {
                        "greenhouse": lambda _board: [job],
                        "lever": lambda _board: (_ for _ in ()).throw(RuntimeError("board down")),
                    },
                ):
                    errors = scan_boards(boards, store)
                self.assertEqual(len(errors), 1)
                self.assertEqual(len(store.jobs()), 1)
                self.assertEqual({row["status"] for row in store.health()}, {"ok", "error"})
            finally:
                store.close()

    def test_git_ignores_local_config_database_and_reports(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / ".gitignore").write_text(
                (_support.ROOT / ".gitignore").read_text(encoding="utf-8"),
                encoding="utf-8",
            )
            subprocess.run(["git", "init", "-q"], cwd=root, check=True)
            paths = [
                Path(".env"),
                Path("config/profile.local.json"),
                Path("config/boards.local.json"),
                Path("config/sources.local.json"),
                Path("data/local.sqlite3"),
                Path("reports/latest.md"),
            ]
            for path in paths:
                target = root / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.touch()
                result = subprocess.run(
                    ["git", "check-ignore", "-q", "--no-index", str(path)],
                    cwd=root,
                    check=False,
                )
                self.assertEqual(result.returncode, 0, f"{path} should be ignored")


def load_test_profile():
    return load_profile(_support.ROOT / "config" / "profile.example.json")


if __name__ == "__main__":
    unittest.main()
