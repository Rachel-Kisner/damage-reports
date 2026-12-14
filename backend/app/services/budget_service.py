from collections.abc import Mapping

from .rehabilitation_service import is_rehabilitation_ready


def is_social_approval_required(report: Mapping[str, object]) -> bool:
    return (
        int(report["apartmentCount"]) > 24
        and not bool(report["hasSocialApproval"])
    )


def get_budget_eligibility(report: Mapping[str, object]) -> dict[str, bool]:
    social_approval_required = is_social_approval_required(report)
    budget_ready = (
        is_rehabilitation_ready(report) and not social_approval_required
    )
    return {
        "socialApprovalRequired": social_approval_required,
        "canOpenBudgetRequest": budget_ready,
        "readyForBudgetRelease": budget_ready,
    }
