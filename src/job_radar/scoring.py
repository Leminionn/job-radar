from __future__ import annotations

import re
import unicodedata
from datetime import date, datetime, timedelta, timezone
from typing import Any

from job_radar.jd_parser import (
    deadline_label as format_deadline_label,
    detect_fresh_grad_welcome,
    experience_label,
    extract_deadline,
    extract_experience,
    extract_flags,
)
from job_radar.models import FitResult, Job

WEIGHTS = {"role": 30, "level": 25, "skills": 25, "location": 15, "recency": 5}
LIVE_ATS_PROVIDERS = {
    "greenhouse",
    "lever",
    "ashby",
    "smartrecruiters",
    "workday",
    "oracle_cloud",
    "momo",
    "netcompany",
    "demo",
}
UNIVERSITY_PROVIDERS = {"uit_forum", "fit_hcmus", "hcmute", "qtsc"}
BOARD_PROVIDERS = {"vietnamworks", "topdev", "careerlink", "itviec", "ybox", "jobspy"}
ICT_TZ = timezone(timedelta(hours=7))
GENERIC_IT_SOURCES = {"ybox", "uit_forum", "fit_hcmus", "hcmute"}
IT_ONLY_SOURCES = {"uit_forum", "fit_hcmus"}
COUNTRY_OR_REMOTE_TERMS = {"vietnam", "viet nam", "việt nam", "remote"}
UNKNOWN_LOCATIONS = {"", "unknown", "unspecified", "not specified", "not provided"}
GENERIC_VIETNAM_PATTERN = re.compile(
    r"(?:viet\s*nam)(?:\s*[-,/|]\s*(?:remote|hybrid|onsite|on-site))?",
    re.I,
)
_PATTERN_CACHE: dict[str, re.Pattern[str]] = {}


def _fold_vi(text: str) -> str:
    """Fold Vietnamese diacritics (including đ/Đ) to ASCII lowercase for resilient matching."""
    replaced = text.replace("đ", "d").replace("Đ", "D")
    nfd = unicodedata.normalize("NFD", replaced)
    stripped = "".join(ch for ch in nfd if unicodedata.category(ch) != "Mn")
    return stripped.casefold()


def _kw_pattern(term: str) -> re.Pattern[str]:
    key = term.casefold().strip()
    if key not in _PATTERN_CACHE:
        start = r"(?<!\w)" if re.match(r"\w", key) else ""
        end = r"(?!\w)" if re.search(r"\w$", key) else ""
        _PATTERN_CACHE[key] = re.compile(start + re.escape(key) + end)
    return _PATTERN_CACHE[key]


def _contains_any(text: str, terms: list[str] | object, *, fold: bool = False) -> bool:
    if not text or not isinstance(terms, list) or not terms:
        return False
    lowered = text.casefold()
    folded = _fold_vi(text) if fold else ""
    for term in terms:
        if not isinstance(term, str) or not term.strip():
            continue
        if _kw_pattern(term).search(lowered):
            return True
        if fold:
            folded_term = _fold_vi(term).strip()
            if len(folded_term) >= 3 and _kw_pattern(folded_term).search(folded):
                return True
    return False


def _parse_provenance_deadline(value: Any) -> date | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return date.fromisoformat(value.strip()[:10])
    except ValueError:
        return None


