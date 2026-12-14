# SYSTEM HEALTH - NEW FILE: metrics computed (read-only) from data the
# system already collects. Nothing here changes any business process.
#
#   Settlement Processes  -> SettlementProcess table
#   Notifications         -> the notification server's journal
#                            (notifications.csv, as in the Notification Center)
#   Retry Count           -> NOTIFICATION_RETRY_STARTED events in the process
#                            log (a retry is recorded only there)
#   Average duration      -> startedAt / completedAt of completed processes
from ...database import get_connection
from ...services.mock_notification_service import get_mock_notifications
from ...services.process_log_service import log_file_path

RETRY_EVENT = "NOTIFICATION_RETRY_STARTED"


def _settlement_process_metrics() -> tuple[int, int, float | None]:
    connection = get_connection()
    try:
        completed, processing = connection.execute(
            """
            SELECT
                COALESCE(SUM(status = 'COMPLETED'), 0),
                COALESCE(SUM(status = 'PROCESSING'), 0)
            FROM SettlementProcess
            """
        ).fetchone()
        (average_seconds,) = connection.execute(
            """
            SELECT AVG(
                (julianday(completedAt) - julianday(startedAt)) * 86400
            )
            FROM SettlementProcess
            WHERE status = 'COMPLETED' AND completedAt IS NOT NULL
            """
        ).fetchone()
    finally:
        connection.close()
    return (
        int(completed),
        int(processing),
        None if average_seconds is None else round(average_seconds, 1),
    )


def _retry_count() -> int:
    path = log_file_path()
    if not path.exists():
        return 0
    count = 0
    with path.open("r", encoding="utf-8") as file:
        for line in file:
            parts = line.rstrip("\n").split(" | ")
            if len(parts) > 2 and parts[2] == RETRY_EVENT:
                count += 1
    return count


def get_system_health() -> dict[str, dict[str, object]]:
    completed, processing, average_seconds = _settlement_process_metrics()
    notifications = get_mock_notifications()
    return {
        "settlementProcesses": {
            "completed": completed,
            "processing": processing,
        },
        "notifications": {
            "successful": sum(
                1 for notification in notifications
                if notification.status == "SENT"
            ),
            "failed": sum(
                1 for notification in notifications
                if notification.status == "FAILED"
            ),
            "retryCount": _retry_count(),
        },
        "performance": {
            "averageSettlementDurationSeconds": average_seconds,
        },
    }
