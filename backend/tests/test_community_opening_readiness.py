import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import httpx

from backend.tests.auth_test_helpers import authenticate_test_client


class CommunityOpeningReadinessTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        root = Path(self.temporary_directory.name)
        self.database_path = root / "damage_reports.db"
        self.package_directory = root / "packages"
        self.sqlite_connection_paths: list[Path] = []
        original_connect = sqlite3.connect

        def isolated_connect(_database, *args, **kwargs):
            self.sqlite_connection_paths.append(self.database_path)
            return original_connect(self.database_path, *args, **kwargs)

        with patch("sqlite3.connect", side_effect=isolated_connect):
            from backend.app import database
            from backend.app.main import app
            from backend.app.services import return_home_package_pdf_service

            self.database = database
            self.app = app
            self.pdf_service = return_home_package_pdf_service
            self.previous_database_path = database.DATABASE_PATH
            self.previous_package_directory = (
                return_home_package_pdf_service.PACKAGE_DIRECTORY
            )
            database.DATABASE_PATH = self.database_path
            database.init_db()

        self.pdf_service.PACKAGE_DIRECTORY = self.package_directory

    async def asyncSetUp(self) -> None:
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app),
            base_url="http://testserver",
        )
        await authenticate_test_client(self, self.client, self.database)

    async def asyncTearDown(self) -> None:
        await self.client.aclose()
        self.database.DATABASE_PATH = self.previous_database_path
        self.pdf_service.PACKAGE_DIRECTORY = self.previous_package_directory
        self.temporary_directory.cleanup()

    async def create_building(
        self,
        *,
        has_damage_photos: bool = True,
        has_engineer_report: bool = True,
        eligibility_checked: bool = True,
        apartment_count: int = 8,
        has_social_approval: bool = False,
    ) -> int:
        suffix = uuid4().hex
        response = await self.client.post(
            "/reports",
            json={
                "reporterName": f"Community Readiness {suffix}",
                "familyEmail": f"{suffix}@example.com",
                "address": f"{suffix} Main Street, Example City",
                "damageType": "Infrastructure",
                "description": "Community opening readiness fixture",
            },
        )
        self.assertEqual(response.status_code, 200)
        building_id = response.json()["id"]

        readiness_response = await self.client.patch(
            f"/reports/{building_id}/readiness",
            json={
                "hasDamagePhotos": has_damage_photos,
                "hasEngineerReport": has_engineer_report,
                "eligibilityChecked": eligibility_checked,
                "apartmentCount": apartment_count,
                "hasSocialApproval": has_social_approval,
            },
        )
        self.assertEqual(readiness_response.status_code, 200)
        return building_id

    async def add_budget_request(self, building_id: int) -> None:
        response = await self.client.post(
            f"/buildings/{building_id}/budget-request"
        )
        self.assertEqual(response.status_code, 201)

    def save_package_file(self, building_id: int) -> None:
        self.package_directory.mkdir(parents=True, exist_ok=True)
        filename = f"return-home-package-test-{building_id}.pdf"
        (self.package_directory / filename).write_bytes(b"%PDF-1.4\nfixture")

        connection = self.database.get_connection()
        try:
            connection.execute(
                """
                UPDATE DamageReport
                SET returnHomePackageFilename = ?
                WHERE id = ?
                """,
                (filename, building_id),
            )
            connection.commit()
        finally:
            connection.close()

    async def save_appraiser_assessment(
        self,
        building_id: int,
        severity: str,
    ) -> None:
        response = await self.client.put(
            f"/buildings/{building_id}/appraiser-assessment",
            json={
                "severity": severity,
                "comments": "Assessment for community opening.",
                "inspectionDate": "2026-12-07",
                "followUpRequired": False,
            },
        )
        self.assertEqual(response.status_code, 200)

    async def save_authority_approval(
        self,
        building_id: int,
        authority_approved: bool,
    ) -> None:
        response = await self.client.put(
            f"/buildings/{building_id}/local-authority-approval",
            json={
                "waterSupplyOperational": False,
                "electricitySupplyOperational": False,
                "accessRoadsOpen": False,
                "environmentalHazardsCleared": False,
                "comments": "Approval fixture.",
                "authorityApproved": authority_approved,
            },
        )
        self.assertEqual(response.status_code, 200)

    async def prepare_other_conditions(self, building_id: int) -> None:
        await self.add_budget_request(building_id)
        self.save_package_file(building_id)

    async def get_building(self, building_id: int) -> dict:
        response = await self.client.get("/reports")
        self.assertEqual(response.status_code, 200)
        return next(
            report
            for report in response.json()
            if report["id"] == building_id
        )

    async def test_minimal_and_moderate_assessments_can_be_eligible(
        self,
    ) -> None:
        for severity in ("MINOR", "MODERATE"):
            with self.subTest(severity=severity):
                building_id = await self.create_building()
                await self.prepare_other_conditions(building_id)
                await self.save_appraiser_assessment(building_id, severity)
                await self.save_authority_approval(building_id, True)

                report = await self.get_building(building_id)

                self.assertTrue(report["communityOpeningEligible"])
                self.assertFalse(report["awaitingAppraiserAssessment"])
                self.assertFalse(report["awaitingLocalAuthorityApproval"])
                self.assertFalse(report["hasOtherCommunityOpeningBlockers"])

    async def test_missing_appraiser_assessment_is_a_separate_blocker(
        self,
    ) -> None:
        building_id = await self.create_building()
        await self.prepare_other_conditions(building_id)
        await self.save_authority_approval(building_id, True)

        report = await self.get_building(building_id)

        self.assertFalse(report["communityOpeningEligible"])
        self.assertTrue(report["awaitingAppraiserAssessment"])
        self.assertFalse(report["awaitingLocalAuthorityApproval"])
        self.assertFalse(report["hasOtherCommunityOpeningBlockers"])

    async def test_severe_appraisal_is_an_other_blocker(self) -> None:
        building_id = await self.create_building()
        await self.prepare_other_conditions(building_id)
        await self.save_appraiser_assessment(building_id, "SEVERE")
        await self.save_authority_approval(building_id, True)

        report = await self.get_building(building_id)

        self.assertFalse(report["communityOpeningEligible"])
        self.assertFalse(report["awaitingAppraiserAssessment"])
        self.assertFalse(report["awaitingLocalAuthorityApproval"])
        self.assertTrue(report["hasOtherCommunityOpeningBlockers"])

    async def test_missing_authority_record_is_awaiting_approval(self) -> None:
        building_id = await self.create_building()
        await self.prepare_other_conditions(building_id)
        await self.save_appraiser_assessment(building_id, "MINOR")

        report = await self.get_building(building_id)

        self.assertFalse(report["communityOpeningEligible"])
        self.assertFalse(report["awaitingAppraiserAssessment"])
        self.assertTrue(report["awaitingLocalAuthorityApproval"])
        self.assertFalse(report["hasOtherCommunityOpeningBlockers"])

    async def test_false_authority_decision_is_awaiting_approval(self) -> None:
        building_id = await self.create_building()
        await self.prepare_other_conditions(building_id)
        await self.save_appraiser_assessment(building_id, "MODERATE")
        await self.save_authority_approval(building_id, False)

        report = await self.get_building(building_id)

        self.assertFalse(report["communityOpeningEligible"])
        self.assertTrue(report["awaitingLocalAuthorityApproval"])
        self.assertFalse(report["hasOtherCommunityOpeningBlockers"])

    async def test_missing_saved_pdf_blocks_community_opening(self) -> None:
        building_id = await self.create_building()
        await self.add_budget_request(building_id)
        await self.save_appraiser_assessment(building_id, "MINOR")
        await self.save_authority_approval(building_id, True)

        report = await self.get_building(building_id)

        self.assertFalse(report["communityOpeningEligible"])
        self.assertTrue(report["hasOtherCommunityOpeningBlockers"])

    async def test_existing_conditions_are_checked_on_current_data(
        self,
    ) -> None:
        building_id = await self.create_building(
            has_damage_photos=False,
            has_engineer_report=False,
            eligibility_checked=False,
            apartment_count=30,
            has_social_approval=False,
        )
        self.save_package_file(building_id)
        await self.save_appraiser_assessment(building_id, "MODERATE")
        await self.save_authority_approval(building_id, True)

        report = await self.get_building(building_id)

        self.assertFalse(report["communityOpeningEligible"])
        self.assertTrue(report["hasOtherCommunityOpeningBlockers"])

    async def test_missing_budget_request_blocks_community_opening(
        self,
    ) -> None:
        building_id = await self.create_building()
        self.save_package_file(building_id)
        await self.save_appraiser_assessment(building_id, "MINOR")
        await self.save_authority_approval(building_id, True)

        report = await self.get_building(building_id)

        self.assertFalse(report["communityOpeningEligible"])
        self.assertTrue(report["hasOtherCommunityOpeningBlockers"])

    async def test_social_approval_needed_after_package_blocks_opening(
        self,
    ) -> None:
        building_id = await self.create_building()
        await self.prepare_other_conditions(building_id)
        await self.save_appraiser_assessment(building_id, "MINOR")
        await self.save_authority_approval(building_id, True)
        self.assertTrue(
            (await self.get_building(building_id))["communityOpeningEligible"]
        )

        # More than 24 apartments now requires a social approval
        response = await self.client.patch(
            f"/reports/{building_id}/readiness",
            json={"apartmentCount": 30},
        )
        self.assertEqual(response.status_code, 200)

        report = await self.get_building(building_id)
        self.assertTrue(report["socialApprovalRequired"])
        self.assertFalse(report["communityOpeningEligible"])
        self.assertTrue(report["hasOtherCommunityOpeningBlockers"])

    async def test_missing_multiple_conditions_counts_overlapping_categories(
        self,
    ) -> None:
        building_id = await self.create_building()

        report = await self.get_building(building_id)

        self.assertFalse(report["communityOpeningEligible"])
        self.assertTrue(report["awaitingAppraiserAssessment"])
        self.assertTrue(report["awaitingLocalAuthorityApproval"])
        self.assertTrue(report["hasOtherCommunityOpeningBlockers"])

    async def test_saved_changes_are_reflected_in_the_next_report_response(
        self,
    ) -> None:
        building_id = await self.create_building()
        await self.prepare_other_conditions(building_id)

        initial = await self.get_building(building_id)
        self.assertTrue(initial["awaitingAppraiserAssessment"])
        self.assertTrue(initial["awaitingLocalAuthorityApproval"])
        self.assertFalse(initial["communityOpeningEligible"])

        await self.save_appraiser_assessment(building_id, "MINOR")
        await self.save_authority_approval(building_id, True)
        after_approval = await self.get_building(building_id)
        self.assertTrue(after_approval["communityOpeningEligible"])

        await self.save_appraiser_assessment(building_id, "SEVERE")
        after_severe_assessment = await self.get_building(building_id)
        self.assertFalse(after_severe_assessment["communityOpeningEligible"])
        self.assertTrue(
            after_severe_assessment["hasOtherCommunityOpeningBlockers"]
        )

        await self.save_authority_approval(building_id, False)
        after_authority_change = await self.get_building(building_id)
        self.assertTrue(
            after_authority_change["awaitingLocalAuthorityApproval"]
        )

    async def test_report_response_keeps_existing_fields_and_workflow_values(
        self,
    ) -> None:
        building_id = await self.create_building()
        await self.prepare_other_conditions(building_id)
        await self.save_appraiser_assessment(building_id, "MODERATE")
        await self.save_authority_approval(building_id, True)
        for status in (
            "NEW", "IN_REVIEW", "IN_REHABILITATION", "REHABILITATION_COMPLETED"
        ):
            status_response = await self.client.patch(
                f"/reports/{building_id}/status",
                json={"status": status},
            )
            self.assertEqual(status_response.status_code, 200, status)

        report = await self.get_building(building_id)
        existing_fields = {
            "id",
            "reporterName",
            "familyEmail",
            "address",
            "city",
            "damageType",
            "description",
            "status",
            "hasDamagePhotos",
            "hasEngineerReport",
            "eligibilityChecked",
            "apartmentCount",
            "hasSocialApproval",
            "rehabilitationReady",
            "workQueueReady",
            "socialApprovalRequired",
            "canOpenBudgetRequest",
            "readyForBudgetRelease",
            "budgetRequestExists",
            "returnHomePackageEligible",
            "returnHomePackageUrl",
            "appraiserAssessmentExists",
            "localAuthorityApprovalExists",
        }

        self.assertTrue(existing_fields.issubset(report))
        self.assertEqual(report["status"], "REHABILITATION_COMPLETED")
        self.assertTrue(report["returnHomePackageEligible"])
        self.assertTrue(report["communityOpeningEligible"])

    async def test_pdf_filename_without_existing_file_is_not_eligible(
        self,
    ) -> None:
        building_id = await self.create_building()
        await self.add_budget_request(building_id)
        await self.save_appraiser_assessment(building_id, "MINOR")
        await self.save_authority_approval(building_id, True)

        connection = self.database.get_connection()
        try:
            connection.execute(
                """
                UPDATE DamageReport
                SET returnHomePackageFilename = ?
                WHERE id = ?
                """,
                (f"missing-package-{building_id}.pdf", building_id),
            )
            connection.commit()
        finally:
            connection.close()

        report = await self.get_building(building_id)

        self.assertFalse(report["communityOpeningEligible"])
        self.assertTrue(report["hasOtherCommunityOpeningBlockers"])

    async def test_all_connections_use_the_isolated_database(self) -> None:
        building_id = await self.create_building()
        await self.get_building(building_id)

        self.assertTrue(self.sqlite_connection_paths)
        self.assertEqual(set(self.sqlite_connection_paths), {self.database_path})
