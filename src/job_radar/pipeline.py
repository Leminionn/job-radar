from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from job_radar.models import Board, Job
from job_radar.providers import (
    ashby,
    careerlink,
    greenhouse,
    itviec,
    jobspy_plugin,
    lever,
    momo,
    netcompany,
    oracle_cloud,
    qtsc,
    smartrecruiters,
    topdev,
    universities,
    vietnamworks,
    workday,
    ybox,
)
from job_radar.storage import Store

ADAPTERS: dict[str, Callable[[Board], list[Job]]] = {
    "greenhouse": greenhouse.fetch,
    "lever": lever.fetch,
    "ashby": ashby.fetch,
    "smartrecruiters": smartrecruiters.fetch,
    "workday": workday.fetch,
    "oracle_cloud": oracle_cloud.fetch,
    "momo": momo.fetch,
    "netcompany": netcompany.fetch,
    "qtsc": qtsc.fetch,
    "vietnamworks": vietnamworks.fetch,
    "topdev": topdev.fetch,
    "careerlink": careerlink.fetch,
    "itviec": itviec.fetch,
    "ybox": ybox.fetch,
    "uit_forum": universities.fetch_uit_forum,
    "fit_hcmus": universities.fetch_fit_hcmus,
    "hcmute": universities.fetch_hcmute,
    "jobspy": jobspy_plugin.fetch,
}


@dataclass
class ScanSummary:
    succeeded: int = 0
    required_errors: list[str] = field(default_factory=list)
    optional_errors: list[str] = field(default_factory=list)


def scan_sources(boards: list[Board], store: Store) -> ScanSummary:
    summary = ScanSummary()
    for board in boards:
        try:
            jobs = ADAPTERS[board.provider](board)
            store.record_success(board, jobs)
            summary.succeeded += 1
        except Exception as exc:
            message = f"{board.provider}/{board.slug}: {type(exc).__name__}: {exc}"
            store.record_error(board, message)
            if board.optional:
                summary.optional_errors.append(message)
            else:
                summary.required_errors.append(message)
    return summary


def scan_boards(boards: list[Board], store: Store) -> list[str]:
    summary = scan_sources(boards, store)
    return summary.required_errors + summary.optional_errors
