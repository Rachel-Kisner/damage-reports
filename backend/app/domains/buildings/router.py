import logging  # SETTLEMENT PROCESSES - NEW
import sqlite3  # SETTLEMENT PROCESSES - NEW
import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from pydantic import BaseModel

from ...database import sqlite_connection
from ..users.dependencies import (  # SPRINT 3 - CHANGE: added the 2 helpers
    NO_SETTLEMENT_DETAIL,
    OUTSIDE_AREA_DETAIL,
    ensure_building_access,
    ensure_buildings_access,
    get_current_user,
    require_roles,
)
from ..users.schemas import UserRole
from ..users.service import AuthenticatedUser
from .schemas import (
    BuildingActivityResponse,
    BudgetRequestResponse,
    DamageReportCreate,
    DamageReportReadinessUpdate,
    DamageReportResponse,
    FamilyEmailUpdate,
    ReportStatus,
    ReturnHomePackageJobCreate,
    ReturnHomePackageJobCreatedResponse,
    ReturnHomePackageJobStatusResponse,
)
from . import service as buildings_service
from ...services import building_access_service  # SPRINT 3 - NEW
from ...services.return_home_package_service import (
    check_return_home_package_eligibility,
)
from ...services.return_home_package_generation_service import (
    ReturnHomePackageBuildingNotFoundError,
    ReturnHomePackageFilenamePersistenceError,
    ReturnHomePackageNotEligibleError,
    generate_and_save_return_home_package,
)
from ...services.return_home_package_job_service import (
    process_return_home_package_job,
)

# SETTLEMENT PROCESSES - NEW
from ..settlement_processes import service as settlement_processes_service

router = APIRouter()
logger = logging.getLogger(__name__)  # SETTLEMENT PROCESSES - NEW


class StatusUpdate(BaseModel):
    status: ReportStatus


def report_to_dict(
    report_view: buildings_service.ReportView,
    request: Request,
    *,
    absolute_package_url: bool = False,
) -> dict:
    report = dict(report_view.fields)
    report["returnHomePackageUrl"] = (
        str(
            request.url_for(
                "return_home_packages",
                path=report_view.package_filename,
            )
            if absolute_package_url
            else request.app.url_path_for(
                "return_home_packages",
                path=report_view.package_filename,
            )
        )
        if report_view.package_filename
        else None
    )
    return report


def get_report(report_id: int, request: Request) -> dict:
    report_view = buildings_service.get_report_view(report_id)
    if report_view is None:
        raise HTTPException(status_code=404, detail="Damage report not found")

    return report_to_dict(report_view, request)


@router.get("/reports", response_model=list[DamageReportResponse])
def get_reports(
    request: Request,
    current_user: AuthenticatedUser = Depends(get_current_user),  # SPRINT 3 - NEW
) -> list[dict]:
    # SPRINT 3 - CHANGE: a MUNICIPALITY user only receives the buildings of
    # their own settlement.
    return [
        report_to_dict(
            report_view,
            request,
            absolute_package_url=True,
        )
        for report_view in buildings_service.list_report_views(
            restrict_to_settlement=(
                building_access_service.is_settlement_restricted(current_user)
            ),
            settlement_id=current_user.settlement_id,
        )
    ]


@router.post("/reports", response_model=DamageReportResponse)
def create_report(
    report: DamageReportCreate,
    request: Request,
    current_user: AuthenticatedUser = Depends(get_current_user),  # SPRINT 3 - NEW
) -> dict:
    try:
        report_id = buildings_service.create_report(report, current_user)
    except buildings_service.DuplicateReportError:
        raise HTTPException(
            status_code=409,
            detail="A damage report with these details already exists",
        )
    # SPRINT 3 - NEW: settlement errors (nothing was saved)
    except building_access_service.SettlementNotAssignedError:
        raise HTTPException(status_code=403, detail=NO_SETTLEMENT_DETAIL)
    except buildings_service.ReportSettlementOutsideAreaError:
        raise HTTPException(status_code=403, detail=OUTSIDE_AREA_DETAIL)
    except buildings_service.ReportSettlementUnknownError:
        raise HTTPException(status_code=422, detail="Unknown settlementId")

    return get_report(report_id, request)


