import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit
from unittest.mock import patch

import httpx

from backend.tests.auth_test_helpers import (
    TEST_PASSWORD,
    TEST_USERNAME,
    authenticate_test_client,
)
from backend.scripts.seed_sample_buildings import seed_sample_buildings


class SeedSampleBuildingsTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.database_path = (
            Path(self.temporary_directory.name) / "seed_test_database.db"
        )
        original_connect = sqlite3.connect

        def isolated_connect(_database, *args, **kwargs):
            return original_connect(self.database_path, *args, **kwargs)

        with patch("sqlite3.connect", side_effect=isolated_connect):
            from backend.app import database
            from backend.app.main import app

            self.database = database
            self.app = app
            self.previous_database_path = database.DATABASE_PATH
            database.DATABASE_PATH = self.database_path
            database.init_db()

    async def asyncSetUp(self) -> None:
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app),
            base_url="http://testserver",
        )
        self.seed_credentials_patcher = patch.dict(
            os.environ,
            {
                "DAMAGE_REPORT_SEED_USERNAME": TEST_USERNAME,
                "DAMAGE_REPORT_SEED_PASSWORD": TEST_PASSWORD,
            },
        )
        self.seed_credentials_patcher.start()
        await authenticate_test_client(self, self.client, self.database)

    async def asyncTearDown(self) -> None:
        await self.client.aclose()
        self.seed_credentials_patcher.stop()
        self.database.DATABASE_PATH = self.previous_database_path
        self.temporary_directory.cleanup()

    async def request_json(
        self,
        method: str,
        url: str,
        payload: dict[str, object] | None,
    ) -> object:
        path = urlsplit(url).path
        if payload is None:
            response = await self.client.request(method, path)
        else:
            response = await self.client.request(method, path, json=payload)
        response.raise_for_status()
        return response.json()

    async def test_seed_creates_twenty_valid_records_and_is_idempotent(
        self,
    ) -> None:
        existing_response = await self.client.post(
            "/reports",
            json={
                "reporterName": "Existing Building",
                "familyEmail": "existing@example.com",
                "address": "Existing Street",
                "damageType": "Structural",
                "description": "Existing record to preserve.",
            },
        )
        self.assertEqual(existing_response.status_code, 200)
        existing_before = existing_response.json()

        created_count = await seed_sample_buildings(
            "http://testserver",
            self.request_json,
        )

        self.assertEqual(created_count, 20)
        reports_response = await self.client.get("/reports")
        self.assertEqual(reports_response.status_code, 200)
        reports = reports_response.json()
        sample_reports = [
            report
            for report in reports
            if report["reporterName"].startswith("Sprint 1 Sample Building ")
        ]
        self.assertEqual(len(sample_reports), 20)
        self.assertEqual(
            sum(report["returnHomePackageEligible"] for report in sample_reports),
            10,
        )
        self.assertEqual(
            sum(not report["returnHomePackageEligible"] for report in sample_reports),
            10,
        )
        self.assertTrue(
            all(
                report["familyEmail"].endswith("@example.com")
                for report in sample_reports
            )
        )

        existing_after = next(
            report
            for report in reports
            if report["id"] == existing_before["id"]
        )
        self.assertEqual(existing_after, existing_before)
        self.assertEqual(len(reports), 21)

        created_again = await seed_sample_buildings(
            "http://testserver",
            self.request_json,
        )
        reports_after_rerun = (await self.client.get("/reports")).json()
        self.assertEqual(created_again, 0)
        self.assertEqual(reports_after_rerun, reports)

    async def test_partial_seed_is_refused_without_creating_more_records(
        self,
    ) -> None:
        partial_response = await self.client.post(
            "/reports",
            json={
                "reporterName": "Sprint 1 Sample Building 01",
                "familyEmail": "family.sample01@example.com",
                "address": "Sample Street 01, Sample City",
                "damageType": "Structural",
                "description": "Development sample building.",
            },
        )
        self.assertEqual(partial_response.status_code, 200)
        reports_before = (await self.client.get("/reports")).json()

        with self.assertRaisesRegex(RuntimeError, "partial or inconsistent"):
            await seed_sample_buildings(
                "http://testserver",
                self.request_json,
            )

        reports_after = (await self.client.get("/reports")).json()
        self.assertEqual(reports_after, reports_before)
