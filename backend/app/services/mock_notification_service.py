import csv
import random
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path

from ..database import get_connection
from ..schemas import (
    NotificationRecordResponse,
    NotificationSendRequest,
    NotificationSendResponse,
)


NOTIFICATION_LOG_PATH = (
    Path(__file__).resolve().parents[2]
    / "notification_logs"
    / "notifications.csv"
)
_CSV_FIELDNAMES = (
    "date",
    "time",
    "messageId",
    "buildingId",
    "email",
    "subject",
    "status",
)
_CSV_WRITE_LOCK = threading.Lock()
_MODE_LOCK = threading.Lock()

NOTIFICATION_MODE_SUCCESS = "SUCCESS"
NOTIFICATION_MODE_ALWAYS_FAIL = "ALWAYS_FAIL"
NOTIFICATION_MODE_FAIL_FIRST_ATTEMPT = "FAIL_FIRST_ATTEMPT"
NOTIFICATION_MODE_RANDOM_FAILURE = "RANDOM_FAILURE"
NOTIFICATION_MODE_RESPONSE_LOST_TIMEOUT = "RESPONSE_LOST_TIMEOUT"
RESPONSE_LOST_TIMEOUT_SECONDS = 31

_NOTIFICATION_MODES = {
    NOTIFICATION_MODE_SUCCESS,
    NOTIFICATION_MODE_ALWAYS_FAIL,
    NOTIFICATION_MODE_FAIL_FIRST_ATTEMPT,
    NOTIFICATION_MODE_RANDOM_FAILURE,
    NOTIFICATION_MODE_RESPONSE_LOST_TIMEOUT,
}
_notification_mode = NOTIFICATION_MODE_SUCCESS
_fail_first_attempt_pending: set[int] = set()


def normalize_notification_mode(mode: str) -> str:
    normalized = mode.strip().upper().replace(" ", "_").replace("-", "_")
    aliases = {
        "SUCCESS": NOTIFICATION_MODE_SUCCESS,
        "ALWAYS_FAIL": NOTIFICATION_MODE_ALWAYS_FAIL,
        "FAIL_FIRST_ATTEMPT": NOTIFICATION_MODE_FAIL_FIRST_ATTEMPT,
        "FAIL_FIRST": NOTIFICATION_MODE_FAIL_FIRST_ATTEMPT,
        "RANDOM_FAILURE": NOTIFICATION_MODE_RANDOM_FAILURE,
        "RANDOM_FAIL": NOTIFICATION_MODE_RANDOM_FAILURE,
        "RESPONSE_LOST_TIMEOUT": NOTIFICATION_MODE_RESPONSE_LOST_TIMEOUT,
    }
    return aliases.get(normalized, "")


def get_notification_mode() -> str:
    with _MODE_LOCK:
        return _notification_mode


def set_notification_mode(mode: str) -> str:
    global _notification_mode

    normalized_mode = normalize_notification_mode(mode)
    if normalized_mode not in _NOTIFICATION_MODES:
        raise ValueError("invalid notification server mode")

    with _MODE_LOCK:
        _notification_mode = normalized_mode
        _fail_first_attempt_pending.clear()
    return normalized_mode


def _notification_behavior(building_id: int) -> tuple[bool, bool]:
    with _MODE_LOCK:
        if _notification_mode == NOTIFICATION_MODE_ALWAYS_FAIL:
            return True, False
        if _notification_mode == NOTIFICATION_MODE_FAIL_FIRST_ATTEMPT:
            if building_id not in _fail_first_attempt_pending:
                _fail_first_attempt_pending.add(building_id)
                return True, False
            _fail_first_attempt_pending.remove(building_id)
            return False, False
        if _notification_mode == NOTIFICATION_MODE_RANDOM_FAILURE:
            return random.random() < 0.30, False
        if _notification_mode == NOTIFICATION_MODE_RESPONSE_LOST_TIMEOUT:
            return False, True
        return False, False


def send_mock_notification(
    notification: NotificationSendRequest,
) -> NotificationSendResponse:
    with _CSV_WRITE_LOCK:
        if NOTIFICATION_LOG_PATH.exists():
            with NOTIFICATION_LOG_PATH.open(
                "r",
                encoding="utf-8",
                newline="",
            ) as log_file:
                for logged_notification in csv.DictReader(log_file):
                    if (
                        logged_notification["buildingId"]
                        == notification.idempotencyKey
                        and logged_notification["status"] == "SENT"
                    ):
                        return NotificationSendResponse(
                            status="ALREADY_SENT",
                            messageId=logged_notification["messageId"],
                        )

        should_fail, lose_response = _notification_behavior(
            notification.buildingId
        )
        status = "FAILED" if should_fail else "SENT"
        message_id = uuid.uuid4().hex
        sent_at = datetime.now()
        NOTIFICATION_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        needs_header = (
            not NOTIFICATION_LOG_PATH.exists()
            or NOTIFICATION_LOG_PATH.stat().st_size == 0
        )

        with NOTIFICATION_LOG_PATH.open(
            "a",
            encoding="utf-8",
            newline="",
        ) as log_file:
            writer = csv.DictWriter(
                log_file,
                fieldnames=_CSV_FIELDNAMES,
            )
            if needs_header:
                writer.writeheader()
            writer.writerow(
                {
                    "date": sent_at.strftime("%Y-%m-%d"),
                    "time": sent_at.strftime("%H:%M:%S"),
                    "messageId": message_id,
                    "buildingId": notification.buildingId,
                    "email": notification.email,
                    "subject": notification.subject,
                    "status": status,
                }
            )
            log_file.flush()

    if lose_response:
        time.sleep(RESPONSE_LOST_TIMEOUT_SECONDS)

    return NotificationSendResponse(
        status=status,
        messageId=message_id,
    )


def get_mock_notifications() -> list[NotificationRecordResponse]:
    with _CSV_WRITE_LOCK:
        if not NOTIFICATION_LOG_PATH.exists():
            return []
        with NOTIFICATION_LOG_PATH.open(
            "r",
            encoding="utf-8",
            newline="",
        ) as log_file:
            notifications = list(csv.DictReader(log_file))

    if not notifications:
        return []

    building_ids = {int(notification["buildingId"]) for notification in notifications}
    placeholders = ", ".join("?" for _ in building_ids)
    connection = get_connection()
    try:
        building_rows = connection.execute(
            "SELECT id, address FROM DamageReport "
            f"WHERE id IN ({placeholders})",
            tuple(sorted(building_ids)),
        ).fetchall()
    finally:
        connection.close()

    building_addresses = {
        building_id: address for building_id, address in building_rows
    }
    return [
        NotificationRecordResponse(
            messageId=notification["messageId"],
            buildingId=int(notification["buildingId"]),
            idempotencyKey=str(int(notification["buildingId"])),
            buildingAddress=building_addresses.get(
                int(notification["buildingId"])
            ),
            email=notification["email"],
            subject=notification["subject"],
            date=notification["date"],
            time=notification["time"],
            status=notification["status"],
        )
        for notification in notifications
    ]