@router.get("/reports/{report_id}", response_model=DamageReportResponse)
def get_report_by_id(
    report_id: int,
    request: Request,
    current_user: AuthenticatedUser = Depends(get_current_user),  # SPRINT 3 - NEW
) -> dict:
    # SPRINT 3 - NEW: 404 if missing, 403 if outside the user's settlement
    ensure_building_access(
        current_user, report_id, not_found_detail="Damage report not found"
    )
    return get_report(report_id, request)


@router.patch(
    "/reports/{report_id}/family-email",
    response_model=DamageReportResponse,
)
def update_report_family_email(
    report_id: int,
    update: FamilyEmailUpdate,
    request: Request,
    current_user: AuthenticatedUser = Depends(get_current_user),  # SPRINT 3 - NEW
) -> dict:
    ensure_building_access(  # SPRINT 3 - NEW
        current_user, report_id, not_found_detail="Damage report not found"
    )
    try:
        buildings_service.update_family_email(report_id, update)
    except buildings_service.ReportNotFoundError:
        raise HTTPException(status_code=404, detail="Damage report not found")

    return get_report(report_id, request)


@router.patch(
    "/reports/{report_id}/readiness",
    response_model=DamageReportResponse,
)
def update_report_readiness(
    report_id: int,
    update: DamageReportReadinessUpdate,
    request: Request,
    current_user: AuthenticatedUser = Depends(get_current_user),  # SPRINT 3 - NEW
) -> dict:
    ensure_building_access(  # SPRINT 3 - NEW
        current_user, report_id, not_found_detail="Damage report not found"
    )
    try:
        buildings_service.update_readiness(report_id, update)
    except buildings_service.ReportNotFoundError:
        raise HTTPException(status_code=404, detail="Damage report not found")

    return get_report(report_id, request)


@router.patch("/reports/{report_id}/status", response_model=DamageReportResponse)
def update_report_status(
    report_id: int,
    update: StatusUpdate,
    request: Request,
    current_user: AuthenticatedUser = Depends(get_current_user),  # SPRINT 3 - NEW
) -> dict:
    ensure_building_access(  # SPRINT 3 - NEW
        current_user, report_id, not_found_detail="Damage report not found"
    )
    try:
        buildings_service.update_status(report_id, update.status)
    except buildings_service.ReportNotFoundError:
        raise HTTPException(status_code=404, detail="Damage report not found")
    # WAITING_FOR_VALIDATION: flow WAITING_FOR_VALIDATION -> NEW -> IN_REVIEW
    # -> IN_REHABILITATION -> REHABILITATION_COMPLETED
    except buildings_service.ReportStatusTargetError:
        raise HTTPException(
            status_code=409,
            detail="Reports cannot be moved back to WAITING_FOR_VALIDATION",
        )
    except buildings_service.ReportStatusTransitionError:
        raise HTTPException(
            status_code=409,
            detail=(
                "Status changes are forward only: "
                "WAITING_FOR_VALIDATION -> NEW -> IN_REVIEW -> "
                "IN_REHABILITATION -> REHABILITATION_COMPLETED"
            ),
        )

    return get_report(report_id, request)


@router.post(
    "/buildings/{building_id}/budget-request",
    response_model=BudgetRequestResponse,
    status_code=201,
)
def create_budget_request(
    building_id: int,
    current_user: AuthenticatedUser = Depends(require_roles(UserRole.MINISTRY)),
) -> dict:
    try:
        return buildings_service.create_budget_request(
            building_id,
            current_user,
        )
    except buildings_service.BudgetRequestBuildingNotFoundError:
        raise HTTPException(status_code=404, detail="Building not found")
    except buildings_service.BudgetRequestNotEligibleError:
        raise HTTPException(
            status_code=409,
            detail="The building is not ready to open a budget request",
        )
    except buildings_service.BudgetRequestAlreadyExistsError:
        raise HTTPException(
            status_code=409,
            detail="A budget request already exists for this building",
        )


@router.get(
    "/buildings/{building_id}/activity",
    response_model=list[BuildingActivityResponse],
)
def get_building_activity(
    building_id: int,
    current_user: AuthenticatedUser = Depends(get_current_user),  # SPRINT 3 - CHANGE
) -> list[BuildingActivityResponse]:
    ensure_building_access(current_user, building_id)  # SPRINT 3 - NEW
    try:
        return buildings_service.get_building_activity(building_id)
    except buildings_service.ActivityBuildingNotFoundError:
        raise HTTPException(status_code=404, detail="Building not found")


