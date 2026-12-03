import _support

import re
import unittest


class GitHubWorkflowTests(unittest.TestCase):
    def test_daily_workflow_schedules_scan_notify_and_preserves_state(self):
        workflow = (
            _support.ROOT / ".github" / "workflows" / "job-radar-daily.yml"
        ).read_text(encoding="utf-8")
        self.assertIn("workflow_dispatch:", workflow)
        self.assertIn("notify_mode:", workflow)
        self.assertIn("with_jobspy:", workflow)
        self.assertRegex(workflow, re.compile(r"cron:\s*'37 1 \* \* \*'"))
        self.assertRegex(workflow, re.compile(r"cron:\s*'37 6 \* \* \*'"))
        self.assertRegex(workflow, re.compile(r"cron:\s*'37 11 \* \* \*'"))
        self.assertIn("contents: write", workflow)
        self.assertIn("timeout-minutes: 15", workflow)
        self.assertIn("TZ: Asia/Ho_Chi_Minh", workflow)
        self.assertIn("actions/checkout@v7", workflow)
        self.assertIn("actions/setup-python@v7", workflow)
        self.assertIn('python-version: "3.14"', workflow)
        self.assertIn('cache: "pip"', workflow)
        self.assertIn('cache-dependency-path: "pyproject.toml"', workflow)
        self.assertIn('pip install -e ".[jobspy]"', workflow)
        self.assertIn("config/sources.example.json", workflow)
        self.assertIn("python run.py run", workflow)
        self.assertIn("--sources", workflow)
        self.assertIn("--no-jobspy", workflow)
        self.assertIn("--with-jobspy", workflow)
        self.assertIn("--notify", workflow)
        self.assertIn("--notify-mode", workflow)
        self.assertIn("origin/state:job-radar.sqlite3", workflow)
        self.assertIn("HEAD:refs/heads/state", workflow)
        self.assertIn("chore(state): update scan state [skip ci]", workflow)
        self.assertIn("actions/cache/restore@v6", workflow)
        self.assertIn("actions/cache/save@v6", workflow)
        self.assertIn("actions/upload-artifact@v7", workflow)
        self.assertIn("JOB_RADAR_TELEGRAM_BOT_TOKEN", workflow)
        self.assertIn("JOB_RADAR_TELEGRAM_CHAT_ID", workflow)


if __name__ == "__main__":
    unittest.main()
