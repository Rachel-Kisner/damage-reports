from collections.abc import Mapping
from pathlib import Path

# Buildings domain: the "ready for settlement opening" calculation. The
# appraiser and authority results arrive through the other domains' APIs.
from ...services import return_home_package_pdf_service


_ELIGIBLE_APPRAISER_SEVERITIES = {"MINOR", "MODERATE"}


def _has_saved_return_home_package(filename: object) -> bool:
    if not isinstance(filename, str) or not filename:
        return False

    path = Path(filename)
    if path.name != filename or path.suffix.lower() != ".pdf":
        return False

    return (
        return_home_package_pdf_service.PACKAGE_DIRECTORY / filename
    ).is_file()


def calculate_community_opening_readiness(
    report: Mapping[str, object],
    *,
    appraiser_severity: str | None,
    authority_approved: bool,
) -> dict[str, bool]:
    appraiser_assessment_exists = bool(report["appraiserAssessmentExists"])
    awaiting_appraiser_assessment = not appraiser_assessment_exists
    awaiting_local_authority_approval = (
        not bool(report["localAuthorityApprovalExists"])
        or not authority_approved
    )
    # The conditions that already exist in the system, checked against the
    # current data with the existing central rules (no duplicated rules):
    # damage photos, engineer report, eligibility check and social approval
    # (canOpenBudgetRequest), an actual budget request and a saved package.
    existing_conditions_met = (
        bool(report["canOpenBudgetRequest"])
        and bool(report["budgetRequestExists"])
        and _has_saved_return_home_package(
            report.get("returnHomePackageFilename")
        )
    )
    has_other_blockers = (
        not existing_conditions_met or appraiser_severity == "SEVERE"
    )

    return {
        "communityOpeningEligible": (
            existing_conditions_met
            and appraiser_assessment_exists
            and appraiser_severity in _ELIGIBLE_APPRAISER_SEVERITIES
            and not awaiting_local_authority_approval
        ),
        "awaitingAppraiserAssessment": awaiting_appraiser_assessment,
        "awaitingLocalAuthorityApproval": awaiting_local_authority_approval,
        "hasOtherCommunityOpeningBlockers": has_other_blockers,
    }
