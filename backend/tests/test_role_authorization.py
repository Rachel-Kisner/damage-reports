import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import httpx

from backend.tests.auth_test_helpers import authenticate_test_client


class RoleAuthorizationApiTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.database_path = (
            Path(self.temporary_directory.name) / "test_database.db"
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
        self.user = await authenticate_test_client(
            self,
            self.client,
            self.database,
        )
        # SPRINT 3 - NEW: the settlement used by the MUNICIPALITY role below.
        connection = self.database.get_connection()
        try:
            self.settlement_id = connection.execute(
                "SELECT id FROM Settlement WHERE name = ?", ("ירושלים",)
            ).fetchone()[0]
        finally:
            connection.close()

    async def asyncTearDown(self) -> None:
        await self.client.aclose()
        self.database.DATABASE_PATH = self.previous_database_path
        self.temporary_directory.cleanup()

    async def create_building(self) -> int:
        suffix = uuid4().hex
        response = await self.client.post(
            "/reports",
            json={
                "reporterName": f"Role Test {suffix}",
                "familyEmail": f"{suffix}@example.com",
                "address": f"{suffix} Main Street, Example City",
                "damageType": "Structural",
                "description": "Role authorization fixture",
                "settlementId": self.settlement_id,  # SPRINT 3 - NEW
            },
        )
        self.assertEqual(response.status_code, 200)
        return response.json()["id"]

    def set_current_role(self, role: str | None) -> None:
        connection = self.database.get_connection()
        try:
            # SPRINT 3 - CHANGE: a MUNICIPALITY user also needs a settlement
            # (the same one as the building); other roles have none.
            connection.execute(
                "UPDATE User SET role = ?, settlementId = ? WHERE id = ?",
                (
                    role,
                    self.settlement_id if role == "MUNICIPALITY" else None,
                    self.user.id,
                ),
            )
            connection.commit()
        finally:
            connection.close()

    async def test_roles_enforce_allowed_operations_and_blocked_writes(
        self,
    ) -> None:
        building_id = await self.create_building()
        readiness = await self.client.patch(
            f"/reports/{building_id}/readiness",
            json={
                "hasDamagePhotos": True,
                "hasEngineerReport": True,
                "eligibilityChecked": True,
                "apartmentCount": 8,
                "hasSocialApproval": False,
            },
        )
        self.assertEqual(readiness.status_code, 200)

        assessment_payload = {
            "severity": "MODERATE",
            "comments": "Ministry assessment.",
            "inspectionDate": "2026-12-09",
            "followUpRequired": False,
        }
        approval_payload = {
            "waterSupplyOperational": True,
            "electricitySupplyOperational": True,
            "accessRoadsOpen": True,
            "environmentalHazardsCleared": True,
            "comments": "Ministry approval.",
            "authorityApproved": True,
        }

        self.set_current_role("MINISTRY")
        self.assertEqual((await self.client.get("/reports")).status_code, 200)
        self.assertEqual(
            (await self.client.get(f"/reports/{building_id}")).status_code,
            200,
        )
        for endpoint in (
            "appraiser-assessment",
            "local-authority-approval",
        ):
            response = await self.client.get(
                f"/buildings/{building_id}/{endpoint}"
            )
            self.assertEqual(response.status_code, 200)
        ministry_assessment = await self.client.put(
            f"/buildings/{building_id}/appraiser-assessment",
            json=assessment_payload,
        )
        ministry_approval = await self.client.put(
            f"/buildings/{building_id}/local-authority-approval",
            json=approval_payload,
        )
        ministry_budget = await self.client.post(
            f"/buildings/{building_id}/budget-request"
        )
        self.assertEqual(ministry_assessment.status_code, 200)
        self.assertEqual(ministry_approval.status_code, 200)
        self.assertEqual(ministry_budget.status_code, 201)

        self.set_current_role("MUNICIPALITY")
        self.assertEqual((await self.client.get("/reports")).status_code, 200)
        self.assertEqual(
            (await self.client.get(f"/reports/{building_id}")).status_code,
            200,
        )
        municipality_assessment_read = await self.client.get(
            f"/buildings/{building_id}/appraiser-assessment"
        )
        municipality_assessment_write = await self.client.put(
            f"/buildings/{building_id}/appraiser-assessment",
            json={**assessment_payload, "comments": "Must not be saved."},
        )
        municipality_approval_read = await self.client.get(
            f"/buildings/{building_id}/local-authority-approval"
        )
        municipality_approval_write = await self.client.put(
            f"/buildings/{building_id}/local-authority-approval",
            json={**approval_payload, "authorityApproved": False},
        )
        municipality_budget = await self.client.post(
            f"/buildings/{building_id}/budget-request"
        )
        self.assertEqual(municipality_assessment_read.status_code, 403)
        self.assertEqual(municipality_assessment_write.status_code, 403)
        self.assertEqual(municipality_approval_read.status_code, 200)
        self.assertEqual(municipality_approval_write.status_code, 200)
        self.assertEqual(municipality_budget.status_code, 403)

        self.set_current_role("APPRAISER")
        self.assertEqual((await self.client.get("/reports")).status_code, 200)
        self.assertEqual(
            (await self.client.get(f"/reports/{building_id}")).status_code,
            200,
        )
        appraiser_assessment_read = await self.client.get(
            f"/buildings/{building_id}/appraiser-assessment"
        )
        appraiser_assessment_write = await self.client.put(
            f"/buildings/{building_id}/appraiser-assessment",
            json={**assessment_payload, "severity": "SEVERE"},
        )
        appraiser_approval_read = await self.client.get(
            f"/buildings/{building_id}/local-authority-approval"
        )
        appraiser_approval_write = await self.client.put(
            f"/buildings/{building_id}/local-authority-approval",
            json={**approval_payload, "comments": "Must not be saved."},
        )
        appraiser_budget = await self.client.post(
            f"/buildings/{building_id}/budget-request"
        )
        self.assertEqual(appraiser_assessment_read.status_code, 200)
        self.assertEqual(appraiser_assessment_write.status_code, 200)
        self.assertEqual(appraiser_approval_read.status_code, 403)
        self.assertEqual(appraiser_approval_write.status_code, 403)
        self.assertEqual(appraiser_budget.status_code, 403)

        self.set_current_role("MUNICIPALITY")
        final_assessment = await self.client.get(
            f"/buildings/{building_id}/appraiser-assessment"
        )
        self.assertEqual(final_assessment.status_code, 403)
        self.set_current_role("MINISTRY")
        final_assessment = await self.client.get(
            f"/buildings/{building_id}/appraiser-assessment"
        )
        final_approval = await self.client.get(
            f"/buildings/{building_id}/local-authority-approval"
        )
        self.assertEqual(
            final_assessment.json()["comments"],
            "Ministry assessment.",
        )
        self.assertEqual(
            final_approval.json()["comments"],
            "Ministry approval.",
        )

        connection = self.database.get_connection()
        try:
            activity_count = connection.execute(
                "SELECT COUNT(*) FROM ActivityLog WHERE entityId = ?",
                (building_id,),
            ).fetchone()[0]
            report_count = connection.execute(
                "SELECT COUNT(*) FROM DamageReport WHERE id = ?",
                (building_id,),
            ).fetchone()[0]
        finally:
            connection.close()
        self.assertEqual(activity_count, 5)
        self.assertEqual(report_count, 1)

    async def test_unassigned_legacy_role_is_denied_only_on_role_restricted_routes(
        self,
    ) -> None:
        building_id = await self.create_building()
        self.set_current_role(None)

        assessment_read = await self.client.get(
            f"/buildings/{building_id}/appraiser-assessment"
        )
        assessment_write = await self.client.put(
            f"/buildings/{building_id}/appraiser-assessment",
            json={
                "severity": "MINOR",
                "comments": "Must not be saved.",
                "inspectionDate": "2026-12-09",
                "followUpRequired": False,
            },
        )
        approval_read = await self.client.get(
            f"/buildings/{building_id}/local-authority-approval"
        )
        approval_write = await self.client.put(
            f"/buildings/{building_id}/local-authority-approval",
            json={
                "waterSupplyOperational": True,
                "electricitySupplyOperational": True,
                "accessRoadsOpen": True,
                "environmentalHazardsCleared": True,
                "comments": "Must not be saved.",
                "authorityApproved": False,
            },
        )
        budget_write = await self.client.post(
            f"/buildings/{building_id}/budget-request"
        )
        report_list = await self.client.get("/reports")

        self.assertEqual(assessment_read.status_code, 403)
        self.assertEqual(assessment_write.status_code, 403)
        self.assertEqual(approval_read.status_code, 403)
        self.assertEqual(approval_write.status_code, 403)
        self.assertEqual(budget_write.status_code, 403)
        self.assertEqual(report_list.status_code, 200)

        connection = self.database.get_connection()
        try:
            activity_count = connection.execute(
                "SELECT COUNT(*) FROM ActivityLog WHERE entityId = ?",
                (building_id,),
            ).fetchone()[0]
            assessment_count = connection.execute(
                "SELECT COUNT(*) FROM AppraiserAssessment WHERE buildingId = ?",
                (building_id,),
            ).fetchone()[0]
            approval_count = connection.execute(
                "SELECT COUNT(*) FROM LocalAuthorityApproval WHERE buildingId = ?",
                (building_id,),
            ).fetchone()[0]
            budget_count = connection.execute(
                "SELECT COUNT(*) FROM BudgetRequest WHERE buildingId = ?",
                (building_id,),
            ).fetchone()[0]
        finally:
            connection.close()
        self.assertEqual(activity_count, 0)
        self.assertEqual(assessment_count, 0)
        self.assertEqual(approval_count, 0)
        self.assertEqual(budget_count, 0)

    async def test_database_migration_leaves_existing_users_unassigned(
        self,
    ) -> None:
        legacy_database_path = (
            Path(self.temporary_directory.name) / "legacy_database.db"
        )
        connection = sqlite3.connect(legacy_database_path)
        try:
            connection.execute(
                """
                CREATE TABLE User (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    fullName TEXT NOT NULL,
                    username TEXT NOT NULL COLLATE NOCASE UNIQUE,
                    passwordHash TEXT NOT NULL
                )
                """
            )
            connection.execute(
                """
                INSERT INTO User (fullName, username, passwordHash)
                VALUES (?, ?, ?)
                """,
                ("Legacy User", "legacy-user", "unchanged-test-hash"),
            )
            connection.commit()
        finally:
            connection.close()

        original_path = self.database.DATABASE_PATH
        self.database.DATABASE_PATH = legacy_database_path
        try:
            self.database.init_db()
            connection = self.database.get_connection()
            try:
                row = connection.execute(
                    "SELECT fullName, passwordHash, role FROM User "
                    "WHERE username = ?",
                    ("legacy-user",),
                ).fetchone()
                with self.assertRaises(sqlite3.IntegrityError):
                    connection.execute(
                        "UPDATE User SET role = ? WHERE username = ?",
                        ("UNRECOGNIZED", "legacy-user"),
                    )
            finally:
                connection.close()
        finally:
            self.database.DATABASE_PATH = original_path

        self.assertEqual(row, ("Legacy User", "unchanged-test-hash", None))
