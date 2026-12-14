# SETTLEMENT PROCESSES - NEW FILE
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

from backend.app import database
from backend.app.domains.buildings import router as buildings_router
from backend.app.domains.settlement_processes import (
    service as settlement_processes_service,
)
from backend.app.main import app
from backend.tests.auth_test_helpers import authenticate_test_client


class RecordingBackgroundTasks:
    def __init__(self) -> None:
        self.tasks: list[tuple[object, tuple[object, ...]]] = []

    def add_task(self, function: object, *args: object) -> None:
        self.tasks.append((function, args))


class SettlementProcessesApiTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.previous_database_path = database.DATABASE_PATH
        database.DATABASE_PATH = (
            Path(self.temporary_directory.name) / "test_database.db"
        )
        database.init_db()
        self.background_tasks = RecordingBackgroundTasks()
        self.background_patcher = patch(
            "fastapi.BackgroundTasks.add_task",
            new=lambda _self, function, *args: (
                self.background_tasks.add_task(function, *args)
            ),
        )
        self.background_patcher.start()

    async def asyncSetUp(self) -> None:
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
        )
        self.user = await authenticate_test_client(
            self, self.client, database
        )

    async def asyncTearDown(self) -> None:
        try:
            await self.client.aclose()
        finally:
            self.background_patcher.stop()
            database.DATABASE_PATH = self.previous_database_path
            self.temporary_directory.cleanup()

    def create_building(self) -> int:
        connection = database.get_connection()
        try:
            cursor = connection.execute(
                """
                INSERT INTO DamageReport (
                    reporterName, address, damageType, description, status
                )
                VALUES ('Reporter', 'Street 1, צפת', 'Structural', 'Test', 'NEW')
                """
            )
            connection.commit()
            return int(cursor.lastrowid)
        finally:
            connection.close()

    def process_rows(self) -> list[tuple]:
        connection = database.get_connection()
        try:
            return connection.execute(
                "SELECT settlementName, startedBy, startedAt, completedAt, "
                "status FROM SettlementProcess ORDER BY id"
            ).fetchall()
        finally:
            connection.close()

    def finish_job(self, job_id: str) -> None:
        connection = database.get_connection()
        try:
            connection.execute(
                "UPDATE ReturnHomePackageJob SET status = 'FAILED', "
                "completedAt = CURRENT_TIMESTAMP, failureReason = 'x' "
                "WHERE id = ?",
                (job_id,),
            )
            connection.commit()
        finally:
            connection.close()

    async def test_settlement_run_creates_processing_process(self) -> None:
        response = await self.client.post(
            "/return-home-package-jobs",
            json={
                "buildingIds": [self.create_building()],
                "settlementName": " צפת ",
            },
        )

        self.assertEqual(response.status_code, 202, response.text)
        self.assertEqual(set(response.json()), {"jobId", "status"})
        rows = self.process_rows()
        self.assertEqual(len(rows), 1)
        name, started_by, started_at, completed_at, status = rows[0]
        self.assertEqual(name, "צפת")
        self.assertEqual(started_by, self.user.id)
        self.assertIsNotNone(started_at)
        self.assertIsNone(completed_at)
        self.assertEqual(status, "PROCESSING")
        function, args = self.background_tasks.tasks[0]
        self.assertIs(
            function,
            settlement_processes_service.run_job_for_settlement_process,
        )
        self.assertEqual(args[0], response.json()["jobId"])

    async def test_run_without_settlement_is_unchanged(self) -> None:
        response = await self.client.post(
            "/return-home-package-jobs",
            json={"buildingIds": [self.create_building()]},
        )

        self.assertEqual(response.status_code, 202, response.text)
        self.assertEqual(self.process_rows(), [])
        function, args = self.background_tasks.tasks[0]
        self.assertIs(function, buildings_router.process_return_home_package_job)
        self.assertEqual(args, (response.json()["jobId"],))

    async def test_rejected_run_creates_no_process(self) -> None:
        building_id = self.create_building()
        missing = await self.client.post(
            "/return-home-package-jobs",
            json={"buildingIds": [999999], "settlementName": "צפת"},
        )
        empty_name = await self.client.post(
            "/return-home-package-jobs",
            json={"buildingIds": [building_id], "settlementName": "  "},
        )
        first = await self.client.post(
            "/return-home-package-jobs",
            json={"buildingIds": [building_id], "settlementName": "צפת"},
        )
        self.assertEqual(first.status_code, 202)

        already_active = await self.client.post(
            "/return-home-package-jobs",
            json={"buildingIds": [building_id], "settlementName": "צפת"},
        )

        self.assertEqual(already_active.status_code, 409)
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(empty_name.status_code, 422)
        self.assertEqual(len(self.process_rows()), 1)

    async def test_process_is_completed_when_the_job_ends(self) -> None:
        response = await self.client.post(
            "/return-home-package-jobs",
            json={"buildingIds": [self.create_building()], "settlementName": "צפת"},
        )
        job_id = response.json()["jobId"]
        function, args = self.background_tasks.tasks[0]

        with patch.object(
            settlement_processes_service,
            "process_return_home_package_job",
        ) as job_processor:
            function(*args)

        job_processor.assert_called_once_with(job_id)
        _, _, _, completed_at, status = self.process_rows()[0]
        self.assertIsNotNone(completed_at)
        self.assertEqual(status, "COMPLETED")

    async def test_process_is_completed_and_job_error_is_reraised(
        self,
    ) -> None:
        response = await self.client.post(
            "/return-home-package-jobs",
            json={"buildingIds": [self.create_building()], "settlementName": "צפת"},
        )
        function, args = self.background_tasks.tasks[0]

        with patch.object(
            settlement_processes_service,
            "process_return_home_package_job",
            side_effect=RuntimeError("job failed"),
        ):
            with self.assertRaisesRegex(RuntimeError, "job failed"):
                function(*args)

        self.finish_job(response.json()["jobId"])
        self.assertEqual(self.process_rows()[0][4], "COMPLETED")

    async def test_list_shows_newest_first_with_user_name(self) -> None:
        connection = database.get_connection()
        try:
            connection.executemany(
                "INSERT INTO SettlementProcess "
                "(settlementName, startedBy, startedAt, completedAt, status) "
                "VALUES (?, ?, ?, ?, ?)",
                [
                    ("ירושלים", self.user.id, "2026-12-01 08:00:00",
                     "2026-12-01 08:05:00", "COMPLETED"),
                    ("טבריה", self.user.id, "2026-12-03 08:00:00",
                     None, "PROCESSING"),
                    ("צפת", self.user.id, "2026-12-02 08:00:00",
                     "2026-12-02 08:01:00", "COMPLETED"),
                ],
            )
            connection.commit()
        finally:
            connection.close()

        response = await self.client.get("/settlement-processes")

        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(
            [process["settlementName"] for process in body],
            ["טבריה", "צפת", "ירושלים"],
        )
        self.assertEqual(
            set(body[0]),
            {
                "id",
                "settlementName",
                "startedBy",
                "startedAt",
                "completedAt",
                "status",
            },
        )
        self.assertEqual(body[0]["startedBy"], "Sprint Test User")
        self.assertIsNone(body[0]["completedAt"])
        self.assertEqual(body[0]["status"], "PROCESSING")

    async def test_list_requires_login(self) -> None:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
        ) as anonymous_client:
            response = await anonymous_client.get("/settlement-processes")
        self.assertEqual(response.status_code, 401)
