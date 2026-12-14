import json
import sqlite3
from dataclasses import dataclass

from ...database import sqlite_connection
from .schemas import (
    BuildingActivityResponse,
    DamageReportCreate,
    DamageReportReadinessUpdate,
    FamilyEmailUpdate,
    ReportStatus,
)
from ...domains.users.service import AuthenticatedUser
from ...services.activity_log_service import record_activity
# Other domains are used only through their public APIs
from ..assessments import api as appraiser_assessment_service
from ...services import building_access_service  # SPRINT 3 - NEW
from ...services import settlement_service  # SPRINT 3 - NEW
from ..municipal_approvals import api as local_authority_approval_service
from ...services.budget_service import get_budget_eligibility
from .community_opening import calculate_community_opening_readiness
from ...services.rehabilitation_service import (
    is_ready_for_work_queue,
    is_rehabilitation_ready,
)
from ...services.return_home_package_service import (
    check_return_home_package_eligibility,
)


@dataclass(frozen=True)
class ReportView:
    fields: dict[str, object]
    package_filename: str | None


class ReportNotFoundError(Exception):
    pass


class DuplicateReportError(Exception):
    pass


# SPRINT 3 - NEW: errors raised while choosing the settlement of a new report
class ReportSettlementUnknownError(Exception):
    pass


class ReportSettlementOutsideAreaError(Exception):
    pass


class ReportStatusTargetError(Exception):
    pass


class ReportStatusTransitionError(Exception):
    pass


class BudgetRequestBuildingNotFoundError(Exception):
    pass


class BudgetRequestNotEligibleError(Exception):
    pass


class BudgetRequestAlreadyExistsError(Exception):
    pass


class ActivityBuildingNotFoundError(Exception):
    pass


class ReturnHomePackageJobAlreadyActiveError(Exception):
    pass


class ReturnHomePackageJobBuildingsNotFoundError(Exception):
    def __init__(self, building_ids: list[int]) -> None:
        super().__init__(building_ids)
        self.building_ids = building_ids


def _assemble_report_view(
    row: sqlite3.Row,
    *,
    appraiser_readiness: appraiser_assessment_service.AppraiserAssessmentReadiness,
    approval_readiness: local_authority_approval_service.LocalAuthorityApprovalReadiness,
) -> ReportView:
    report = dict(row)
    city = report["address"].rsplit(",", 1)[-1].strip()
    report["city"] = city or None
    package_filename = report.get("returnHomePackageFilename")
    budget_request_exists = bool(report["budgetRequestExists"])
    report["budgetRequestExists"] = budget_request_exists
    report["appraiserAssessmentExists"] = appraiser_readiness.exists
    report["localAuthorityApprovalExists"] = approval_readiness.exists
    report["rehabilitationReady"] = is_rehabilitation_ready(report)
    report["workQueueReady"] = is_ready_for_work_queue(report)
    report.update(get_budget_eligibility(report))
    report["returnHomePackageEligible"] = (
        check_return_home_package_eligibility(
            report,
            budget_request_exists,
        ).eligible
    )
    report.update(
        calculate_community_opening_readiness(
            report,
            appraiser_severity=appraiser_readiness.severity,
            authority_approved=approval_readiness.authority_approved,
        )
    )
    report.pop("returnHomePackageFilename", None)
    return ReportView(fields=report, package_filename=package_filename)


