import _support

import json
import unittest
from datetime import datetime, timedelta, timezone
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
    send_telegram_document,
)
from job_radar.storage import Store


class TelegramApiTests(unittest.TestCase):
    def test_send_telegram_uses_json_post_with_preview_disabled_and_parse_mode(self):
        response = {"ok": True, "result": {"message_id": 1}}
        with patch("job_radar.notifications.request_json", return_value=response) as request:
            send_telegram("12345:secret-token", "67890", "<b>hello</b>", parse_mode="HTML")
        args, kwargs = request.call_args
        self.assertIn("api.telegram.org", args[0])
        self.assertNotIn("12345:secret-token", str(response))
        self.assertEqual(kwargs["method"], "POST")
        payload = json.loads(kwargs["data"])
        self.assertEqual(payload["text"], "<b>hello</b>")
        self.assertEqual(payload["parse_mode"], "HTML")
        self.assertTrue(payload["disable_web_page_preview"])
        self.assertNotIn("bot_token", payload)

    def test_send_telegram_document_posts_multipart_form_data(self):
        response = {"ok": True, "result": {"message_id": 2}}
        with TemporaryDirectory() as tmp:
            report = Path(tmp) / "latest.md"
            report.write_bytes(b"# Report\n\nAll jobs here.")
            with patch("job_radar.notifications.request_json", return_value=response) as request:
                send_telegram_document("12345:secret-token", "67890", report, caption="Full report")
        args, kwargs = request.call_args
        self.assertIn("sendDocument", args[0])
        self.assertEqual(kwargs["method"], "POST")
        self.assertIn("multipart/form-data; boundary=", kwargs["headers"]["Content-Type"])
        body = kwargs["data"]
        self.assertIn(b'name="chat_id"\r\n\r\n67890', body)
        self.assertIn(b'name="caption"\r\n\r\nFull report', body)
        self.assertIn(b'filename="latest.md"', body)
        self.assertIn(b"# Report\n\nAll jobs here.", body)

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
            self.assertEqual(send.call_args.kwargs.get("parse_mode"), "HTML")
            self.assertTrue(send.call_args.kwargs.get("disable_web_page_preview"))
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

            sent2, count2 = send_daily_digest(
                self.store, self.profile, "bot-token", "chat-id", now=self.now, mode="on-new"
            )
            self.assertFalse(sent2)
            self.assertEqual(count2, 0)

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

    def test_splits_all_40_jobs_across_html_messages_and_uploads_report_document(self):
        split_store = Store(Path(self.temp.name) / "split.sqlite3")
        report_file = Path(self.temp.name) / "latest.md"
        report_file.write_text("# Job Radar VN\n", encoding="utf-8")
        try:
            jobs = []
            for idx in range(30):
                jobs.append(
                    Job(
                        provider="greenhouse",
                        board_slug="acme",
                        source_id=f"t1-{idx}",
                        company='Acme <Tech> & "Partners" ' + ("Labs " * 4),
                        title=f"Junior Software Engineer <Track {idx}> & Core",
                        location="Ho Chi Minh City, Vietnam",
                        remote=False,
                        job_url=f"https://careers.example.com/jobs/t1-{idx}",
                        posted_at=self.now,
                        description="Python SQL REST API testing 0-2 years experience",
                    )
                )
            for idx in range(10):
                jobs.append(
                    Job(
                        provider="greenhouse",
                        board_slug="acme",
                        source_id=f"t2-{idx}",
                        company="Beta & Co",
                        title=f"Backend Developer <Node {idx}>",
                        location="Ho Chi Minh City, Vietnam",
                        remote=False,
                        job_url=f"https://careers.example.com/jobs/t2-{idx}",
                        posted_at=self.now,
                        description="Python SQL REST API",
                    )
                )
            split_store.record_success(Board("greenhouse", "acme", "Acme"), jobs)

            sleeps: list[float] = []
            with (
                patch("job_radar.notifications.send_telegram") as send_msg,
                patch("job_radar.notifications.send_telegram_document") as send_doc,
            ):
                sent, count = send_daily_digest(
                    split_store,
                    self.profile,
                    "bot-token",
                    "chat-id",
                    report_url="https://github.com/acme/job-radar/actions/runs/99",
                    now=self.now,
                    mode="on-new",
                    report_path=report_file,
                    sleep=sleeps.append,
                )

            self.assertTrue(sent)
            self.assertEqual(count, 40)
            self.assertGreater(send_msg.call_count, 1)
            self.assertEqual(len(sleeps), send_msg.call_count - 1)
            self.assertEqual(len(split_store.pending_notification_jobs()), 0)

            all_parts = [call.args[2] for call in send_msg.call_args_list]
            for part_idx, part in enumerate(all_parts, start=1):
                self.assertLessEqual(len(part), MAX_MESSAGE_LENGTH)
                self.assertTrue(part.startswith(f"[{part_idx}/{len(all_parts)}] "))
            for call in send_msg.call_args_list:
                self.assertEqual(call.kwargs.get("parse_mode"), "HTML")
                self.assertTrue(call.kwargs.get("disable_web_page_preview"))

            combined = "\n".join(all_parts)
            self.assertNotIn("more Tier 1", combined)
            self.assertNotIn("more Cần xem JD", combined)
            self.assertIn("&lt;Track 0&gt; &amp; Core", combined)
            self.assertIn("&quot;Partners&quot;", combined)
            for idx in range(30):
                self.assertIn(f"t1-{idx}", combined)
            for idx in range(10):
                self.assertIn(f"t2-{idx}", combined)
            self.assertIn("https://github.com/acme/job-radar/actions/runs/99", combined)

            send_doc.assert_called_once()
            self.assertEqual(send_doc.call_args.args[2], report_file)
            self.assertIn("40 jobs", send_doc.call_args.kwargs.get("caption", ""))
        finally:
            split_store.close()

    def test_document_upload_failure_does_not_fail_or_rollback_text_delivery(self):
        report_file = Path(self.temp.name) / "latest.md"
        report_file.write_text("# Report\n", encoding="utf-8")
        with (
            patch("job_radar.notifications.send_telegram") as send_msg,
            patch(
                "job_radar.notifications.send_telegram_document",
                side_effect=NotificationError("document too large"),
            ),
        ):
            sent, count = send_daily_digest(
                self.store,
                self.profile,
                "bot-token",
                "chat-id",
                now=self.now,
                mode="on-new",
                report_path=report_file,
            )
        self.assertTrue(sent)
        self.assertEqual(count, 1)
        send_msg.assert_called_once()
        self.assertEqual(len(self.store.pending_notification_jobs()), 0)

    def test_displays_posted_date_and_deadline_countdown_and_sorts_fresh_first(self):
        fresh_store = Store(Path(self.temp.name) / "fresh.sqlite3")
        try:
            ref = datetime(2026, 11, 30, 1, 0, tzinfo=timezone.utc)
            fresh_store.record_success(
                Board("greenhouse", "acme", "Acme"),
                [
                    Job(
                        provider="greenhouse",
                        board_slug="acme",
                        source_id="older-1",
                        company="Acme",
                        title="Junior Python Backend Engineer (Older)",
                        location="Ho Chi Minh City",
                        remote=False,
                        job_url="https://careers.example.com/jobs/older",
                        posted_at=ref - timedelta(days=5),
                        description="Python SQL REST API testing",
                    ),
                    Job(
                        provider="greenhouse",
                        board_slug="acme",
                        source_id="fresh-1",
                        company="Acme",
                        title="Junior Python Backend Engineer (Fresh)",
                        location="Ho Chi Minh City",
                        remote=False,
                        job_url="https://careers.example.com/jobs/fresh",
                        posted_at=ref,
                        description="Python SQL REST API testing. Deadline: 05/12/2026.",
                    ),
                    Job(
                        provider="greenhouse",
                        board_slug="acme",
                        source_id="t2-1",
                        company="Beta",
                        title="Software Engineer",
                        location="Ho Chi Minh City",
                        remote=False,
                        job_url="https://careers.example.com/jobs/t2",
                        posted_at=ref - timedelta(days=2),
                        description="Python SQL REST API. Hạn nộp: 03/12/2026.",
                    ),
                ],
            )
            with patch("job_radar.notifications.send_telegram") as send_msg:
                sent, count = send_daily_digest(
                    fresh_store,
                    self.profile,
                    "bot-token",
                    "chat-id",
                    now=ref,
                    mode="on-new",
                )
            self.assertTrue(sent)
            self.assertEqual(count, 3)
            message = send_msg.call_args.args[2]
            self.assertLess(
                message.index("Junior Python Backend Engineer (Fresh)"),
                message.index("Junior Python Backend Engineer (Older)"),
            )
            self.assertIn("📅 Hôm nay", message)
            self.assertIn("📅 5d ago", message)
            self.assertIn("📅 2d ago", message)
            self.assertIn("⏳ Còn 5 ngày (hạn 05/12)", message)
            self.assertIn("⏳ Còn 3 ngày (hạn 03/12)", message)
        finally:
            fresh_store.close()


if __name__ == "__main__":
    unittest.main()