def score_job(job: Job, profile: dict[str, Any], now: datetime | None = None) -> FitResult:
    title = job.title.casefold()
    role_terms = profile.get("target_roles", [])
    level_terms = profile.get("levels", [])
    skill_terms = profile.get("skills", [])
    location_terms = profile.get("locations", [])
    role_exclusions = profile.get("exclude_roles", [])
    level_exclusions = profile.get("exclude_levels", [])
    soft_level_exclusions = profile.get("soft_exclude_levels", [])
    location_exclusions = profile.get("exclude_locations", [])
    max_min_years = profile.get("max_min_years", 2)
    if isinstance(max_min_years, bool) or not isinstance(max_min_years, (int, float)):
        max_min_years = 2
    max_age_days_board = profile.get("max_age_days_board", 21)
    if isinstance(max_age_days_board, bool) or not isinstance(max_age_days_board, (int, float)):
        max_age_days_board = 21
    max_age_days_university = profile.get("max_age_days_university", 30)
    if isinstance(max_age_days_university, bool) or not isinstance(max_age_days_university, (int, float)):
        max_age_days_university = 30

    reference = now or datetime.now(timezone.utc)
    if reference.tzinfo is None:
        reference = reference.replace(tzinfo=timezone.utc)
    today_ict = reference.astimezone(ICT_TZ).date()

    age_days: int | None = None
    if job.posted_at is not None:
        posted = job.posted_at
        if posted.tzinfo is None:
            posted = posted.replace(tzinfo=timezone.utc)
        age_days = max(0, (reference - posted).days)

    effective_provider = str(job.provenance.get("provider") or job.provider or "").lower()
    deadline = _parse_provenance_deadline(job.provenance.get("deadline_at"))
    if deadline is None:
        deadline = extract_deadline(
            f"{job.title}\n{job.description}",
            reference_date=today_ict,
        )
    dl_at = deadline.isoformat() if deadline is not None else None
    dl_label = format_deadline_label(deadline, today_ict)

    flags = extract_flags(f"{job.title}\n{job.description}")
    if job.provenance.get("is_momo_talent") and "talent_program" not in flags:
        flags.append("talent_program")

    fresh_grad_welcome = detect_fresh_grad_welcome(
        job.title, job.description, job.provenance
    )
    exp_info = extract_experience(job.description) if job.description.strip() else None
    site_min_years = job.provenance.get("site_min_years")
    site_strict = bool(job.provenance.get("site_strict", False))

    if exp_info is not None:
        exp_label = experience_label(exp_info)
    elif site_min_years is not None:
        exp_label = experience_label(
            {
                "min_years": float(site_min_years),
                "strict": site_strict,
                "optional": False,
            }
        )
    elif not job.description.strip():
        exp_label = "Chưa đọc được JD"
    else:
        exp_label = experience_label(None)

    def _excluded(reason: str, disposition: str = "excluded") -> FitResult:
        return FitResult(
            0,
            disposition,
            {key: None for key in WEIGHTS},
            [reason],
            tier="excluded",
            experience_label=exp_label,
            flags=flags,
            deadline_at=dl_at,
            deadline_label=dl_label,
        )

    if _contains_any(title, profile.get("exclude_titles", []), fold=True):
        return _excluded("Title matches a hard exclusion")
    if _contains_any(title, role_exclusions, fold=True):
        return _excluded("Role matches a hard exclusion")
    if _contains_any(title, level_exclusions, fold=True):
        return _excluded("Level matches a hard exclusion")

    title_level_match = _contains_any(title, level_terms, fold=True)
    level_hint = job.provenance.get("level_hint")
    if level_hint == "__senior__" and not title_level_match and not fresh_grad_welcome:
        return _excluded("Site level hint marks role as senior")
    if (
        _contains_any(title, soft_level_exclusions, fold=True)
        and not title_level_match
        and not fresh_grad_welcome
        and level_hint not in {"Intern", "Fresher", "Junior"}
    ):
        return _excluded("Level matches a soft exclusion")

    loc_text = (job.location or "").strip()
    loc_lower = loc_text.casefold()
    known_location = loc_lower not in UNKNOWN_LOCATIONS
    preferred_cities = (
        [
            str(loc)
            for loc in location_terms
            if isinstance(loc, str) and _fold_vi(loc).strip() not in COUNTRY_OR_REMOTE_TERMS
        ]
        if isinstance(location_terms, list)
        else []
    )
    if (
        _contains_any(loc_text, location_exclusions, fold=True)
        and job.remote is not True
        and not _contains_any(loc_text, preferred_cities, fold=True)
    ):
        return _excluded("Location matches a hard exclusion")

    if job.remote is False and isinstance(location_exclusions, list) and "remote" in [
        str(item).casefold() for item in location_exclusions
    ]:
        return _excluded("On-site role excluded by location preferences")

    is_generic_vietnam = bool(GENERIC_VIETNAM_PATTERN.fullmatch(_fold_vi(loc_text)))
    if (
        job.remote is False
        and known_location
        and isinstance(location_terms, list)
        and location_terms
        and not is_generic_vietnam
        and not _contains_any(loc_text, location_terms, fold=True)
    ):
        return _excluded("On-site location is outside configured locations")

    required_checks: list[tuple[float, bool]] = []
    if exp_info is not None and not exp_info.get("optional"):
        required_checks.append((float(exp_info["min_years"]), bool(exp_info.get("strict"))))
    if site_min_years is not None:
        required_checks.append((float(site_min_years), site_strict))

    if not fresh_grad_welcome and any(
        years > max_min_years or (strict and years >= max_min_years)
        for years, strict in required_checks
    ):
        return _excluded(
            f"Required experience exceeds {max_min_years} years",
            disposition="excluded_experience",
        )

    if deadline is not None and deadline < today_ict:
        return _excluded(
            f"Application deadline passed ({dl_at})",
            disposition="expired",
        )
    if deadline is None and age_days is not None and effective_provider not in LIVE_ATS_PROVIDERS:
        if effective_provider in BOARD_PROVIDERS and age_days > max_age_days_board:
            return _excluded(
                f"Job board posting older than {max_age_days_board} days ({age_days}d)",
                disposition="expired",
            )
        if effective_provider in UNIVERSITY_PROVIDERS and age_days > max_age_days_university:
            return _excluded(
                f"University/tech-park posting older than {max_age_days_university} days ({age_days}d)",
                disposition="expired",
            )

    description = job.description.casefold()
    role: int | None = 100 if _contains_any(title, role_terms, fold=True) else None
    if role is None and job.provider in GENERIC_IT_SOURCES:
        if _contains_any(
            title,
            ["it", "cntt", "công nghệ thông tin", "lập trình", "phần mềm"],
            fold=True,
        ) or (job.provider in IT_ONLY_SOURCES and (title_level_match or fresh_grad_welcome)):
            role = 100

    hint_entry = level_hint in {"Intern", "Fresher", "Junior"}
    years_entry = any(years <= max_min_years for years, _ in required_checks)
    confirmed_entry = title_level_match or fresh_grad_welcome or years_entry or hint_entry

    known_levels = [
        "intern",
        "internship",
        "fresher",
        "new grad",
        "graduate",
        "junior",
        "entry level",
        "entry-level",
        "associate",
        "mid-level",
        "mid level",
        "intermediate",
        "senior",
        "staff",
        "principal",
        "lead",
        "manager",
        "director",
    ]
    if confirmed_entry:
        level: int | None = 100
    elif _contains_any(title, known_levels):
        level = 0
    else:
        level = None

    if isinstance(skill_terms, list) and skill_terms and job.description.strip():
        matching = sum(1 for skill in skill_terms if _contains_any(description, [str(skill)]))
        skills: int | None = round(100 * matching / len(skill_terms))
    else:
        skills = None

    if job.remote is True or _contains_any(
        loc_text, ["remote", "vietnam", "viet nam", "việt nam"], fold=True
    ):
        location: int | None = 100
    elif known_location and isinstance(location_terms, list) and location_terms:
        location = 100 if _contains_any(loc_text, location_terms, fold=True) else 0
    else:
        location = None

    if age_days is None:
        recency = None
    else:
        recency = 100 if age_days <= 7 else 60 if age_days <= 30 else 20 if age_days <= 90 else 0

    components = {
        "role": role,
        "level": level,
        "skills": skills,
        "location": location,
        "recency": recency,
    }
    known = [(key, value) for key, value in components.items() if value is not None]
    if not known:
        return FitResult(
            None,
            "unknown",
            components,
            ["Insufficient evidence to calculate fit"],
            tier="unknown",
            experience_label=exp_label,
            flags=flags,
            deadline_at=dl_at,
            deadline_label=dl_label,
        )

    total_weight = sum(WEIGHTS[key] for key, _ in known)
    total = round(sum(WEIGHTS[key] * value for key, value in known) / total_weight)
    reasons = [
        f"{key}: {'unknown' if value is None else f'{value}/100'}"
        for key, value in components.items()
    ]

    years_unknown = exp_info is None and site_min_years is None
    role_ok = (not role_terms) or (role == 100) or bool(job.provenance.get("is_momo_talent"))
    if confirmed_entry and role_ok and total >= 60:
        disposition, tier = "matched", "tier1"
    elif role == 100 and location == 100 and total >= 50 and level is None and years_unknown:
        disposition, tier = "review_jd", "tier2"
    else:
        disposition, tier = "low_fit", "low_fit"

    return FitResult(
        total,
        disposition,
        components,
        reasons,
        tier=tier,
        experience_label=exp_label,
        flags=flags,
        deadline_at=dl_at,
        deadline_label=dl_label,
    )
