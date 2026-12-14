import logging
import sqlite3

from ..database import get_connection
from .process_log_service import (  # PROCESS LOGS - NEW
    error_message,
    log_event,
)
from .return_home_package_generation_service import (
    ReturnHomePackageNotEligibleError,
    generate_and_save_return_home_package,
)


logger = logging.getLogger(__name__)


def _start_job(job_id: str) -> list[tuple[int, str]] | None:
    connection = get_connection()
    try:
        connection.execute("BEGIN IMMEDIATE")
        connection.row_factory = sqlite3.Row
        job = connection.execute(
            """
            SELECT status, total
            FROM ReturnHomePackageJob
            WHERE id = ?
            """,
            (job_id,),
        ).fetchone()
        if job is None:
            raise RuntimeError(f"Return Home Package job {job_id} was not found")
        if job["status"] in ("COMPLETED", "FAILED"):
            connection.commit()
            return None

        results = connection.execute(
            """
            SELECT buildingId, outcome
            FROM ReturnHomePackageJobResult
            WHERE jobId = ?
            ORDER BY rowid
            """,
            (job_id,),
        ).fetchall()
        if len(results) != job["total"]:
            raise RuntimeError(
                f"Return Home Package job {job_id} has an incomplete result list"
            )

        connection.execute(
            """
            UPDATE ReturnHomePackageJob
            SET status = 'IN_PROGRESS'
            WHERE id = ?
            """,
            (job_id,),
        )
        connection.commit()
        return [
            (result["buildingId"], result["outcome"])
            for result in results
        ]
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise
    finally:
        connection.close()


def _get_building_for_generation(
    building_id: int,
) -> tuple[dict[str, object], bool]:
    connection = get_connection()
    try:
        connection.row_factory = sqlite3.Row
        row = connection.execute(
            """
            SELECT id, address, apartmentCount, hasEngineerReport,
                   eligibilityChecked, status,
                   EXISTS (
                       SELECT 1
                       FROM BudgetRequest
                       WHERE BudgetRequest.buildingId = DamageReport.id
                   ) AS budgetRequestExists
            FROM DamageReport
            WHERE id = ?
            """,
            (building_id,),
        ).fetchone()
    finally:
        connection.close()

    if row is None:
        raise RuntimeError(f"Building {building_id} was not found")

    report = dict(row)
    budget_request_exists = bool(report.pop("budgetRequestExists"))
    return report, budget_request_exists


def _update_result(
    job_id: str,
    building_id: int,
    outcome: str,
    *,
    generated_filename: str | None = None,
    failure_reason: str | None = None,
) -> None:
    connection = get_connection()
    try:
        connection.execute("BEGIN IMMEDIATE")
        connection.row_factory = sqlite3.Row
        cursor = connection.execute(
            """
            UPDATE ReturnHomePackageJobResult
            SET outcome = ?,
                failureReason = ?,
                generatedFilename = ?,
                updatedAt = CURRENT_TIMESTAMP,
                completedAt = CURRENT_TIMESTAMP
            WHERE jobId = ? AND buildingId = ? AND outcome = 'PENDING'
            """,
            (
                outcome,
                failure_reason,
                generated_filename,
                job_id,
                building_id,
            ),
        )
        if cursor.rowcount != 1:
            raise RuntimeError(
                f"Result for building {building_id} in job {job_id} "
                "was no longer pending"
            )

        counts = connection.execute(
            """
            SELECT COUNT(*) AS total,
                   SUM(CASE WHEN outcome != 'PENDING' THEN 1 ELSE 0 END)
                       AS processed,
                   SUM(CASE WHEN outcome = 'SUCCEEDED' THEN 1 ELSE 0 END)
                       AS succeeded,
                   SUM(CASE WHEN outcome = 'FAILED' THEN 1 ELSE 0 END)
                       AS failed,
                   SUM(CASE WHEN outcome = 'SKIPPED' THEN 1 ELSE 0 END)
                       AS skipped
            FROM ReturnHomePackageJobResult
            WHERE jobId = ?
            """,
            (job_id,),
        ).fetchone()
        connection.execute(
            """
            UPDATE ReturnHomePackageJob
            SET processed = ?,
                succeeded = ?,
                failed = ?,
                skipped = ?
            WHERE id = ?
            """,
            (
                counts["processed"],
                counts["succeeded"],
                counts["failed"],
                counts["skipped"],
                job_id,
            ),
        )
        connection.commit()
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise
    finally:
        connection.close()


