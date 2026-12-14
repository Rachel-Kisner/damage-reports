# SYSTEM HEALTH - NEW FILE
import csv
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

from backend.app import database
from backend.app.main import app
from backend.app.services import mock_notification_service, process_log_service
from backend.tests.auth_test_helpers import authenticate_test_client


class SystemHealthApiTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary_directory.name)
        self.previous_database_path = database.DATABASE_PATH
        database.DATABASE_PATH = self.root / "test_database.db"
        database.init_db()
        self.notifications_path = self.root / "notifications.csv"
        self.notifications_patcher = patch.object(
            mock_notification_service,
            "NOTIFICATION_LOG_PATH",
            self.notifications_path,
        )
        self.notifications_patcher.start()

    async def asyncSetUp(self) -> None:
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
        )
        self.user = await authenticate_test_client(self, self.client, database)

    async def asyncTearDown(self) -> None:
        try:
            await self.client.aclose()
        finally:
            self.notifications_patcher.stop()
            database.DATABASE_PATH = self.previous_database_path
            self.temporary_directory.cleanup()

    def add_processes(self, rows: list[tuple]) -> None:
        connection = database.get_connection()
        try:
            connection.executemany(
                "INSERT INTO SettlementProcess "
                "(settlementName, startedBy, startedAt, completedAt, status) "
                "VALUES (?, ?, ?, ?, ?)",
                [(name, self.user.id, *rest) for name, *rest in rows],
            )
            connection.commit()
        finally:
            connection.close()

    def write_notifications(self, statuses: list[str]) -> None:
        with self.notifications_path.open(
            "w", encoding="utf-8", newline=""
        ) as file:
            writer = csv.DictWriter(
                file,
                fieldnames=[
                    "date", "time", "messageId", "buildingId",
                    "email", "subject", "status",
                ],
            )
            writer.writeheader()
            for index, status in enumerate(statuses):
                writer.writerow(
                    {
                        "date": "2026-12-10",
                        "time": "10:00:00",
                        "messageId": f"message-{index}",
                        "buildingId": str(index + 1),
                        "email": "family@example.com",
                        "subject": "Approval",
                        "status": status,
                    }
                )

    def write_log(self, events: list[str]) -> None:
        path = process_log_service.log_file_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            "".join(
                f"2026-12-10T10:00:00.000+02:00 | INFO | {event} | buildingId=1\n"
                for event in events
            ),
            encoding="utf-8",
        )

    async def test_metrics_are_computed_from_existing_data(self) -> None:
        self.add_processes(
            [
                ("צפת", "2026-12-10 10:00:00", "2026-12-10 10:00:10",
                 "COMPLETED"),
                ("טבריה", "2026-12-10 11:00:00", "2026-12-10 11:00:20",
                 "COMPLETED"),
                ("ירושלים", "2026-12-10 12:00:00", None, "PROCESSING"),
            ]
        )
        self.write_notifications(["SENT", "SENT", "FAILED", "SENT", "FAILED"])
        self.write_log(
            [
                "NOTIFICATION_SENDING_STARTED",
                "NOTIFICATION_ATTEMPT_FAILED",
                "NOTIFICATION_RETRY_STARTED",
                "NOTIFICATION_RETRY_STARTED",
                "NOTIFICATION_SENT",
            ]
        )

        response = await self.client.get("/system-health")

        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(
            response.json(),
            {
                "settlementProcesses": {"completed": 2, "processing": 1},
                "notifications": {
                    "successful": 3,
                    "failed": 2,
                    "retryCount": 2,
                },
                "performance": {"averageSettlementDurationSeconds": 15.0},
            },
        )

    async def test_empty_system(self) -> None:
        response = await self.client.get("/system-health")

        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(
            response.json(),
            {
                "settlementProcesses": {"completed": 0, "processing": 0},
                "notifications": {
                    "successful": 0,
                    "failed": 0,
                    "retryCount": 0,
                },
                "performance": {"averageSettlementDurationSeconds": None},
            },
        )
        # Reading the metrics creates no files.
        self.assertFalse(self.notifications_path.exists())
        self.assertFalse(process_log_service.log_file_path().exists())

    async def test_metrics_follow_new_data(self) -> None:
        first = (await self.client.get("/system-health")).json()
        self.add_processes(
            [("צפת", "2026-12-10 10:00:00", None, "PROCESSING")]
        )
        second = (await self.client.get("/system-health")).json()

        self.assertEqual(first["settlementProcesses"]["processing"], 0)
        self.assertEqual(second["settlementProcesses"]["processing"], 1)

    async def test_requires_login(self) -> None:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
        ) as anonymous_client:
            response = await anonymous_client.get("/system-health")
        self.assertEqual(response.status_code, 401)
