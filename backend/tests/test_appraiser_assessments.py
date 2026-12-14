import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

from backend.tests.auth_test_helpers import authenticate_test_client


class AppraiserAssessmentApiTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.database_path = (
            Path(self.temporary_directory.name) / "test_database.db"
        )
        self.sqlite_connection_paths: list[Path] = []
        original_connect = sqlite3.connect

        def isolated_connect(_database, *args, **kwargs):
            self.sqlite_connection_paths.append(self.database_path)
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
        await authenticate_test_client(self, self.client, self.database)

    async def asyncTearDown(self) -> None:
        await self.client.aclose()
        self.database.DATABASE_PATH = self.previous_database_path
        self.temporary_directory.cleanup()

    async def create_building(self, suffix: str = "") -> int:
        reporter_suffix = f" {suffix}" if suffix else ""
        email_suffix = suffix or "default"
        address_suffix = f" {suffix}" if suffix else ""
        response = await self.client.post(
            "/reports",
            json={
                "reporterName": f"Appraiser Test Reporter{reporter_suffix}",
                "familyEmail": f"appraiser-test-{email_suffix}@example.com",
                "address": f"14 Main Street{address_suffix}, Example City",
                "damageType": "Structural",
                "description": "Appraiser assessment fixture",
            },
        )
        self.assertEqual(response.status_code, 200)
        return response.json()["id"]

    async def test_assessment_is_persisted_and_building_shows_assessment_status(
        self,
    ) -> None:
        building_id = await self.create_building()
        initial_reports = await self.client.get("/reports")
        initial_report = next(
            report
            for report in initial_reports.json()
            if report["id"] == building_id
        )
        self.assertFalse(initial_report["appraiserAssessmentExists"])
        self.assertEqual(
            initial_report["address"],
            "14 Main Street, Example City",
        )
        self.assertEqual(initial_report["city"], "Example City")
        self.assertEqual(
            initial_report["status"],
            "WAITING_FOR_VALIDATION",
        )

        payload = {
            "severity": "MODERATE",
            "comments": "Cracks observed near the eastern wall.",
            "inspectionDate": "2026-12-06",
            "followUpRequired": True,
        }
        save_response = await self.client.put(
            f"/buildings/{building_id}/appraiser-assessment",
            json=payload,
        )

        self.assertEqual(save_response.status_code, 200)
        self.assertEqual(
            save_response.json(),
            {"buildingId": building_id, **payload},
        )

        refreshed_assessment = await self.client.get(
            f"/buildings/{building_id}/appraiser-assessment"
        )
        refreshed_reports = await self.client.get("/reports")
        refreshed_report = next(
            report
            for report in refreshed_reports.json()
            if report["id"] == building_id
        )
        self.assertEqual(refreshed_assessment.json(), save_response.json())
        self.assertTrue(refreshed_report["appraiserAssessmentExists"])

        updated_payload = {
            **payload,
            "severity": "SEVERE",
            "followUpRequired": False,
        }
        update_response = await self.client.put(
            f"/buildings/{building_id}/appraiser-assessment",
            json=updated_payload,
        )
        self.assertEqual(update_response.status_code, 200)
        self.assertEqual(update_response.json()["severity"], "SEVERE")

        connection = self.database.get_connection()
        try:
            row_count = connection.execute(
                "SELECT COUNT(*) FROM AppraiserAssessment WHERE buildingId = ?",
                (building_id,),
            ).fetchone()[0]
        finally:
            connection.close()
        self.assertEqual(row_count, 1)

    async def test_all_severities_can_be_created_and_updated(self) -> None:
        severity_updates = (
            ("MINOR", "MODERATE"),
            ("MODERATE", "SEVERE"),
            ("SEVERE", "MINOR"),
        )

        for index, (created_severity, updated_severity) in enumerate(
            severity_updates, start=1
        ):
            with self.subTest(
                created_severity=created_severity,
                updated_severity=updated_severity,
            ):
                building_id = await self.create_building(str(index))
                payload = {
                    "severity": created_severity,
                    "comments": "Assessment comments",
                    "inspectionDate": "2026-12-06",
                    "followUpRequired": False,
                }

                create_response = await self.client.put(
                    f"/buildings/{building_id}/appraiser-assessment",
                    json=payload,
                )
                self.assertEqual(create_response.status_code, 200)
                self.assertEqual(
                    create_response.json()["severity"],
                    created_severity,
                )

                updated_payload = {
                    **payload,
                    "severity": updated_severity,
                }
                update_response = await self.client.put(
                    f"/buildings/{building_id}/appraiser-assessment",
                    json=updated_payload,
                )
                self.assertEqual(update_response.status_code, 200)
                self.assertEqual(
                    update_response.json()["severity"],
                    updated_severity,
                )

    async def test_batch_assessment_readiness_returns_present_and_missing(
        self,
    ) -> None:
        assessed_building_id = await self.create_building("assessed")
        unassessed_building_id = await self.create_building("unassessed")
        response = await self.client.put(
            f"/buildings/{assessed_building_id}/appraiser-assessment",
            json={
                "severity": "MODERATE",
                "comments": "Assessment comments",
                "inspectionDate": "2026-12-06",
                "followUpRequired": False,
            },
        )
        self.assertEqual(response.status_code, 200)

        from backend.app.domains.assessments import (
            api as appraiser_assessment_service,
        )

        readiness = (
            appraiser_assessment_service.get_assessment_readiness(
                [assessed_building_id, unassessed_building_id]
            )
        )

        self.assertTrue(readiness[assessed_building_id].exists)
        self.assertEqual(
            readiness[assessed_building_id].severity,
            "MODERATE",
        )
        self.assertFalse(readiness[unassessed_building_id].exists)
        self.assertIsNone(readiness[unassessed_building_id].severity)

    async def test_title_case_database_constraint_is_migrated_with_data(
        self,
    ) -> None:
        building_id = await self.create_building()
        connection = self.database.get_connection()
        try:
            connection.execute("DROP TABLE AppraiserAssessment")
            connection.execute(
                """
                CREATE TABLE AppraiserAssessment (
                    buildingId INTEGER PRIMARY KEY NOT NULL,
                    severity TEXT NOT NULL CHECK (
                        severity IN ('Minor', 'Moderate', 'Severe')
                    ),
                    comments TEXT NOT NULL,
                    inspectionDate TEXT NOT NULL,
                    followUpRequired INTEGER NOT NULL CHECK (
                        followUpRequired IN (0, 1)
                    ),
                    FOREIGN KEY (buildingId)
                        REFERENCES DamageReport(id) ON DELETE CASCADE
                )
                """
            )
            connection.execute(
                """
                INSERT INTO AppraiserAssessment (
                    buildingId, severity, comments, inspectionDate,
                    followUpRequired
                )
                VALUES (?, 'Moderate', ?, ?, 1)
                """,
                (
                    building_id,
                    "Existing assessment comments",
                    "2026-12-05",
                ),
            )
            connection.commit()
        finally:
            connection.close()

        self.database.init_db()

        assessment_response = await self.client.get(
            f"/buildings/{building_id}/appraiser-assessment"
        )
        self.assertEqual(
            assessment_response.json(),
            {
                "buildingId": building_id,
                "severity": "MODERATE",
                "comments": "Existing assessment comments",
                "inspectionDate": "2026-12-05",
                "followUpRequired": True,
            },
        )

        update_response = await self.client.put(
            f"/buildings/{building_id}/appraiser-assessment",
            json={
                "severity": "SEVERE",
                "comments": "Updated assessment comments",
                "inspectionDate": "2026-12-06",
                "followUpRequired": False,
            },
        )
        self.assertEqual(update_response.status_code, 200)
        self.assertEqual(update_response.json()["severity"], "SEVERE")

        connection = self.database.get_connection()
        try:
            migrated_row = connection.execute(
                """
                SELECT severity, comments, inspectionDate, followUpRequired
                FROM AppraiserAssessment
                WHERE buildingId = ?
                """,
                (building_id,),
            ).fetchone()
            table_sql = connection.execute(
                "SELECT sql FROM sqlite_master "
                "WHERE type = 'table' AND name = ?",
                ("AppraiserAssessment",),
            ).fetchone()[0]
        finally:
            connection.close()
        self.assertEqual(
            migrated_row,
            ("SEVERE", "Updated assessment comments", "2026-12-06", 0),
        )
        self.assertIn("'MINOR'", table_sql)
        self.assertIn("'MODERATE'", table_sql)
        self.assertIn("'SEVERE'", table_sql)

    def test_module_initialization_uses_only_temporary_database(self) -> None:
        self.assertTrue(self.sqlite_connection_paths)
        self.assertEqual(
            set(self.sqlite_connection_paths),
            {self.database_path},
        )
        self.assertTrue(self.database_path.is_file())

    async def test_assessment_routes_reject_unknown_buildings(self) -> None:
        get_response = await self.client.get(
            "/buildings/999999/appraiser-assessment"
        )
        save_response = await self.client.put(
            "/buildings/999999/appraiser-assessment",
            json={
                "severity": "MINOR",
                "comments": "",
                "inspectionDate": "2026-12-06",
                "followUpRequired": False,
            },
        )

        self.assertEqual(get_response.status_code, 404)
        self.assertEqual(save_response.status_code, 404)

    async def test_invalid_assessment_fields_are_rejected(self) -> None:
        building_id = await self.create_building()
        valid_payload = {
            "severity": "MINOR",
            "comments": "Assessment comments",
            "inspectionDate": "2026-12-06",
            "followUpRequired": False,
        }
        invalid_payloads = [
            {**valid_payload, "severity": "CRITICAL"},
            {**valid_payload, "inspectionDate": "not-a-date"},
            {**valid_payload, "comments": []},
            {**valid_payload, "followUpRequired": []},
        ]

        for payload in invalid_payloads:
            with self.subTest(payload=payload):
                response = await self.client.put(
                    f"/buildings/{building_id}/appraiser-assessment",
                    json=payload,
                )
                self.assertEqual(response.status_code, 422)

        assessment_response = await self.client.get(
            f"/buildings/{building_id}/appraiser-assessment"
        )
        self.assertIsNone(assessment_response.json())