def _complete_job(job_id: str) -> None:
    connection = get_connection()
    try:
        connection.execute("BEGIN IMMEDIATE")
        connection.row_factory = sqlite3.Row
        job = connection.execute(
            """
            SELECT total, processed, succeeded, failed, skipped
            FROM ReturnHomePackageJob
            WHERE id = ?
            """,
            (job_id,),
        ).fetchone()
        pending_count = connection.execute(
            """
            SELECT COUNT(*)
            FROM ReturnHomePackageJobResult
            WHERE jobId = ? AND outcome = 'PENDING'
            """,
            (job_id,),
        ).fetchone()[0]
        if (
            job is None
            or pending_count
            or job["processed"] != job["total"]
            or job["processed"]
            != job["succeeded"] + job["failed"] + job["skipped"]
        ):
            raise RuntimeError(
                f"Return Home Package job {job_id} has unfinished results"
            )

        connection.execute(
            """
            UPDATE ReturnHomePackageJob
            SET status = 'COMPLETED',
                completedAt = CURRENT_TIMESTAMP,
                failureReason = NULL
            WHERE id = ?
            """,
            (job_id,),
        )
        connection.commit()
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise
    finally:
        connection.close()


def _fail_job(job_id: str, error: Exception) -> None:
    failure_reason = str(error).strip() or type(error).__name__
    connection = get_connection()
    try:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            """
            UPDATE ReturnHomePackageJob
            SET status = 'FAILED',
                completedAt = CURRENT_TIMESTAMP,
                failureReason = ?
            WHERE id = ? AND status IN ('PENDING', 'IN_PROGRESS')
            """,
            (failure_reason, job_id),
        )
        connection.commit()
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise
    finally:
        connection.close()


def process_return_home_package_job(job_id: str) -> None:
    try:
        results = _start_job(job_id)
        if results is None:
            return
        # PROCESS LOGS - NEW: process level
        log_event(logging.INFO, "PROCESS_STARTED")
        log_event(
            logging.INFO,
            "ELIGIBLE_BUILDINGS_FOUND",
            eligible_buildings=sum(
                1 for _, outcome in results if outcome == "PENDING"
            ),
        )
        for building_id, outcome in results:
            if outcome != "PENDING":
                continue

            # PROCESS LOGS - NEW: building level
            log_event(logging.INFO, "BUILDING_STARTED", building_id=building_id)
            try:
                report, budget_request_exists = _get_building_for_generation(
                    building_id
                )
                pdf_path = generate_and_save_return_home_package(
                    report,
                    budget_request_exists,
                )
            except ReturnHomePackageNotEligibleError as exc:
                _update_result(
                    job_id,
                    building_id,
                    "FAILED",
                    failure_reason=str(exc).strip() or type(exc).__name__,
                )
                # PROCESS LOGS - NEW
                log_event(
                    logging.WARNING,
                    "BUILDING_FINISHED",
                    building_id=building_id,
                    error=error_message(exc),
                )
            except Exception as exc:
                logger.exception(
                    "Return Home Package generation failed for building %s",
                    building_id,
                )
                _update_result(
                    job_id,
                    building_id,
                    "FAILED",
                    failure_reason=str(exc).strip() or type(exc).__name__,
                )
                # PROCESS LOGS - NEW
                log_event(
                    logging.ERROR,
                    "BUILDING_FINISHED",
                    building_id=building_id,
                    error=error_message(exc),
                )
            else:
                _update_result(
                    job_id,
                    building_id,
                    "SUCCEEDED",
                    generated_filename=pdf_path.name,
                )
                # PROCESS LOGS - NEW
                log_event(
                    logging.INFO, "BUILDING_FINISHED", building_id=building_id
                )

        _complete_job(job_id)
        log_event(logging.INFO, "PROCESS_COMPLETED")  # PROCESS LOGS - NEW
    except Exception as exc:
        # PROCESS LOGS - NEW
        log_event(logging.ERROR, "PROCESS_FAILED", error=error_message(exc))
        logger.exception("Return Home Package job %s failed", job_id)
        try:
            _fail_job(job_id, exc)
        except sqlite3.Error:
            logger.exception(
                "Could not record failure for Return Home Package job %s",
                job_id,
            )
        raise