@router.post("/buildings/{building_id}/return-home-package")
def create_return_home_package(
    building_id: int,
    request: Request,
    current_user: AuthenticatedUser = Depends(get_current_user),  # SPRINT 3 - NEW
) -> dict[str, str]:
    ensure_building_access(current_user, building_id)  # SPRINT 3 - NEW
    package_inputs = buildings_service.get_return_home_package_inputs(
        building_id
    )
    if package_inputs is None:
        raise HTTPException(status_code=404, detail="Building not found")

    report, budget_request_exists = package_inputs
    try:
        pdf_path = generate_and_save_return_home_package(
            report,
            budget_request_exists,
        )
    except ReturnHomePackageNotEligibleError as exc:
        raise HTTPException(
            status_code=409,
            detail=(
                "Return Home Package cannot be generated: "
                f"{'; '.join(exc.reasons)}"
            ),
        ) from exc
    except ReturnHomePackageBuildingNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail="Building not found while saving the generated document",
        ) from exc
    except ReturnHomePackageFilenamePersistenceError as exc:
        raise HTTPException(
            status_code=500,
            detail=(
                "Return Home Package was generated, but its filename "
                "could not be saved"
            ),
        ) from exc

    return {
        "fileUrl": str(
            request.url_for(
                "return_home_packages",
                path=pdf_path.name,
            )
        )
    }


@router.post(
    "/return-home-package-jobs",
    response_model=ReturnHomePackageJobCreatedResponse,
    status_code=202,
)
def create_return_home_package_job(
    job_request: ReturnHomePackageJobCreate,
    background_tasks: BackgroundTasks,
    current_user: AuthenticatedUser = Depends(get_current_user),  # SPRINT 3 - NEW
) -> dict[str, str]:
    # SPRINT 3 - NEW: every requested building must be inside the user's area
    ensure_buildings_access(current_user, job_request.buildingIds)
    job_id = uuid.uuid4().hex
    try:
        buildings_service.create_return_home_package_job(
            job_id,
            job_request.buildingIds,
        )
    except buildings_service.ReturnHomePackageJobAlreadyActiveError as exc:
        raise HTTPException(
            status_code=409,
            detail="A Return Home Package job is already active",
        ) from exc
    except buildings_service.ReturnHomePackageJobBuildingsNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail=(
                "Building(s) not found: "
                + ", ".join(map(str, exc.building_ids))
            ),
        ) from exc

    # SETTLEMENT PROCESSES - NEW: a run for a whole settlement is also
    # recorded as a SettlementProcess. If recording fails, the job still runs
    # exactly as before.
    process_id = None
    if job_request.settlementName is not None:
        try:
            process_id = settlement_processes_service.start_process(
                job_request.settlementName,
                current_user,
            )
        except sqlite3.Error:
            logger.exception(
                "Could not record settlement process for job %s", job_id
            )

    if process_id is None:
        background_tasks.add_task(process_return_home_package_job, job_id)
    else:
        background_tasks.add_task(
            settlement_processes_service.run_job_for_settlement_process,
            job_id,
            process_id,
        )
    return {"jobId": job_id, "status": "PENDING"}


@router.get(
    "/return-home-package-jobs/{job_id}",
    response_model=ReturnHomePackageJobStatusResponse,
)
def get_return_home_package_job(
    job_id: str,
    request: Request,
    current_user: AuthenticatedUser = Depends(get_current_user),  # SPRINT 3 - NEW
) -> dict:
    job_data = buildings_service.get_return_home_package_job(job_id)
    if job_data is None:
        raise HTTPException(
            status_code=404,
            detail="Return Home Package job not found",
        )
    job, results = job_data
    # SPRINT 3 - NEW: do not reveal a job that includes foreign buildings
    ensure_buildings_access(
        current_user, [result["buildingId"] for result in results]
    )

    return {
        "jobId": job["id"],
        "status": job["status"],
        "total": job["total"],
        "processed": job["processed"],
        "succeeded": job["succeeded"],
        "failed": job["failed"],
        "skipped": job["skipped"],
        "results": [
            {
                "buildingId": result["buildingId"],
                "outcome": result["outcome"],
                "failureReason": result["failureReason"],
                "documentUrl": (
                    str(
                        request.url_for(
                            "return_home_packages",
                            path=result["generatedFilename"],
                        )
                    )
                    if result["outcome"] == "SUCCEEDED"
                    else None
                ),
            }
            for result in results
        ],
    }
