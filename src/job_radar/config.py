from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from job_radar.models import Board

PROVIDERS = {
    "greenhouse",
    "lever",
    "ashby",
    "smartrecruiters",
    "workday",
    "oracle_cloud",
    "momo",
    "netcompany",
    "qtsc",
    "vietnamworks",
    "topdev",
    "careerlink",
    "itviec",
    "ybox",
    "uit_forum",
    "fit_hcmus",
    "hcmute",
    "jobspy",
}
SOURCE_LIST_SECTIONS = ("ats", "company_careers", "vn_boards", "universities")
UNIFIED_SECTIONS = (*SOURCE_LIST_SECTIONS, "jobspy", "manual_links")
RESERVED_BOARD_KEYS = {"provider", "slug", "company", "optional", "enabled"}
SLUG_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")


class ConfigError(ValueError):
    pass


def load_dotenv(path: Path) -> None:
    """Load KEY=VALUE pairs from a .env file into os.environ without overwriting existing vars."""
    if not path.is_file():
        return
    try:
        content = path.read_text(encoding="utf-8")
    except OSError:
        return
    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if not key:
            continue
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        else:
            value = re.sub(r"\s+#.*$", "", value).strip()
        os.environ.setdefault(key, value)


def _read_object(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ConfigError(f"Configuration file not found: {path}") from exc
    except json.JSONDecodeError as exc:
        raise ConfigError(f"Invalid JSON in {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise ConfigError(f"Configuration root must be a JSON object: {path}")
    return value


def load_profile(path: Path) -> dict[str, Any]:
    profile = _read_object(path)
    required = ("target_roles", "levels", "skills", "locations", "exclude_titles")
    optional = (
        "exclude_roles",
        "exclude_levels",
        "soft_exclude_levels",
        "exclude_locations",
    )
    for key in (*required, *optional):
        value = profile.get(key, [] if key in optional else None)
        if not isinstance(value, list) or not all(
            isinstance(item, str) and item.strip() for item in value
        ):
            raise ConfigError(f"profile.{key} must be a list of non-empty strings")
        profile.setdefault(key, value)
    if not profile["target_roles"] or not profile["levels"]:
        raise ConfigError("profile.target_roles and profile.levels cannot be empty")
    max_min_years = profile.get("max_min_years", 2)
    if isinstance(max_min_years, bool) or not isinstance(max_min_years, int) or max_min_years < 0:
        raise ConfigError("profile.max_min_years must be a non-negative integer")
    profile["max_min_years"] = max_min_years
    for key, default in (("max_age_days_board", 21), ("max_age_days_university", 30)):
        val = profile.get(key, default)
        if isinstance(val, bool) or not isinstance(val, (int, float)) or val < 0:
            raise ConfigError(f"profile.{key} must be a non-negative number")
        profile[key] = val
    return profile


def _parse_board_entry(
    entry: object,
    section: str,
    index: int,
    seen: set[tuple[str, str]],
) -> Board | None:
    if not isinstance(entry, dict):
        raise ConfigError(f"{section}[{index}] must be an object")
    provider = entry.get("provider")
    slug = entry.get("slug")
    company = entry.get("company")
    optional = entry.get("optional", False)
    enabled = entry.get("enabled", True)

    if provider not in PROVIDERS:
        raise ConfigError(f"{section}[{index}].provider must be one of {sorted(PROVIDERS)}")
    if not isinstance(slug, str) or not SLUG_PATTERN.fullmatch(slug):
        raise ConfigError(f"{section}[{index}].slug contains invalid characters")
    if not isinstance(company, str) or not company.strip():
        raise ConfigError(f"{section}[{index}].company must be a non-empty string")
    if not isinstance(optional, bool):
        raise ConfigError(f"{section}[{index}].optional must be a boolean")
    if not isinstance(enabled, bool):
        raise ConfigError(f"{section}[{index}].enabled must be a boolean")

    if not enabled:
        return None

    key = (provider, slug.lower())
    if key in seen:
        raise ConfigError(f"Duplicate board configuration: {provider}/{slug}")
    seen.add(key)

    options: dict[str, Any] = {}
    if isinstance(entry.get("options"), dict):
        options.update(entry["options"])
    for k, v in entry.items():
        if k not in RESERVED_BOARD_KEYS and k != "options":
            options[k] = v

    return Board(
        provider=provider,
        slug=slug,
        company=company.strip(),
        optional=optional,
        enabled=True,
        options=options,
    )


def _parse_jobspy_section(
    jobspy: object,
    seen: set[tuple[str, str]],
) -> list[Board]:
    if not isinstance(jobspy, dict):
        raise ConfigError("sources.jobspy must be an object")
    enabled = jobspy.get("enabled", False)
    if not isinstance(enabled, bool):
        raise ConfigError("sources.jobspy.enabled must be a boolean")
    if not enabled:
        return []

    sites = jobspy.get("sites", [])
    if not isinstance(sites, list) or not all(
        isinstance(site, str) and SLUG_PATTERN.fullmatch(site) for site in sites
    ):
        raise ConfigError("sources.jobspy.sites must be a list of valid site identifiers")
    optional = jobspy.get("optional", True)
    if not isinstance(optional, bool):
        raise ConfigError("sources.jobspy.optional must be a boolean")

    base_options = {
        k: v for k, v in jobspy.items() if k not in {"enabled", "optional", "sites"}
    }
    boards: list[Board] = []
    for site in sites:
        key = ("jobspy", site.lower())
        if key in seen:
            raise ConfigError(f"Duplicate board configuration: jobspy/{site}")
        seen.add(key)
        boards.append(
            Board(
                provider="jobspy",
                slug=site,
                company=f"JobSpy ({site})",
                optional=optional,
                enabled=True,
                options={**base_options, "site": site},
            )
        )
    return boards


def load_sources(path: Path) -> tuple[list[Board], list[dict[str, str]]]:
    """Load unified sources.json or legacy boards.json into (boards, manual_links)."""
    config = _read_object(path)
    has_boards = "boards" in config
    has_unified = any(section in config for section in UNIFIED_SECTIONS)
    if not has_boards and not has_unified:
        raise ConfigError(
            "sources configuration must contain 'boards' or unified source sections"
        )

    boards: list[Board] = []
    seen: set[tuple[str, str]] = set()

    if has_boards:
        entries = config.get("boards")
        if not isinstance(entries, list):
            raise ConfigError("boards configuration must contain a 'boards' list")
        for index, entry in enumerate(entries):
            board = _parse_board_entry(entry, "boards", index, seen)
            if board is not None:
                boards.append(board)

    for section in SOURCE_LIST_SECTIONS:
        if section not in config or config[section] is None:
            continue
        entries = config[section]
        if not isinstance(entries, list):
            raise ConfigError(f"sources.{section} must be a list")
        for index, entry in enumerate(entries):
            board = _parse_board_entry(entry, section, index, seen)
            if board is not None:
                boards.append(board)

    if "jobspy" in config and config["jobspy"] is not None:
        boards.extend(_parse_jobspy_section(config["jobspy"], seen))

    manual_links: list[dict[str, str]] = []
    if "manual_links" in config and config["manual_links"] is not None:
        raw_links = config["manual_links"]
        if not isinstance(raw_links, list) or not all(isinstance(item, dict) for item in raw_links):
            raise ConfigError("sources.manual_links must be a list of objects")
        for item in raw_links:
            manual_links.append({str(k): str(v) for k, v in item.items() if v is not None})

    return boards, manual_links


def load_boards(path: Path) -> list[Board]:
    return load_sources(path)[0]
