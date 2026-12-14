from collections.abc import Sequence
from dataclasses import dataclass
import sqlite3

# Municipal Approvals domain - internal logic. Only this domain reads or
# writes the LocalAuthorityApproval data. Other domains use api.py instead.
from ...database import get_connection
from .schemas import (
    LocalAuthorityApprovalCreate,
    LocalAuthorityApprovalResponse,
)
from ..users.service import AuthenticatedUser
from ...services.activity_log_service import record_activity


@dataclass(frozen=True)
class LocalAuthorityApprovalReadiness:
    exists: bool
    authority_approved: bool


def _approval_from_row(
    row: sqlite3.Row,
) -> LocalAuthorityApprovalResponse:
    return LocalAuthorityApprovalResponse(
        buildingId=row["buildingId"],
        waterSupplyOperational=bool(row["waterSupplyOperational"]),
        electricitySupplyOperational=bool(row["electricitySupplyOperational"]),
        accessRoadsOpen=bool(row["accessRoadsOpen"]),
        environmentalHazardsCleared=bool(row["environmentalHazardsCleared"]),
        comments=row["comments"],
        authorityApproved=bool(row["authorityApproved"]),
    )


def get_approval(
    building_id: int,
) -> LocalAuthorityApprovalResponse | None:
    connection = get_connection()
    try:
        connection.row_factory = sqlite3.Row
        row = connection.execute(
            """
            SELECT buildingId, waterSupplyOperational,
                   electricitySupplyOperational, accessRoadsOpen,
                   environmentalHazardsCleared, comments, authorityApproved
            FROM LocalAuthorityApproval
            WHERE buildingId = ?
            """,
            (building_id,),
        ).fetchone()
    finally:
        connection.close()

    return None if row is None else _approval_from_row(row)


def save_approval(
    building_id: int,
    approval: LocalAuthorityApprovalCreate,
    actor: AuthenticatedUser,
) -> LocalAuthorityApprovalResponse:
    connection = get_connection()
    try:
        connection.row_factory = sqlite3.Row
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            """
            INSERT INTO LocalAuthorityApproval (
                buildingId, waterSupplyOperational,
                electricitySupplyOperational, accessRoadsOpen,
                environmentalHazardsCleared, comments, authorityApproved
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (buildingId) DO UPDATE SET
                waterSupplyOperational = excluded.waterSupplyOperational,
                electricitySupplyOperational =
                    excluded.electricitySupplyOperational,
                accessRoadsOpen = excluded.accessRoadsOpen,
                environmentalHazardsCleared =
                    excluded.environmentalHazardsCleared,
                comments = excluded.comments,
                authorityApproved = excluded.authorityApproved
            """,
            (
                building_id,
                approval.waterSupplyOperational,
                approval.electricitySupplyOperational,
                approval.accessRoadsOpen,
                approval.environmentalHazardsCleared,
                approval.comments,
                approval.authorityApproved,
            ),
        )
        row = connection.execute(
            """
            SELECT buildingId, waterSupplyOperational,
                   electricitySupplyOperational, accessRoadsOpen,
                   environmentalHazardsCleared, comments, authorityApproved
            FROM LocalAuthorityApproval
            WHERE buildingId = ?
            """,
            (building_id,),
        ).fetchone()
        if row is None:
            raise RuntimeError("Saved local authority approval could not be loaded")

        result = _approval_from_row(row)
        record_activity(
            connection,
            user=actor,
            action="Municipal approval updated",
            entity_type="Building",
            entity_id=building_id,
            details={"authorityApproved": approval.authorityApproved},
        )
        connection.commit()
        return result
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise
    finally:
        connection.close()


def get_approval_readiness(
    building_ids: Sequence[int],
) -> dict[int, LocalAuthorityApprovalReadiness]:
    unique_building_ids = tuple(dict.fromkeys(building_ids))
    readiness_by_building = {
        building_id: LocalAuthorityApprovalReadiness(
            exists=False,
            authority_approved=False,
        )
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
            SELECT buildingId, authorityApproved
            FROM LocalAuthorityApproval
            WHERE buildingId IN ({placeholders})
            """,
            unique_building_ids,
        ).fetchall()
    finally:
        connection.close()

    for row in rows:
        readiness_by_building[row["buildingId"]] = (
            LocalAuthorityApprovalReadiness(
                exists=True,
                authority_approved=bool(row["authorityApproved"]),
            )
        )

    return readiness_by_building
