# Source strategy

## Unified multi-layer architecture

Job Radar VN combines reliable employer ATS APIs, direct company career portals, Vietnamese IT job boards, university career hubs, and an optional JobSpy plugin in one explainable SQLite-backed pipeline. No adapter attempts to bypass login walls, CAPTCHAs, or anti-bot challenges.

| Layer | Providers | Access method & limits |
| --- | --- | --- |
| ATS APIs | `greenhouse`, `lever`, `ashby`, `smartrecruiters`, `workday`, `oracle_cloud` | Public HTTPS JSON endpoints (`boards-api.greenhouse.io`, `api.lever.co`, `api.ashbyhq.com`, `api.smartrecruiters.com`, `*.myworkdayjobs.com`, `*.oraclecloud.com`) with host allowlists and bounded pagination. |
| Company & tech park | `momo`, `netcompany`, `qtsc` | Public HTTPS HTML/Next.js endpoints (`momo.careers`, `netcompany.com`, `www.qtsc.com.vn`) with bounded detail-page fetches. |
| Vietnam job boards | `vietnamworks`, `topdev`, `careerlink`, `itviec` (optional), `ybox` (optional) | Public search APIs (`ms.vietnamworks.com`, `api.topdev.vn`) and public HTML/JSON feeds (`www.careerlink.vn`, `itviec.com`, `ybox.vn`). Optional boards tolerate anti-bot/403 blocks without failing the run. |
| Universities | `uit_forum`, `fit_hcmus`, `hcmute` | Public Discourse JSON (`forum.uit.edu.vn`), public DNN action endpoint (`www.fit.hcmus.edu.vn`), and public Career Hub REST API (`api.hcmute.edu.vn:8443`). |
| JobSpy plugin (optional) | `jobspy` (`indeed`, `linkedin`, `google`) | Lazy-loaded `python-jobspy` wrapper with per-query error isolation, no proxies, HTTPS-only URL filtering, and `optional=true` isolation. |
| Manual links | Configured in `manual_links` | Protected or non-API portals (HCMIU, HCMUT, TopCV, LinkedIn entry search fallback) rendered directly in the report for quick manual review. |

## Request and data integrity rules

- HTTPS and provider-host allowlists (with explicit port allowlists where needed, such as `api.hcmute.edu.vn:8443`); finite timeout, bounded response size, and finite retry for transient failures only.
- A successful empty result counts as a successful scan. A timeout, HTTP error, invalid JSON, or unexpected schema is recorded as a source error in `board_health` without incrementing miss counts.
- Required vs. optional isolation: failures in `optional=true` sources appear as warnings in stderr and in the **Source health** table, while exit code remains `0` unless a required source or requested notification fails.
- Provenance (`is_momo_talent`, `site_min_years`, `site_strict`, `level_hint`) is persisted as JSON in SQLite and deserialized on `job_from_row` so scoring and reporting behave identically across cached runs.
- A source observation is keyed by `(provider, board_slug, source_id)`. Exact HTTPS job URLs can link separate observations to one `job_key`; similar titles alone are never used for deduplication.
- Three successful board scans missing a source observation mark it `stale`, never `closed`.

## Notification delivery

- Telegram Bot API (`api.telegram.org`) with token and chat ID loaded from `.env` or environment variables / GitHub Actions secrets.
- Supports `daily` mode (one summary per local calendar day) and `on-new` mode (delivers only when unseen Tier 1 or Tier 2 matches exist, preventing spam on scheduled runs).
- Successful deliveries record `notification_state` per `job_key` (and safely `INSERT OR IGNORE` into `daily_notifications`) only after Telegram accepts the message.
