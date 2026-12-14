import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

from backend.tests.auth_test_helpers import authenticate_test_client


class LocalAuthorityApprovalApiTests(unittest.IsolatedAsyncioTestCase):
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
                "reporterName": f"Local Authority Test Reporter{reporter_suffix}",
                "familyEmail": f"local-authority-test-{email_suffix}@example.com",
                "address": f"25 Main Street{address_suffix}, Example City",
                "damageType": "Infrastructure",
                "description": "Local authority approval fixture",
            },
        )
        self.assertEqual(response.status_code, 200)
        return response.json()["id"]

    def valid_payload(self) -> dict[str, bool | str]:
        return {
            "waterSupplyOperational": True,
            "electricitySupplyOperational": False,
            "accessRoadsOpen": True,
            "environmentalHazardsCleared": False,
            "comments": "Infrastructure checks completed.",
            "authorityApproved": False,
        }

    async def test_reports_indicate_local_authority_approval(self) -> None:
        building_id = await self.create_building()

        initial_reports = await self.client.get("/reports")
        initial_report = next(
            report
            for report in initial_reports.json()
            if report["id"] == building_id
        )
        self.assertFalse(initial_report["localAuthorityApprovalExists"])
        self.assertFalse(initial_report["appraiserAssessmentExists"])

        save_response = await self.client.put(
            f"/buildings/{building_id}/local-authority-approval",
            json=self.valid_payload(),
        )
        self.assertEqual(save_response.status_code, 200)

        refreshed_reports = await self.client.get("/reports")
        refreshed_report = next(
            report
            for report in refreshed_reports.json()
            if report["id"] == building_id
        )
        self.assertTrue(refreshed_report["localAuthorityApprovalExists"])
        self.assertTrue(
            refreshed_report["awaitingLocalAuthorityApproval"]
        )
        self.assertEqual(
            refreshed_report["address"],
            "25 Main Street, Example City",
        )

        approved_payload = {**self.valid_payload(), "authorityApproved": True}
        approved_response = await self.client.put(
            f"/buildings/{building_id}/local-authority-approval",
            json=approved_payload,
        )
        self.assertEqual(approved_response.status_code, 200)
        approved_reports = await self.client.get("/reports")
        approved_report = next(
            report
            for report in approved_reports.json()
            if report["id"] == building_id
        )
        self.assertFalse(approved_report["awaitingLocalAuthorityApproval"])

    async def test_create_update_and_retrieve_one_approval_record(self) -> None:
        building_id = await self.create_building()
        payload = self.valid_payload()

        create_response = await self.client.put(
            f"/buildings/{building_id}/local-authority-approval",
            json=payload,
        )
        self.assertEqual(create_response.status_code, 200)
        self.assertEqual(
            create_response.json(),
            {"buildingId": building_id, **payload},
        )

        updated_payload = {
            **payload,
            "waterSupplyOperational": False,
            "electricitySupplyOperational": True,
            "environmentalHazardsCleared": True,
            "comments": "Updated after a follow-up check.",
            "authorityApproved": True,
        }
        update_response = await self.client.put(
            f"/buildings/{building_id}/local-authority-approval",
            json=updated_payload,
        )
        self.assertEqual(update_response.status_code, 200)
        self.assertEqual(
            update_response.json(),
            {"buildingId": building_id, **updated_payload},
        )

        get_response = await self.client.get(
            f"/buildings/{building_id}/local-authority-approval"
        )
        self.assertEqual(get_response.status_code, 200)
        self.assertEqual(get_response.json(), update_response.json())

        connection = self.database.get_connection()
        try:
            row_count = connection.execute(
                """
                SELECT COUNT(*)
                FROM LocalAuthorityApproval
                WHERE buildingId = ?
                """,
                (building_id,),
            ).fetchone()[0]
        finally:
            connection.close()
        self.assertEqual(row_count, 1)

    async def test_missing_approval_returns_null_and_unknown_building_returns_404(
        self,
    ) -> None:
        building_id = await self.create_building()

        missing_response = await self.client.get(
            f"/buildings/{building_id}/local-authority-approval"
        )
        self.assertEqual(missing_response.status_code, 200)
        self.assertIsNone(missing_response.json())

        unknown_get_response = await self.client.get(
            "/buildings/999999/local-authority-approval"
        )
        unknown_put_response = await self.client.put(
            "/buildings/999999/local-authority-approval",
            json=self.valid_payload(),
        )
        self.assertEqual(unknown_get_response.status_code, 404)
        self.assertEqual(unknown_put_response.status_code, 404)

    async def test_boolean_and_comments_fields_are_validated(self) -> None:
        building_id = await self.create_building()
        payload = self.valid_payload()
        invalid_payloads = [
            {**payload, "waterSupplyOperational": []},
            {**payload, "electricitySupplyOperational": "not-a-boolean"},
            {**payload, "accessRoadsOpen": {}},
            {**payload, "environmentalHazardsCleared": "unknown"},
            {**payload, "authorityApproved": []},
            {**payload, "comments": []},
        ]

        for invalid_payload in invalid_payloads:
            with self.subTest(payload=invalid_payload):
                response = await self.client.put(
                    f"/buildings/{building_id}/local-authority-approval",
                    json=invalid_payload,
                )
                self.assertEqual(response.status_code, 422)

        missing_response = await self.client.get(
            f"/buildings/{building_id}/local-authority-approval"
        )
        self.assertIsNone(missing_response.json())

    async def test_batch_approval_readiness_returns_present_and_missing(
        self,
    ) -> None:
        approved_building_id = await self.create_building("approved")
        unapproved_building_id = await self.create_building("unapproved")
        missing_building_id = await self.create_building("missing")

        approved_payload = {**self.valid_payload(), "authorityApproved": True}
        unapproved_payload = {
            **self.valid_payload(),
            "authorityApproved": False,
        }
        for building_id, payload in (
            (approved_building_id, approved_payload),
            (unapproved_building_id, unapproved_payload),
        ):
            response = await self.client.put(
                f"/buildings/{building_id}/local-authority-approval",
                json=payload,
            )
            self.assertEqual(response.status_code, 200)

        from backend.app.domains.municipal_approvals import (
            api as local_authority_approval_service,
        )

        readiness = (
            local_authority_approval_service.get_approval_readiness(
                [
                    approved_building_id,
                    unapproved_building_id,
                    missing_building_id,
                ]
            )
        )

        self.assertTrue(readiness[approved_building_id].exists)
        self.assertTrue(readiness[approved_building_id].authority_approved)
        self.assertTrue(readiness[unapproved_building_id].exists)
        self.assertFalse(readiness[unapproved_building_id].authority_approved)
        self.assertFalse(readiness[missing_building_id].exists)
        self.assertFalse(readiness[missing_building_id].authority_approved)

    async def test_approval_persists_across_new_database_connections(self) -> None:
        building_id = await self.create_building()
        payload = self.valid_payload()
        save_response = await self.client.put(
            f"/buildings/{building_id}/local-authority-approval",
            json=payload,
        )
        self.assertEqual(save_response.status_code, 200)

        first_connection = self.database.get_connection()
        try:
            first_row = first_connection.execute(
                """
                SELECT buildingId, waterSupplyOperational,
                       electricitySupplyOperational, accessRoadsOpen,
                       environmentalHazardsCleared, comments,
                       authorityApproved
                FROM LocalAuthorityApproval
                WHERE buildingId = ?
                """,
                (building_id,),
            ).fetchone()
        finally:
            first_connection.close()

        second_connection = self.database.get_connection()
        try:
            reopened_row = second_connection.execute(
                """
                SELECT buildingId, waterSupplyOperational,
                       electricitySupplyOperational, accessRoadsOpen,
                       environmentalHazardsCleared, comments,
                       authorityApproved
                FROM LocalAuthorityApproval
                WHERE buildingId = ?
                """,
                (building_id,),
            ).fetchone()
        finally:
            second_connection.close()

        self.assertEqual(reopened_row, first_row)
        self.assertEqual(
            set(self.sqlite_connection_paths),
            {self.database_path},
        )