# SPRINT 3 - CHANGE: the list can be limited to one settlement. A restricted
# user with no settlement gets an empty list (never "everything").
def list_report_views(
    *,
    restrict_to_settlement: bool = False,
    settlement_id: int | None = None,
) -> list[ReportView]:
    if restrict_to_settlement and settlement_id is None:
        return []
    settlement_filter = settlement_id if restrict_to_settlement else None
    with sqlite_connection() as connection:
        connection.row_factory = sqlite3.Row
        rows = connection.execute(
            """
            SELECT id, settlementId, reporterName, familyEmail, address,
                   damageType,
                   description, status,
                   hasDamagePhotos, hasEngineerReport, eligibilityChecked,
                   apartmentCount, hasSocialApproval,
                   returnHomePackageFilename,
                   EXISTS (
                       SELECT 1
                       FROM BudgetRequest
                       WHERE BudgetRequest.buildingId = DamageReport.id
                   ) AS budgetRequestExists
            FROM DamageReport
            WHERE ? IS NULL OR settlementId = ?
            """,
            (settlement_filter, settlement_filter),
        ).fetchall()

    report_ids = [row["id"] for row in rows]
    appraiser_readiness = appraiser_assessment_service.get_assessment_readiness(
        report_ids
    )
    approval_readiness = (
        local_authority_approval_service.get_approval_readiness(report_ids)
    )
    return [
        _assemble_report_view(
            row,
            appraiser_readiness=appraiser_readiness[row["id"]],
            approval_readiness=approval_readiness[row["id"]],
        )
        for row in rows
    ]


def get_report_view(report_id: int) -> ReportView | None:
    with sqlite_connection() as connection:
        connection.row_factory = sqlite3.Row
        row = connection.execute(
            """
            SELECT id, settlementId, reporterName, familyEmail, address,
                   damageType,
                   description, status,
                   hasDamagePhotos, hasEngineerReport, eligibilityChecked,
                   apartmentCount, hasSocialApproval,
                   returnHomePackageFilename,
                   EXISTS (
                       SELECT 1
                       FROM BudgetRequest
                       WHERE BudgetRequest.buildingId = DamageReport.id
                   ) AS budgetRequestExists
            FROM DamageReport
            WHERE id = ?
            """,
            (report_id,),
        ).fetchone()

    if row is None:
        return None

    appraiser_readiness = (
        appraiser_assessment_service.get_assessment_readiness([report_id])[
            report_id
        ]
    )
    approval_readiness = (
        local_authority_approval_service.get_approval_readiness([report_id])[
            report_id
        ]
    )
    return _assemble_report_view(
        row,
        appraiser_readiness=appraiser_readiness,
        approval_readiness=approval_readiness,
    )


# SPRINT 3 - NEW: decides which settlement a new report belongs to.
def _resolve_new_report_settlement(
    connection: sqlite3.Connection,
    report: DamageReportCreate,
    actor: AuthenticatedUser | None,
) -> int | None:
    if actor is not None and building_access_service.is_settlement_restricted(
        actor
    ):
        if actor.settlement_id is None:
            raise building_access_service.SettlementNotAssignedError
        if (
            report.settlementId is not None
            and report.settlementId != actor.settlement_id
        ):
            raise ReportSettlementOutsideAreaError
        return actor.settlement_id

    if report.settlementId is not None:
        if not settlement_service.settlement_exists(
            connection, report.settlementId
        ):
            raise ReportSettlementUnknownError
        return report.settlementId

    return settlement_service.find_settlement_id_by_name(
        connection,
        settlement_service.city_from_address(report.address),
    )


