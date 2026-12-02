# Unified Job Hunter Design Spec

**Date:** 2026-12-02  
**Status:** Implemented

## Goal

Consolidate `daily-vietnam-job-search` (multi-source Vietnam IT scraping, EN/VI JD experience parsing, university boards, LinkedIn/JobSpy coverage) into `job-radar-vn` as a single, testable, fail-isolated Python package with SQLite persistence, explainable Tier 1/Tier 2 Markdown reporting, and zero-spam Telegram alerts.

## Architecture

1. **Core Models, HTTP, Config, JD Parser & Scoring (`models.py`, `http.py`, `config.py`, `jd_parser.py`, `scoring.py`)**
   - `Board` carries `provider`, `slug`, `company`, `optional`, `enabled`, and `options`.
   - `FitResult` carries `score`, `disposition` (`matched`, `review_jd`, `low_fit`, `unknown`, `excluded`, `excluded_experience`), `components`, `reasons`, `tier` (`tier1`, `tier2`, `excluded`), `experience_label`, and `flags` (`convert`, `paid`, `talent_program`).
   - `http.py` provides `request_json` and `request_text` with exact and suffix (`.myworkdayjobs.com`, `.oraclecloud.com`) host allowlists plus explicit `allowed_ports` support (for HCMUTE `:8443`).
   - `config.py` loads `.env` (`load_dotenv`), unified `sources.json` (`load_sources` returning `(boards, manual_links)`), legacy `boards.json` (`load_boards`), and `profile.json` (`max_min_years`, `soft_exclude_levels`).
   - `jd_parser.py` extracts EN/VI experience requirements (`min_years`, `strict`, `optional`, `snippet`), compensation/conversion flags, and fresh-graduate welcome signals (`detect_fresh_grad_welcome`).
   - `scoring.py` enforces whole-word matching, HCMC/Remote vs. excluded-city location logic, EN/VI experience cutoff keeping `0-3 years` / `fresh graduates welcome` / MoMo Talent roles, and Tier 1 (`matched`) vs. Tier 2 (`review_jd`) classification.

2. **18 Providers (`src/job_radar/providers/`)**
   - ATS: `greenhouse`, `lever`, `ashby`, `smartrecruiters`, `workday`, `oracle_cloud`.
   - Company & Tech Park: `momo`, `netcompany`, `qtsc`.
   - Vietnam Boards: `vietnamworks`, `topdev`, `careerlink`, `itviec`, `ybox`.
   - Universities: `uit_forum`, `fit_hcmus`, `hcmute`.
   - Optional Plugin: `jobspy` (`indeed`, `linkedin`, `google` via `python-jobspy`).

3. **Pipeline, Storage, Report, Notifications & CLI (`pipeline.py`, `storage.py`, `report.py`, `notifications.py`, `cli.py`)**
   - `pipeline.scan_sources` isolates every board in its own `try/except`, returning `ScanSummary(succeeded, required_errors, optional_errors)` while `scan_boards` stays backward-compatible.
   - `storage.job_from_row` deserializes `row["provenance"]` JSON safely so `is_momo_talent`, `site_min_years`, `site_strict`, and `level_hint` survive SQLite round-trips.
   - `report.render_report` renders **Tier 1 (Khớp rõ)**, **Tier 2 (Cần xem JD)**, **Priority highlights** (`💰 có lương` / `🎯 chuyển chính thức`), **Excluded by Experience**, **Source health**, and **Manual Links** while escaping all Markdown/HTML and omitting full descriptions.
   - `notifications.send_daily_digest` supports `mode="daily"` and `mode="on-new"` (silent no-op when no unseen Tier 1/2 matches exist; up to 8 Tier 1 + 3 compact Tier 2 items within 3900 chars).
   - `cli.py` loads `.env`, defaults `--sources` to `config/sources.local.json` (falling back to `config/boards.local.json`), supports `--boards`, `--with-jobspy` / `--no-jobspy`, and `--notify-mode`, and exits `0` when only optional sources fail.
