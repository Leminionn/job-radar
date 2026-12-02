import _support

import json
import unittest
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from job_radar.config import load_profile
from job_radar.http import FetchError
from job_radar.models import Board, Job
from job_radar.notifications import (
    MAX_MESSAGE_LENGTH,
    NotificationError,
    discover_chats,
    send_daily_digest,
    send_telegram,
)
from job_radar.storage import Store


class TelegramApiTests(unittest.TestCase):
    def test_send_telegram_uses_json_post_and_does_not_log_credentials(self):
        response = {"ok": True, "result": {"message_id": 1}}
        with patch("job_radar.notifications.request_json", return_value=response) as request:
            send_telegram("12345:secret-token", "67890", "hello")
        args, kwargs = request.call_args
        self.assertIn("api.telegram.org", args[0])
        self.assertNotIn("12345:secret-token", str(response))
        self.assertEqual(kwargs["method"], "POST")
        self.assertEqual(json.loads(kwargs["data"])["text"], "hello")
        self.assertNotIn("bot_token", json.loads(kwargs["data"]))

    def test_non_success_response_raises_safe_error(self):
        with patch(
            "job_radar.notifications.request_json",
            return_value={"ok": False, "description": "bad request"},
        ):
            with self.assertRaisesRegex(NotificationError, "Telegram rejected"):
                send_telegram("token", "chat", "hello")

    def test_chat_discovery_reads_private_message_chat_ids(self):
        response = {
            "ok": True,
            "result": [
                {"message": {"chat": {"id": 1234, "type": "private"}}},
                {"message": {"chat": {"id": 1234, "type": "private"}}},
                {"channel_post": {"chat": {"id": -55, "type": "channel"}}},
            ],
        }
        with patch("job_radar.notifications.request_json", return_value=response):
            self.assertEqual(
                discover_chats("bot-token"),
                [("-55", "channel"), ("1234", "private")],
            )


class DailyDigestTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.store = Store(Path(self.temp.name) / "daily.sqlite3")
        self.profile = load_profile(_support.ROOT / "config" / "profile.example.json")
        now = datetime(2026, 11, 30, 1, 0, tzinfo=timezone.utc)
        self.store.record_success(
            Board("greenhouse", "acme", "Acme"),
            [
                Job(
                    provider="greenhouse",
                    board_slug="acme",
                    source_id="posting-1",
                    company="Acme",
                    title="Junior Python Backend Engineer",
                    location="Vietnam",
                    remote=False,
                    job_url="https://careers.example.com/jobs/1",
                    apply_url="https://careers.example.com/jobs/1/apply",
                    posted_at=now,
                    description="Python SQL REST API testing. Paid allowance and opportunity to convert to full-time.",
                )
            ],
        )
        self.now = now

    def tearDown(self):
        self.store.close()
        self.temp.cleanup()

    def test_sends_new_matches_once_per_local_day_and_records_only_after_success(self):
        with patch("job_radar.notifications.send_telegram") as send:
            sent, count = send_daily_digest(
                self.store,
                self.profile,
                "bot-token",
                "chat-id",
                report_url="https://github.com/acme/job-radar/actions/runs/10",
                now=self.now,
            )
            self.assertTrue(sent)
            self.assertEqual(count, 1)
            message = send.call_args.args[2]
            self.assertIn("Junior Python Backend Engineer", message)
            self.assertIn("Fit: 95/100", message)
            self.assertIn("greenhouse/acme", message)
            self.assertIn("💰", message)
            self.assertIn("🎯", message)
            self.assertIn("https://careers.example.com/jobs/1/apply", message)
            self.assertIn("https://github.com/acme/job-radar/actions/runs/10", message)

            sent_again, count_again = send_daily_digest(
                self.store, self.profile, "", "", now=self.now
            )
        self.assertFalse(sent_again)
        self.assertEqual(count_again, 0)
        send.assert_called_once()

    def test_failed_delivery_does_not_mark_jobs_or_day_sent(self):
        with patch(
            "job_radar.notifications.send_telegram",
            side_effect=FetchError("HTTP 503 from api.telegram.org"),
        ):
            with self.assertRaises(FetchError):
                send_daily_digest(
                    self.store,
                    self.profile,
                    "bot-token",
                    "chat-id",
                    now=self.now,
                )
        self.assertEqual(len(self.store.pending_notification_jobs()), 1)
        self.assertFalse(self.store.daily_notification_sent(self.now.astimezone().date().isoformat()))

    def test_empty_results_still_produce_one_daily_status_message(self):
        empty_store = Store(Path(self.temp.name) / "empty.sqlite3")
        try:
            with patch("job_radar.notifications.send_telegram") as send:
                sent, count = send_daily_digest(
                    empty_store,
                    self.profile,
                    "bot-token",
                    "chat-id",
                    source_errors=True,
                    now=self.now,
                )
            self.assertTrue(sent)
            self.assertEqual(count, 0)
            self.assertIn("No new matching jobs", send.call_args.args[2])
            self.assertIn("may be partial", send.call_args.args[2])
        finally:
            empty_store.close()

    def test_missing_credentials_is_reported_without_marking_day(self):
        with self.assertRaisesRegex(NotificationError, "JOB_RADAR_TELEGRAM_BOT_TOKEN"):
            send_daily_digest(self.store, self.profile, "", "", now=self.now)
        self.assertEqual(len(self.store.pending_notification_jobs()), 1)

    def test_on_new_mode_skips_silently_when_empty_and_allows_multiple_same_day_sends(self):
        empty_store = Store(Path(self.temp.name) / "empty-on-new.sqlite3")
        try:
            with patch("job_radar.notifications.send_telegram") as send:
                sent, count = send_daily_digest(
                    empty_store,
                    self.profile,
                    "",
                    "",
                    now=self.now,
                    mode="on-new",
                )
            self.assertFalse(sent)
            self.assertEqual(count, 0)
            send.assert_not_called()
        finally:
            empty_store.close()

        with patch("job_radar.notifications.send_telegram") as send:
            sent1, count1 = send_daily_digest(
                self.store, self.profile, "bot-token", "chat-id", now=self.now, mode="on-new"
            )
            self.assertTrue(sent1)
            self.assertEqual(count1, 1)

            # Second run with no new unseen jobs skips silently (0 spam)
            sent2, count2 = send_daily_digest(
                self.store, self.profile, "bot-token", "chat-id", now=self.now, mode="on-new"
            )
            self.assertFalse(sent2)
            self.assertEqual(count2, 0)

            # Later same day: new Tier 1 + Tier 2 jobs arrive; must send without PK conflict
            self.store.record_success(
                Board("lever", "beta", "Beta"),
                [
                    Job(
                        provider="lever",
                        board_slug="beta",
                        source_id="posting-2",
                        company="Beta",
                        title="Software Engineer",
                        location="Vietnam",
                        remote=False,
                        job_url="https://jobs.lever.co/beta/2",
                        posted_at=self.now,
                        description="Python SQL REST API",
                    )
                ],
            )
            sent3, count3 = send_daily_digest(
                self.store, self.profile, "bot-token", "chat-id", now=self.now, mode="on-new"
            )
            self.assertTrue(sent3)
            self.assertEqual(count3, 1)
            self.assertIn("Cần xem JD", send.call_args.args[2])
            self.assertEqual(send.call_count, 2)

    def test_message_caps_tier1_at_8_tier2_at_3_and_respects_max_length(self):
        jobs = []
        for idx in range(10):
            jobs.append(
                Job(
                    provider="greenhouse",
                    board_slug="acme",
                    source_id=f"t1-{idx}",
                    company="Acme Corp " * 3,
                    title=f"Junior Software Engineer Track {idx}",
                    location="Vietnam",
                    remote=False,
                    job_url=f"https://careers.example.com/jobs/t1-{idx}",
                    posted_at=self.now,
                    description="Python SQL REST API testing 0-2 years experience",
                )
            )
        for idx in range(5):
            jobs.append(
                Job(
                    provider="greenhouse",
                    board_slug="acme",
                    source_id=f"t2-{idx}",
                    company="Acme Corp",
                    title=f"Backend Developer Track {idx}",
                    location="Vietnam",
                    remote=False,
                    job_url=f"https://careers.example.com/jobs/t2-{idx}",
                    posted_at=self.now,
                    description="Python SQL REST API",
                )
            )
        self.store.record_success(Board("greenhouse", "acme", "Acme"), jobs)
        with patch("job_radar.notifications.send_telegram") as send:
            sent, count = send_daily_digest(
                self.store,
                self.profile,
                "bot-token",
                "chat-id",
                report_url="https://github.com/acme/job-radar/actions/runs/99",
                now=self.now,
                mode="on-new",
            )
        self.assertTrue(sent)
        self.assertEqual(count, 16)
        message = send.call_args.args[2]
        self.assertLessEqual(len(message), MAX_MESSAGE_LENGTH)
        self.assertNotIn("9. ", message)
        self.assertIn("Cần xem JD (5):", message)
        self.assertIn("https://github.com/acme/job-radar/actions/runs/99", message)


if __name__ == "__main__":
    unittest.main()
