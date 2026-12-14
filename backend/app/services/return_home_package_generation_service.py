import json
import logging
import sqlite3
from collections.abc import Mapping
from pathlib import Path
from urllib.request import Request, urlopen

from ..database import get_connection
from .return_home_package_pdf_service import generate_return_home_package_pdf
from .return_home_package_service import check_return_home_package_eligibility
from .process_log_service import (  # PROCESS LOGS - NEW
    error_message,
    log_event,
)


NOTIFICATION_API_URL = "http://127.0.0.1:8000/notifications/send"
MAX_NOTIFICATION_ATTEMPTS = 3
logger = logging.getLogger(__name__)


class ReturnHomePackageNotEligibleError(Exception):
    def __init__(self, reasons: tuple[str, ...]) -> None:
        self.reasons = reasons
        super().__init__("; ".join(reasons))


class ReturnHomePackageBuildingNotFoundError(Exception):
    pass


class ReturnHomePackageFilenamePersistenceError(Exception):
    pass


class NotificationDeliveryError(Exception):
    pass


# PROCESS LOGS - NEW: a failed attempt is WARN when a retry follows and ERROR
# when it is the last one. Only the building ID is logged (no e-mail/content).
def _log_attempt_failed(
    building_id: object,
    attempt: int,
    error: str,
    *,
    final: bool,
) -> None:
    log_event(
        logging.ERROR if final else logging.WARNING,
        "NOTIFICATION_ATTEMPT_FAILED",
        building_id=building_id,
        attempt=attempt,
        error=error,
    )


def _send_notification(notification: Mapping[str, object]) -> None:
    notification_data = json.dumps(notification).encode("utf-8")
    building_id = notification.get("buildingId")  # PROCESS LOGS - NEW
    log_event(  # PROCESS LOGS - NEW
        logging.INFO,
        "NOTIFICATION_SENDING_STARTED",
        building_id=building_id,
        attempt=1,
    )

    for attempt in range(1, MAX_NOTIFICATION_ATTEMPTS + 1):
        if attempt > 1:  # PROCESS LOGS - NEW
            log_event(
                logging.INFO,
                "NOTIFICATION_RETRY_STARTED",
                building_id=building_id,
                attempt=attempt,
            )
        request = Request(
            NOTIFICATION_API_URL,
            data=notification_data,
            headers={
                "Accept": "application/json",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urlopen(request, timeout=30) as response:
                response_data = response.read()
            result = json.loads(response_data)
        except (OSError, json.JSONDecodeError) as exc:
            _log_attempt_failed(  # PROCESS LOGS - NEW
                building_id,
                attempt,
                error_message(exc),
                final=attempt == MAX_NOTIFICATION_ATTEMPTS,
            )
            if attempt == MAX_NOTIFICATION_ATTEMPTS:
                raise NotificationDeliveryError(
                    "Notification delivery failed after "
                    f"{MAX_NOTIFICATION_ATTEMPTS} attempts"
                ) from exc
            continue

        if not isinstance(result, dict):
            _log_attempt_failed(  # PROCESS LOGS - NEW
                building_id,
                attempt,
                "Notification API returned an invalid response",
                final=True,
            )
            raise NotificationDeliveryError(
                "Notification API returned an invalid response"
            )

        status = result.get("status")
        if status in {"SENT", "ALREADY_SENT"}:
            log_event(  # PROCESS LOGS - NEW
                logging.INFO,
                "NOTIFICATION_SENT",
                building_id=building_id,
                attempt=attempt,
            )
            return
        if status == "FAILED":  # PROCESS LOGS - NEW
            _log_attempt_failed(
                building_id,
                attempt,
                "Notification server returned FAILED",
                final=attempt == MAX_NOTIFICATION_ATTEMPTS,
            )
        if status == "FAILED" and attempt < MAX_NOTIFICATION_ATTEMPTS:
            continue
        if status == "FAILED":
            raise NotificationDeliveryError(
                "Notification delivery failed after "
                f"{MAX_NOTIFICATION_ATTEMPTS} attempts"
            )
        _log_attempt_failed(  # PROCESS LOGS - NEW
            building_id,
            attempt,
            "Notification API returned an unexpected status",
            final=True,
        )
        raise NotificationDeliveryError(
            "Notification API returned an unexpected status"
        )


def generate_and_save_return_home_package(
    report: Mapping[str, object],
    budget_request_exists: bool,
) -> Path:
    eligibility = check_return_home_package_eligibility(
        report,
        budget_request_exists,
    )
    if not eligibility.eligible:
        raise ReturnHomePackageNotEligibleError(eligibility.reasons)

    # PROCESS LOGS - NEW
    log_event(logging.INFO, "PDF_GENERATION_STARTED", building_id=report["id"])
    pdf_path = generate_return_home_package_pdf(report)
    log_event(logging.INFO, "PDF_GENERATION_FINISHED", building_id=report["id"])
    connection: sqlite3.Connection | None = None
    family_email: str | None = None
    try:
        connection = get_connection()
        connection.execute("BEGIN IMMEDIATE")
        cursor = connection.execute(
            """
            UPDATE DamageReport
            SET returnHomePackageFilename = ?
            WHERE id = ?
            """,
            (pdf_path.name, report["id"]),
        )
        if cursor.rowcount != 1:
            connection.rollback()
            raise ReturnHomePackageBuildingNotFoundError
        email_row = connection.execute(
            "SELECT familyEmail FROM DamageReport WHERE id = ?",
            (report["id"],),
        ).fetchone()
        family_email = email_row[0] if email_row is not None else None
        connection.commit()
    except sqlite3.Error as exc:
        if connection is not None and connection.in_transaction:
            connection.rollback()
        raise ReturnHomePackageFilenamePersistenceError from exc
    finally:
        if connection is not None:
            connection.close()

    if isinstance(family_email, str) and family_email:
        notification = {
            "buildingId": report["id"],
            "idempotencyKey": str(report["id"]),
            "email": family_email,
            "subject": f"אישור חזרה לבית {report['address']}",
            "body": (
                "שלום,\n\n"
                "אנו שמחים לעדכן כי המבנה שלכם אושר לחזרה לבית.\n"
                "תיק האכלוס הוכן בהצלחה.\n\n"
                "בברכה,\n"
                "משרד הבינוי והשיכון"
            ),
        }
        try:
            _send_notification(notification)
        except NotificationDeliveryError as exc:
            logger.warning(
                "Notification delivery failed after the package was saved "
                "for building %s: %s",
                report["id"],
                exc,
            )

    return pdf_path
