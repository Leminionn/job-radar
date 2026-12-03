from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any


@dataclass(frozen=True)
class Board:
    provider: str
    slug: str
    company: str
    optional: bool = False
    enabled: bool = True
    options: dict[str, Any] = field(default_factory=dict)


@dataclass
class Job:
    provider: str
    board_slug: str
    source_id: str
    company: str
    title: str
    location: str | None = None
    remote: bool | None = None
    workplace_type: str | None = None
    job_url: str | None = None
    apply_url: str | None = None
    posted_at: datetime | None = None
    updated_at: datetime | None = None
    employment_type: str | None = None
    compensation: str | None = None
    description: str = ""
    provenance: dict[str, Any] = field(default_factory=dict)

    @property
    def identity(self) -> str:
        return f"{self.provider}:{self.board_slug}:{self.source_id}"


@dataclass
class FitResult:
    score: int | None
    disposition: str
    components: dict[str, int | None]
    reasons: list[str]
    tier: str = "tier1"
    experience_label: str = ""
    flags: list[str] = field(default_factory=list)
    deadline_at: str | None = None
    deadline_label: str = ""
