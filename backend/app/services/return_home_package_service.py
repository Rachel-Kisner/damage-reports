from collections.abc import Mapping
from dataclasses import dataclass

from ..domains.buildings.schemas import ReportStatus
from .rehabilitation_service import is_ready_for_work_queue


@dataclass(frozen=True)
class ReturnHomePackageEligibility:
    eligible: bool
    budget_request_exists: bool
    reasons: tuple[str, ...]


def check_return_home_package_eligibility(
    report: Mapping[str, object],
    budget_request_exists: bool,
) -> ReturnHomePackageEligibility:
    reasons: list[str] = []

    # Engineer report + eligibility check: the existing central rule
    if not is_ready_for_work_queue(report):
        reasons.append(
            "An engineer report and an eligibility check are required"
        )
    if not budget_request_exists:
        reasons.append("An actual budget request must exist")
    if report["status"] != ReportStatus.REHABILITATION_COMPLETED.value:
        reasons.append("Rehabilitation must be completed")

    return ReturnHomePackageEligibility(
        eligible=not reasons,
        budget_request_exists=budget_request_exists,
        reasons=tuple(reasons),
    )
