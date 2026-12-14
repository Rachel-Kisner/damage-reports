from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
import sqlite3

# Assessments domain - internal logic. Only this domain reads or writes the
# AppraiserAssessment data. Other domains use api.py instead.
from ...database import get_connection
from .schemas import (
    AppraiserAssessmentCreate,
    AppraiserAssessmentResponse,
)
from ..users.service import AuthenticatedUser
from ...services.activity_log_service import record_activity


@dataclass(frozen=True)
class AppraiserAssessmentReadiness:
    exists: bool
    severity: str | None


def _assessment_from_row(
    row: sqlite3.Row,
) -> AppraiserAssessmentResponse:
    return AppraiserAssessmentResponse(
        buildingId=row["buildingId"],
        severity=row["severity"],
        comments=row["comments"],
        inspectionDate=date.fromisoformat(row["inspectionDate"]),
        followUpRequired=bool(row["followUpRequired"]),
    )


def get_assessment(
    building_id: int,
) -> AppraiserAssessmentResponse | None:
    connection = get_connection()
    try:
        connection.row_factory = sqlite3.Row
        row = connection.execute(
            """
            SELECT buildingId, severity, comments, inspectionDate,
                   followUpRequired
            FROM AppraiserAssessment
            WHERE buildingId = ?
            """,
            (building_id,),
        ).fetchone()
    finally:
        connection.close()

    return None if row is None else _assessment_from_row(row)


def save_assessment(
    building_id: int,
    assessment: AppraiserAssessmentCreate,
    actor: AuthenticatedUser,
) -> AppraiserAssessmentResponse:
    connection = get_connection()
    try:
        connection.row_factory = sqlite3.Row
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            """
            INSERT INTO AppraiserAssessment (
                buildingId, severity, comments, inspectionDate,
                followUpRequired
            )
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT (buildingId) DO UPDATE SET
                severity = excluded.severity,
                comments = excluded.comments,
                inspectionDate = excluded.inspectionDate,
                followUpRequired = excluded.followUpRequired
            """,
            (
                building_id,
                assessment.severity,
                assessment.comments,
                assessment.inspectionDate.isoformat(),
                assessment.followUpRequired,
            ),
        )
        row = connection.execute(
            """
            SELECT buildingId, severity, comments, inspectionDate,
                   followUpRequired
            FROM AppraiserAssessment
            WHERE buildingId = ?
            """,
            (building_id,),
        ).fetchone()
        if row is None:
            raise RuntimeError("Saved appraiser assessment could not be loaded")

        result = _assessment_from_row(row)
        record_activity(
            connection,
            user=actor,
            action="Appraiser assessment updated",
            entity_type="Building",
            entity_id=building_id,
        )
        connection.commit()
        return result
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise
    finally:
        connection.close()


def get_assessment_readiness(
    building_ids: Sequence[int],
) -> dict[int, AppraiserAssessmentReadiness]:
    unique_building_ids = tuple(dict.fromkeys(building_ids))
    readiness_by_building = {
        building_id: AppraiserAssessmentReadiness(exists=False, severity=None)
        for building_id in unique_building_ids
    }
    if not unique_building_ids:
        return readiness_by_building

    placeholders = ", ".join("?" for _ in unique_building_ids)
    connection = get_connection()
    try:
        connection.row_factory = sqlite3.Row
        rows = connection.execute(
            f"""
            SELECT buildingId, severity
            FROM AppraiserAssessment
            WHERE buildingId IN ({placeholders})
            """,
            unique_building_ids,
        ).fetchall()
    finally:
        connection.close()

    for row in rows:
        readiness_by_building[row["buildingId"]] = (
            AppraiserAssessmentReadiness(
                exists=True,
                severity=row["severity"],
            )
        )

    return readiness_by_building