# SPRINT 3 - CHANGE: receives the acting user so the settlement can be set.
def create_report(
    report: DamageReportCreate,
    actor: AuthenticatedUser | None = None,
) -> int:
    with sqlite_connection() as connection:
        connection.execute("BEGIN IMMEDIATE")
        settlement_id = _resolve_new_report_settlement(
            connection, report, actor
        )
        duplicate = connection.execute(
            """
            SELECT 1
            FROM DamageReport
            WHERE reporterName = ?
              AND address = ?
              AND damageType = ?
            LIMIT 1
            """,
            (
                report.reporterName,
                report.address,
                report.damageType,
            ),
        ).fetchone()

        if duplicate is not None:
            raise DuplicateReportError

        cursor = connection.execute(
            """
            INSERT INTO DamageReport
                (reporterName, familyEmail, address, damageType, description,
                 status, settlementId)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                report.reporterName,
                report.familyEmail,
                report.address,
                report.damageType,
                report.description,
                ReportStatus.WAITING_FOR_VALIDATION.value,
                settlement_id,  # SPRINT 3 - NEW
            ),
        )
        report_id = cursor.lastrowid
        # WAITING_FOR_VALIDATION: the report passed the duplicate check and
        # stays in WAITING_FOR_VALIDATION until a user validates it (-> NEW).

    return report_id


def update_family_email(report_id: int, update: FamilyEmailUpdate) -> None:
    with sqlite_connection() as connection:
        connection.execute("BEGIN IMMEDIATE")
        existing_report = connection.execute(
            "SELECT 1 FROM DamageReport WHERE id = ?",
            (report_id,),
        ).fetchone()
        if existing_report is None:
            raise ReportNotFoundError

        connection.execute(
            "UPDATE DamageReport SET familyEmail = ? WHERE id = ?",
            (update.familyEmail, report_id),
        )


def update_readiness(
    report_id: int,
    update: DamageReportReadinessUpdate,
) -> None:
    with sqlite_connection() as connection:
        connection.execute("BEGIN IMMEDIATE")
        connection.row_factory = sqlite3.Row
        existing_report = connection.execute(
            """
            SELECT hasDamagePhotos, hasEngineerReport, eligibilityChecked
            FROM DamageReport
            WHERE id = ?
            """,
            (report_id,),
        ).fetchone()

        if existing_report is None:
            raise ReportNotFoundError

        connection.execute(
            """
            UPDATE DamageReport
            SET hasDamagePhotos = COALESCE(?, hasDamagePhotos),
                hasEngineerReport = COALESCE(?, hasEngineerReport),
                eligibilityChecked = COALESCE(?, eligibilityChecked),
                apartmentCount = ?,
                hasSocialApproval = COALESCE(?, hasSocialApproval)
            WHERE id = ?
            """,
            (
                update.hasDamagePhotos,
                update.hasEngineerReport,
                update.eligibilityChecked,
                update.apartmentCount,
                update.hasSocialApproval,
                report_id,
            ),
        )


# WAITING_FOR_VALIDATION: status changes are forward only (skipping a
# status is allowed, moving back is not):
# WAITING_FOR_VALIDATION -> NEW -> IN_REVIEW
# -> IN_REHABILITATION -> REHABILITATION_COMPLETED
_STATUS_ORDER = [status.value for status in ReportStatus]


def update_status(report_id: int, status: ReportStatus) -> None:
    with sqlite_connection() as connection:
        connection.execute("BEGIN IMMEDIATE")
        connection.row_factory = sqlite3.Row
        row = connection.execute(
            "SELECT status FROM DamageReport WHERE id = ?",
            (report_id,),
        ).fetchone()

        if row is None:
            raise ReportNotFoundError

        if status == ReportStatus.WAITING_FOR_VALIDATION:
            raise ReportStatusTargetError

        if _STATUS_ORDER.index(status.value) <= _STATUS_ORDER.index(
            row["status"]
        ):
            raise ReportStatusTransitionError

        connection.execute(
            "UPDATE DamageReport SET status = ? WHERE id = ?",
            (status.value, report_id),
        )


def create_budget_request(
    building_id: int,
    actor: AuthenticatedUser,
) -> dict[str, object]:
    with sqlite_connection() as connection:
        connection.execute("BEGIN IMMEDIATE")
        connection.row_factory = sqlite3.Row
        report_row = connection.execute(
            """
            SELECT hasDamagePhotos, hasEngineerReport, eligibilityChecked,
                   apartmentCount, hasSocialApproval
            FROM DamageReport
            WHERE id = ?
            """,
            (building_id,),
        ).fetchone()
        if report_row is None:
            raise BudgetRequestBuildingNotFoundError

        if not get_budget_eligibility(dict(report_row))["canOpenBudgetRequest"]:
            raise BudgetRequestNotEligibleError

        existing_request = connection.execute(
            "SELECT 1 FROM BudgetRequest WHERE buildingId = ?",
            (building_id,),
        ).fetchone()
        if existing_request is not None:
            raise BudgetRequestAlreadyExistsError

        cursor = connection.execute(
            "INSERT INTO BudgetRequest (buildingId) VALUES (?)",
            (building_id,),
        )
        request_row = connection.execute(
            """
            SELECT id, buildingId, createdAt
            FROM BudgetRequest
            WHERE id = ?
            """,
            (cursor.lastrowid,),
        ).fetchone()
        if request_row is None:
            raise RuntimeError("Created budget request could not be loaded")
        record_activity(
            connection,
            user=actor,
            action="Budget request created",
            entity_type="Building",
            entity_id=building_id,
        )

    return dict(request_row)


def get_building_activity(
    building_id: int,
) -> list[BuildingActivityResponse]:
    with sqlite_connection() as connection:
        connection.row_factory = sqlite3.Row
        building = connection.execute(
            "SELECT 1 FROM DamageReport WHERE id = ?",
            (building_id,),
        ).fetchone()
        if building is None:
            raise ActivityBuildingNotFoundError

        rows = connection.execute(
            """
            SELECT id, userId, userName, action, entityType, entityId,
                   timestamp, details
            FROM ActivityLog
            WHERE entityType = 'Building' AND entityId = ?
            ORDER BY timestamp DESC, id DESC
            """,
            (building_id,),
        ).fetchall()

    return [
        BuildingActivityResponse(
            **{
                **dict(row),
                "details": (
                    json.loads(row["details"])
                    if row["details"] is not None
                    else None
                ),
            }
        )
        for row in rows
    ]


def get_return_home_package_inputs(
    building_id: int,
) -> tuple[dict[str, object], bool] | None:
    with sqlite_connection() as connection:
        connection.row_factory = sqlite3.Row
        report_row = connection.execute(
            """
            SELECT id, address, apartmentCount, hasEngineerReport,
                   eligibilityChecked, status
            FROM DamageReport
            WHERE id = ?
            """,
            (building_id,),
        ).fetchone()
        if report_row is None:
            return None

        budget_request_exists = (
            connection.execute(
                "SELECT 1 FROM BudgetRequest WHERE buildingId = ?",
                (building_id,),
            ).fetchone()
            is not None
        )

    return dict(report_row), budget_request_exists


def create_return_home_package_job(
    job_id: str,
    building_ids: list[int],
) -> None:
    try:
        with sqlite_connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            active_job = connection.execute(
                """
                SELECT id
                FROM ReturnHomePackageJob
                WHERE status IN ('PENDING', 'IN_PROGRESS')
                LIMIT 1
                """
            ).fetchone()
            if active_job is not None:
                raise ReturnHomePackageJobAlreadyActiveError

            existing_building_ids = {
                row[0]
                for building_id in building_ids
                if (
                    row := connection.execute(
                        "SELECT id FROM DamageReport WHERE id = ?",
                        (building_id,),
                    ).fetchone()
                )
            }
            missing_building_ids = [
                building_id
                for building_id in building_ids
                if building_id not in existing_building_ids
            ]
            if missing_building_ids:
                raise ReturnHomePackageJobBuildingsNotFoundError(
                    missing_building_ids
                )

            connection.execute(
                """
                INSERT INTO ReturnHomePackageJob (
                    id, status, total, processed, succeeded, failed, skipped
                )
                VALUES (?, 'PENDING', ?, 0, 0, 0, 0)
                """,
                (job_id, len(building_ids)),
            )
            connection.executemany(
                """
                INSERT INTO ReturnHomePackageJobResult (jobId, buildingId)
                VALUES (?, ?)
                """,
                [(job_id, building_id) for building_id in building_ids],
            )
    except sqlite3.IntegrityError as exc:
        if "idx_ReturnHomePackageJob_single_active" in str(exc):
            raise ReturnHomePackageJobAlreadyActiveError from exc
        raise


def get_return_home_package_job(
    job_id: str,
) -> tuple[dict[str, object], list[dict[str, object]]] | None:
    with sqlite_connection() as connection:
        connection.row_factory = sqlite3.Row
        job = connection.execute(
            """
            SELECT id, status, total, processed, succeeded, failed, skipped
            FROM ReturnHomePackageJob
            WHERE id = ?
            """,
            (job_id,),
        ).fetchone()
        if job is None:
            return None

        results = connection.execute(
            """
            SELECT buildingId, outcome, failureReason, generatedFilename
            FROM ReturnHomePackageJobResult
            WHERE jobId = ?
            ORDER BY buildingId
            """,
            (job_id,),
        ).fetchall()

    return dict(job), [dict(result) for result in results]
