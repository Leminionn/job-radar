import _support

import json
import os
import unittest
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from job_radar import cli
from job_radar.config import PROVIDERS, load_profile, load_sources
from job_radar.models import Board, Job
from job_radar.pipeline import ADAPTERS, scan_sources
from job_radar.scoring import score_job
from job_radar.storage import Store, job_from_row


class IsolationIntegrationTests(unittest.TestCase):
    def test_all_18_providers_registered_and_local_configs_valid(self):
        self.assertEqual(set(ADAPTERS.keys()), PROVIDERS)
        self.assertEqual(len(ADAPTERS), 18)

        example_profile = load_profile(_support.ROOT / "config" / "profile.example.json")
        self.assertEqual(example_profile["max_min_years"], 2)

        example_boards, example_manual_links = load_sources(
            _support.ROOT / "config" / "sources.example.json"
        )
        self.assertGreaterEqual(len(example_boards), 25)
        self.assertGreaterEqual(len(example_manual_links), 4)
        for board in example_boards:
            self.assertIn(board.provider, ADAPTERS)

        local_profile_path = _support.ROOT / "config" / "profile.local.json"
        if local_profile_path.exists():
            local_profile = load_profile(local_profile_path)
            self.assertEqual(local_profile["max_min_years"], 2)

        local_sources_path = _support.ROOT / "config" / "sources.local.json"
        if local_sources_path.exists():
            local_boards, local_manual_links = load_sources(local_sources_path)
            self.assertGreaterEqual(len(local_boards), 25)
            self.assertGreaterEqual(len(local_manual_links), 4)
            for board in local_boards:
                self.assertIn(board.provider, ADAPTERS)

    def test_optional_jobspy_failure_does_not_fail_ats_telegram_or_exit_code(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            sources_file = root / "sources.json"
            sources_file.write_text(
                json.dumps(
                    {
                        "ats": [
                            {"provider": "greenhouse", "slug": "opswat", "company": "OPSWAT Vietnam"}
                        ],
                        "vn_boards": [
                            {"provider": "itviec", "slug": "itviec", "company": "ITviec", "optional": True}
                        ],
                        "jobspy": {
                            "enabled": True,
                            "optional": True,
                            "sites": ["linkedin"],
                            "location": "Ho Chi Minh City, Vietnam",
                            "queries": ["software engineer intern"],
                        },
                        "manual_links": [
                            {"name": "HCMIU", "url": "https://hcmiu.edu.vn/tin-tuc-su-kien/tin-tuyen-dung/"}
                        ],
                    }
                ),
                encoding="utf-8",
            )
            profile_path = _support.ROOT / "config" / "profile.example.json"
            db_path = root / "radar.sqlite3"
            report_path = root / "report.md"

            ats_job = Job(
                provider="greenhouse",
                board_slug="opswat",
                source_id="ops-1",
                company="OPSWAT Vietnam",
                title="Software Engineer Intern",
                location="Ho Chi Minh City, Vietnam",
                job_url="https://boards.greenhouse.io/opswat/jobs/1",
                apply_url="https://boards.greenhouse.io/opswat/jobs/1#app",
                posted_at=datetime.now(timezone.utc),
                description="Paid internship with C# .NET and SQL, chance to convert to full-time.",
            )

            with (
                patch.dict(
                    "job_radar.pipeline.ADAPTERS",
                    {
                        "greenhouse": lambda _board: [ats_job],
                        "itviec": lambda _board: (_ for _ in ()).throw(RuntimeError("HTTP 403 Forbidden")),
                        "jobspy": lambda _board: (_ for _ in ()).throw(RuntimeError("LinkedIn 429 rate limit")),
                    },
                ),
                patch("job_radar.notifications.send_telegram") as send_mock,
                patch.dict(
                    os.environ,
                    {"JOB_RADAR_TELEGRAM_BOT_TOKEN": "tok", "JOB_RADAR_TELEGRAM_CHAT_ID": "123"},
                    clear=False,
                ),
            ):
                # First run: ATS succeeds, optional itviec/jobspy fail -> exit 0, Telegram sent once
                exit_code = cli.main(
                    [
                        "run",
                        "--profile",
                        str(profile_path),
                        "--sources",
                        str(sources_file),
                        "--db",
                        str(db_path),
                        "--report",
                        str(report_path),
                        "--notify",
                        "--notify-mode",
                        "on-new",
                    ]
                )
                self.assertEqual(exit_code, 0)
                self.assertEqual(send_mock.call_count, 1)
                msg = send_mock.call_args.args[2]
                self.assertIn("Software Engineer Intern", msg)
                self.assertIn("OPSWAT Vietnam", msg)

                report_text = report_path.read_text(encoding="utf-8")
                self.assertIn("## Tier 1 (Khớp rõ)", report_text)
                self.assertIn("Software Engineer Intern", report_text)
                self.assertIn("LinkedIn 429 rate limit", report_text)
                self.assertIn("HTTP 403 Forbidden", report_text)
                self.assertIn("## Manual links", report_text)

                # Second run with no new jobs -> on-new sends 0 messages (zero spam), still exit 0
                exit_code_2 = cli.main(
                    [
                        "run",
                        "--profile",
                        str(profile_path),
                        "--sources",
                        str(sources_file),
                        "--db",
                        str(db_path),
                        "--report",
                        str(report_path),
                        "--notify",
                        "--notify-mode",
                        "on-new",
                    ]
                )
                self.assertEqual(exit_code_2, 0)
                self.assertEqual(send_mock.call_count, 1)

    def test_no_jobspy_flag_skips_jobspy_and_dotenv_is_loaded(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / ".env").write_text(
                "JOB_RADAR_TELEGRAM_BOT_TOKEN=dotenv-token\nJOB_RADAR_TELEGRAM_CHAT_ID=dotenv-chat\n",
                encoding="utf-8",
            )
            sources_file = root / "sources.json"
            sources_file.write_text(
                json.dumps(
                    {
                        "ats": [{"provider": "greenhouse", "slug": "opswat", "company": "OPSWAT"}],
                        "jobspy": {
                            "enabled": True,
                            "optional": True,
                            "sites": ["indeed"],
                            "queries": ["software engineer intern"],
                        },
                    }
                ),
                encoding="utf-8",
            )
            called_providers: list[str] = []

            def fake_adapter(board: Board) -> list[Job]:
                called_providers.append(board.provider)
                return []

            with (
                patch.object(cli, "ROOT", root),
                patch.dict(
                    "job_radar.pipeline.ADAPTERS",
                    {"greenhouse": fake_adapter, "jobspy": fake_adapter},
                ),
                patch.dict(os.environ, {}, clear=True),
            ):
                exit_code = cli.main(
                    [
                        "run",
                        "--profile",
                        str(_support.ROOT / "config" / "profile.example.json"),
                        "--sources",
                        str(sources_file),
                        "--db",
                        str(root / "db.sqlite3"),
                        "--report",
                        str(root / "report.md"),
                        "--no-jobspy",
                    ]
                )
                self.assertEqual(exit_code, 0)
                self.assertEqual(called_providers, ["greenhouse"])
                self.assertEqual(os.environ.get("JOB_RADAR_TELEGRAM_BOT_TOKEN"), "dotenv-token")
                self.assertEqual(os.environ.get("JOB_RADAR_TELEGRAM_CHAT_ID"), "dotenv-chat")

    def test_sqlite_provenance_round_trip_preserves_momo_talent_and_experience_filters(self):
        profile = load_profile(_support.ROOT / "config" / "profile.example.json")
        with TemporaryDirectory() as directory:
            store = Store(Path(directory) / "prov.sqlite3")
            try:
                momo_board = Board("momo", "momo", "MoMo")
                topdev_board = Board("topdev", "topdev", "TopDev")
                momo_job = Job(
                    provider="momo",
                    board_slug="momo",
                    source_id="20526",
                    company="MoMo",
                    title="Operations Engineering",
                    location="Ho Chi Minh City",
                    job_url="https://momo.careers/jobs/20526",
                    description="MoMo Talent program for final-year students. Requires Java and SQL.",
                    provenance={"is_momo_talent": True},
                )
                exp_job = Job(
                    provider="topdev",
                    board_slug="topdev",
                    source_id="td-999",
                    company="Example Tech",
                    title="Backend Developer",
                    location="Ho Chi Minh City",
                    job_url="https://topdev.vn/jobs/999",
                    description="Java Spring Boot backend development.",
                    provenance={"site_min_years": 3, "site_strict": True, "level_hint": "Middle"},
                )

                with patch.dict(
                    "job_radar.pipeline.ADAPTERS",
                    {
                        "momo": lambda _b: [momo_job],
                        "topdev": lambda _b: [exp_job],
                    },
                ):
                    summary = scan_sources([momo_board, topdev_board], store)

                self.assertEqual(summary.succeeded, 2)
                self.assertEqual(summary.required_errors, [])

                rows = {row["title"]: job_from_row(row) for row in store.jobs()}
                momo_fit = score_job(rows["Operations Engineering"], profile)
                self.assertEqual(momo_fit.disposition, "matched")
                self.assertEqual(momo_fit.tier, "tier1")
                self.assertIn("talent_program", momo_fit.flags)

                exp_fit = score_job(rows["Backend Developer"], profile)
                self.assertEqual(exp_fit.disposition, "excluded_experience")
                self.assertEqual(exp_fit.tier, "excluded")
            finally:
                store.close()


if __name__ == "__main__":
    unittest.main()
