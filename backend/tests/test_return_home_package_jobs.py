import asyncio
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

from backend.app import database
from backend.app.domains.buildings import router as buildings_router
from backend.app.main import app
from backend.app.schemas import ReturnHomePackageJobCreate
from backend.app.domains.users.schemas import UserRole  # SPRINT 3 - NEW
from backend.app.domains.users.service import AuthenticatedUser  # SPRINT 3 - NEW
from backend.tests.auth_test_helpers import authenticate_test_client  # SPRINT 3 - NEW


class CommitCheckingBackgroundTasks:
    def __init__(self) -> None:
        self.scheduled_task: tuple[object, tuple[object, ...], dict] | None = None
        self.job_was_committed = False

    def add_task(self, function: object, *args: object, **kwargs: object) -> None:
        connection = database.get_connection()
        try:
            job = connection.execute(
                "SELECT id FROM ReturnHomePackageJob WHERE id = ?",
                (args[0],),
            ).fetchone()
            result_count = connection.execute(
                "SELECT COUNT(*) FROM ReturnHomePackageJobResult WHERE jobId = ?",
                (args[0],),
            ).fetchone()[0]
        finally:
            connection.close()

        self.job_was_committed = job is not None and result_count == 1
        self.scheduled_task = (function, args, kwargs)


class ReturnHomePackageJobApiTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.previous_database_path = database.DATABASE_PATH
        database.DATABASE_PATH = (
            Path(self.temporary_directory.name) / "test_database.db"
        )
        database.init_db()
        self.job_processor_patcher = patch(
            "backend.app.domains.buildings.router.process_return_home_package_job"
        )
        self.job_processor = self.job_processor_patcher.start()

    async def asyncSetUp(self) -> None:
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
        )
        # SPRINT 3 - NEW: the job endpoints now require a login.
        await authenticate_test_client(self, self.client, database)

    async def asyncTearDown(self) -> None:
        try:
            await self.client.aclose()
        finally:
            self.job_processor_patcher.stop()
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
                VALUES (?, ?, ?, ?, 'NEW')
                """,
                ("Test Reporter", "Test Address", "Structural", "Test"),
            )
            connection.commit()
            return int(cursor.lastrowid)
        finally:
            connection.close()

    async def create_job(self, building_ids: list[int]) -> httpx.Response:
        return await self.client.post(
            "/return-home-package-jobs",
            json={"buildingIds": building_ids},
        )

    def get_job_and_results(
        self,
        job_id: str,
    ) -> tuple[sqlite3.Row | tuple, list[sqlite3.Row | tuple]]:
        connection = database.get_connection()
        try:
            job = connection.execute(
                """
                SELECT id, status, total, processed, succeeded, failed, skipped
                FROM ReturnHomePackageJob
                WHERE id = ?
                """,
                (job_id,),
            ).fetchone()
            results = connection.execute(
                """
                SELECT jobId, buildingId, outcome
                FROM ReturnHomePackageJobResult
                WHERE jobId = ?
                ORDER BY buildingId
                """,
                (job_id,),
            ).fetchall()
            return job, results
        finally:
            connection.close()

    async def test_create_job_and_pending_results(self) -> None:
        building_ids = [self.create_building(), self.create_building()]

        response = await self.create_job(building_ids)

        self.assertEqual(response.status_code, 202)
        body = response.json()
        self.assertEqual(set(body), {"jobId", "status"})
        self.assertTrue(body["jobId"])
        self.assertEqual(body["status"], "PENDING")
        job, results = self.get_job_and_results(body["jobId"])
        self.assertEqual(
            job,
            (body["jobId"], "PENDING", 2, 0, 0, 0, 0),
        )
        self.assertEqual(
            results,
            [
                (body["jobId"], building_ids[0], "PENDING"),
                (body["jobId"], building_ids[1], "PENDING"),
            ],
        )
        self.job_processor.assert_called_once_with(body["jobId"])

    def test_creation_schedules_processing_after_transaction_commit(self) -> None:
        building_id = self.create_building()
        background_tasks = CommitCheckingBackgroundTasks()

        response = buildings_router.create_return_home_package_job(
            ReturnHomePackageJobCreate(buildingIds=[building_id]),
            background_tasks,
            # SPRINT 3 - NEW: the router function now receives the user
            current_user=AuthenticatedUser(
                id=1,
                full_name="Test Ministry User",
                username="test-ministry-user",
                role=UserRole.MINISTRY,
            ),
        )

        self.assertEqual(response["status"], "PENDING")
        self.assertTrue(background_tasks.job_was_committed)
        self.assertEqual(
            background_tasks.scheduled_task,
            (self.job_processor, (response["jobId"],), {}),
        )

    async def test_get_job_status_includes_outcomes_failures_and_document_urls(
        self,
    ) -> None:
        building_ids = [
            self.create_building(),
            self.create_building(),
            self.create_building(),
        ]
        created = await self.create_job(building_ids)
        job_id = created.json()["jobId"]

        connection = database.get_connection()
        try:
            connection.execute(
                """
                UPDATE ReturnHomePackageJobResult
                SET outcome = 'SUCCEEDED',
                    generatedFilename = 'return-home-package-saved.pdf',
                    completedAt = CURRENT_TIMESTAMP
                WHERE jobId = ? AND buildingId = ?
                """,
                (job_id, building_ids[0]),
            )
            connection.execute(
                """
                UPDATE ReturnHomePackageJobResult
                SET outcome = 'FAILED',
                    failureReason = 'PDF generation failed',
                    completedAt = CURRENT_TIMESTAMP
                WHERE jobId = ? AND buildingId = ?
                """,
                (job_id, building_ids[1]),
            )
            connection.execute(
                """
                UPDATE ReturnHomePackageJobResult
                SET outcome = 'SKIPPED',
                    completedAt = CURRENT_TIMESTAMP
                WHERE jobId = ? AND buildingId = ?
                """,
                (job_id, building_ids[2]),
            )
            connection.execute(
                """
                UPDATE ReturnHomePackageJob
                SET status = 'IN_PROGRESS',
                    processed = 3,
                    succeeded = 1,
                    failed = 1,
                    skipped = 1
                WHERE id = ?
                """,
                (job_id,),
            )
            connection.commit()
        finally:
            connection.close()

        response = await self.client.get(
            f"/return-home-package-jobs/{job_id}"
        )

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(
            {
                key: body[key]
                for key in (
                    "jobId",
                    "status",
                    "total",
                    "processed",
                    "succeeded",
                    "failed",
                    "skipped",
                )
            },
            {
                "jobId": job_id,
                "status": "IN_PROGRESS",
                "total": 3,
                "processed": 3,
                "succeeded": 1,
                "failed": 1,
                "skipped": 1,
            },
        )
        results = body["results"]
        self.assertEqual(
            [result["buildingId"] for result in results],
            building_ids,
        )
        self.assertEqual(
            [result["outcome"] for result in results],
            ["SUCCEEDED", "FAILED", "SKIPPED"],
        )
        self.assertEqual(
            results[0]["documentUrl"],
            (
                "http://testserver/generated/return-home-packages/"
                "return-home-package-saved.pdf"
            ),
        )
        self.assertIsNone(results[0]["failureReason"])
        self.assertEqual(results[1]["failureReason"], "PDF generation failed")
        self.assertIsNone(results[1]["documentUrl"])
        self.assertIsNone(results[2]["failureReason"])
        self.assertIsNone(results[2]["documentUrl"])

    async def test_unknown_job_returns_404(self) -> None:
        response = await self.client.get(
            "/return-home-package-jobs/unknown-job"
        )

        self.assertEqual(response.status_code, 404)

    async def test_invalid_building_id_lists_are_rejected(self) -> None:
        for building_ids in ([], [0], [1, 1]):
            with self.subTest(building_ids=building_ids):
                response = await self.create_job(building_ids)
                self.assertEqual(response.status_code, 422)

    async def test_unknown_building_returns_404_without_creating_job(
        self,
    ) -> None:
        response = await self.create_job([999999])

        self.assertEqual(response.status_code, 404)
        connection = database.get_connection()
        try:
            job_count = connection.execute(
                "SELECT COUNT(*) FROM ReturnHomePackageJob"
            ).fetchone()[0]
        finally:
            connection.close()
        self.assertEqual(job_count, 0)

    async def test_concurrent_requests_create_only_one_active_job(self) -> None:
        building_id = self.create_building()

        responses = await asyncio.gather(
            self.create_job([building_id]),
            self.create_job([building_id]),
        )

        self.assertEqual(
            sorted(response.status_code for response in responses),
            [202, 409],
        )
        connection = database.get_connection()
        try:
            job_count = connection.execute(
                """
                SELECT COUNT(*)
                FROM ReturnHomePackageJob
                WHERE status IN ('PENDING', 'IN_PROGRESS')
                """
            ).fetchone()[0]
            result_count = connection.execute(
                "SELECT COUNT(*) FROM ReturnHomePackageJobResult"
            ).fetchone()[0]
        finally:
            connection.close()
        self.assertEqual(job_count, 1)
        self.assertEqual(result_count, 1)
        self.job_processor.assert_called_once()


if __name__ == "__main__":
    unittest.main()
