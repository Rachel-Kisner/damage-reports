# SETTLEMENT PROCESSES - NEW FILE: one row for every run of
# "generate occupancy packages for a settlement".
#
# The existing generation flow (background job, retry, idempotency,
# notifications, PDF) is NOT changed: this module only records when a run
# starts and when it ends.
import logging
import sqlite3
import uuid  # CORRELATION ID - NEW

from ...database import get_connection
from ...services.process_log_service import (  # PROCESS LOGS - NEW
    settlement_context,
)
from ...services.return_home_package_job_service import (
    process_return_home_package_job,
)
from ..users.service import AuthenticatedUser


logger = logging.getLogger(__name__)


def start_process(settlement_name: str, user: AuthenticatedUser) -> int:
    connection = get_connection()
    try:
        cursor = connection.execute(
            """
            INSERT INTO SettlementProcess (
                settlementName, startedBy, status, correlationId
            )
            VALUES (?, ?, 'PROCESSING', ?)
            """,
            # CORRELATION ID - NEW: fixed for the whole life of the process
            (settlement_name, user.id, uuid.uuid4().hex),
        )
        connection.commit()
        return int(cursor.lastrowid)
    finally:
        connection.close()


def complete_process(process_id: int) -> None:
    connection = get_connection()
    try:
        connection.execute(
            """
            UPDATE SettlementProcess
            SET status = 'COMPLETED',
                completedAt = CURRENT_TIMESTAMP
            WHERE id = ? AND status = 'PROCESSING'
            """,
            (process_id,),
        )
        connection.commit()
    finally:
        connection.close()


# CORRELATION ID - CHANGE: also returns the process's correlation ID
def _log_context(process_id: int) -> tuple[str | None, str | None]:
    connection = get_connection()
    try:
        row = connection.execute(
            "SELECT settlementName, correlationId FROM SettlementProcess "
            "WHERE id = ?",
            (process_id,),
        ).fetchone()
    finally:
        connection.close()
    return (None, None) if row is None else (row[0], row[1])


def run_job_for_settlement_process(job_id: str, process_id: int) -> None:
    """Runs the existing job exactly as before, then marks the process as
    completed. Errors of the job are re-raised unchanged."""
    try:
        # PROCESS LOGS - NEW: the job's log records carry the settlement name
        # CORRELATION ID - CHANGE: ... and the process's correlation ID
        try:
            settlement_name, correlation_id = _log_context(process_id)
        except sqlite3.Error:
            settlement_name, correlation_id = None, None
        with settlement_context(settlement_name, correlation_id):
            process_return_home_package_job(job_id)
    finally:
        try:
            complete_process(process_id)
        except sqlite3.Error:
            logger.exception(
                "Could not complete settlement process %s", process_id
            )


def list_processes() -> list[dict[str, object]]:
    connection = get_connection()
    try:
        connection.row_factory = sqlite3.Row
        rows = connection.execute(
            """
            SELECT SettlementProcess.id,
                   SettlementProcess.settlementName,
                   User.fullName AS startedBy,
                   SettlementProcess.startedAt,
                   SettlementProcess.completedAt,
                   SettlementProcess.status
            FROM SettlementProcess
            JOIN User ON User.id = SettlementProcess.startedBy
            ORDER BY SettlementProcess.startedAt DESC,
                     SettlementProcess.id DESC
            """
        ).fetchall()
    finally:
        connection.close()
    return [dict(row) for row in rows]
