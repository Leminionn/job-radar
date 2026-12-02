# Job Radar VN

A local, explainable CLI for finding **Ho Chi Minh City & Remote** IT internships, fresher, and junior software engineering roles across 25+ public employer ATS APIs, Vietnamese IT job boards, university career portals, and optional JobSpy search.

## Features

- **18 automated providers** across 5 layers:
  - **Direct ATS feeds**: Greenhouse, Lever, Ashby, SmartRecruiters, Workday, Oracle Cloud Recruiting
  - **Company & tech-park portals**: MoMo (`momo.careers`), Netcompany Vietnam, QTSC (Quang Trung Software City)
  - **Vietnam job boards**: VietnamWorks, TopDev, CareerLink, ITviec (optional), Ybox (optional)
  - **University career portals**: UIT Forum, FIT HCMUS, HCMUTE Career Hub
  - **JobSpy plugin (optional)**: Indeed, LinkedIn, Google Jobs (`pip install -e ".[jobspy]"`)
- **Explainable deterministic scoring & EN/VI experience parsing**:
  - Whole-word role, level, skill, and location matching (no false substring hits like `"intern"` in `"International"` or `"java"` in `"JavaScript"`).
  - Keeps `"0-3 years"`, `"1-3 năm"`, `"dưới 3 năm"`, and `"fresh graduates welcome"` / MoMo Talent programs cleanly while separating strict `>= 3` year roles into an **Excluded by Experience** audit table.
  - Two actionable tiers: **Tier 1 (Khớp rõ)** and **Tier 2 (Cần xem JD)**.
- **Failure isolation**: Optional sources (e.g., `jobspy`, `itviec`, `ybox`) warn and appear in **Source health** without blocking required ATS/VN sources or failing the run exit code.
- **Zero-spam Telegram notifications**:
  - `--notify-mode daily`: at most one digest per local calendar day.
  - `--notify-mode on-new`: sends only when unseen Tier 1 or Tier 2 matches exist (zero spam on quiet runs).

## Requirements

- Python 3.10+
- Standard library only for core + ATS + VN boards + university feeds
- Optional JobSpy support: `pip install -e ".[jobspy]"`

## Quick start (PowerShell)

```powershell
python -m unittest discover -s tests -v
python run.py doctor --profile config/profile.example.json --sources config/sources.example.json
python run.py demo
```

For your HCMC Software Engineering scan (using `config/profile.local.json` and `config/sources.local.json`):

```powershell
python run.py doctor
python run.py run --no-jobspy
# Or include JobSpy (requires pip install -e ".[jobspy]"):
python run.py run --with-jobspy
```

`demo` and `run` write the SQLite state database to `data/job-radar.sqlite3` and Markdown digest to `reports/latest.md`. Local configs, `.env`, databases, and reports are gitignored.

## Adding a company in 1 line

Edit `config/sources.local.json` and add one object to `"ats"`:

```json
{"provider": "greenhouse", "slug": "board-token", "company": "Company Name"}
{"provider": "lever", "slug": "site-slug", "company": "Company Name"}
{"provider": "ashby", "slug": "job-board-name", "company": "Company Name"}
{"provider": "smartrecruiters", "slug": "CompanySlug", "company": "Company Name", "country": "vn"}
{"provider": "workday", "slug": "company", "company": "Company Name", "host": "company.wd1.myworkdayjobs.com", "tenant": "company", "site": "External", "search_text": "Vietnam"}
{"provider": "oracle_cloud", "slug": "CX_3", "company": "Company Name", "host": "host.fa.ocs.oraclecloud.com"}
```

Run `python run.py doctor` to validate without making network requests.

## Local `.env` 4-step Telegram setup

1. Open [@BotFather](https://t.me/BotFather) on Telegram, run `/newbot` to create your bot, copy the bot token, and send `/start` to your new bot.
2. Copy `.env.example` to `.env` and paste your bot token:
   ```powershell
   Copy-Item .env.example .env
   ```
   Edit `.env` and set `JOB_RADAR_TELEGRAM_BOT_TOKEN=...`.
3. Discover your chat ID automatically (the CLI loads `.env` on startup):
   ```powershell
   python run.py telegram-chats
   ```
   Copy the printed `Chat ID` into `.env` as `JOB_RADAR_TELEGRAM_CHAT_ID=...`.
4. Verify delivery and run with notifications:
   ```powershell
   python run.py telegram-test
   python run.py run --notify --notify-mode on-new
   ```

## GitHub Actions scheduled alerts

The workflow [`.github/workflows/job-radar-daily.yml`](.github/workflows/job-radar-daily.yml) runs 3 times daily (`15 1,6,11 * * *` UTC = 08:15, 13:15, 18:15 Vietnam time) and supports manual dispatch:

1. Push the repository to GitHub and enable Actions.
2. Under **Settings → Secrets and variables → Actions → Secrets**, add:
   - `JOB_RADAR_TELEGRAM_BOT_TOKEN`
   - `JOB_RADAR_TELEGRAM_CHAT_ID`
3. Optionally, under **Settings → Secrets and variables → Actions → Variables**, add `JOB_RADAR_SOURCES_JSON` or `JOB_RADAR_PROFILE_JSON` to override the default [`config/sources.example.json`](config/sources.example.json) / [`config/profile.example.json`](config/profile.example.json).
4. Each run caches `data/job-radar.sqlite3`, executes offline unit tests, scans all configured sources with `--notify --notify-mode on-new`, and uploads `reports/latest.md` as a 14-day artifact.

## Data behavior and safety

- Uses read-only HTTPS GET/POST endpoints with host allowlists, finite timeouts, bounded response sizes, and retry on transient failures only.
- Does not bypass login walls, CAPTCHAs, Cloudflare challenges, or use proxy/anti-bot workarounds. Protected portals (HCMIU, TopCV, LinkedIn fallback) are surfaced in the **Manual Links** section of the report.
- A posting becomes **stale** only after 3 successful scans of its source omit it; failed sources do not increment miss counts.
- Reports omit full job descriptions and personal profile data.
