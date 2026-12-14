import asyncio
import csv
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import httpx

from backend.tests.auth_test_helpers import authenticate_test_client

_module_import_directory = tempfile.TemporaryDirectory()
_module_import_database = (
    Path(_module_import_directory.name) / "module_import_database.db"
)
_module_import_connect = sqlite3.connect


def _isolated_module_connect(_database, *args, **kwargs):
    return _module_import_connect(_module_import_database, *args, **kwargs)


with patch("sqlite3.connect", side_effect=_isolated_module_connect):
    from backend.app import database
    from backend.app.main import app
    from backend.app.services import (
        mock_notification_service,
        return_home_package_generation_service,
        return_home_package_pdf_service,
        return_home_package_service,
    )

_module_import_directory.cleanup()


READY_REPORT = {
    "hasDamagePhotos": True,
    "hasEngineerReport": True,
    "eligibilityChecked": True,
}


class ReturnHomePackageEligibilityTests(unittest.TestCase):
    def test_missing_budget_request_is_ineligible(self) -> None:
        result = return_home_package_service.check_return_home_package_eligibility(
            {**READY_REPORT, "status": "REHABILITATION_COMPLETED"},
            budget_request_exists=False,
        )

        self.assertFalse(result.eligible)
        self.assertIn("An actual budget request must exist", result.reasons)

    def test_in_progress_rehabilitation_is_ineligible(self) -> None:
        result = return_home_package_service.check_return_home_package_eligibility(
            {**READY_REPORT, "status": "IN_REHABILITATION"},
            budget_request_exists=True,
        )

        self.assertFalse(result.eligible)
        self.assertIn("Rehabilitation must be completed", result.reasons)

    def test_budget_request_and_completed_rehabilitation_are_eligible(self) -> None:
        result = return_home_package_service.check_return_home_package_eligibility(
            {**READY_REPORT, "status": "REHABILITATION_COMPLETED"},
            budget_request_exists=True,
        )

        self.assertTrue(result.eligible)
        self.assertEqual(result.reasons, ())

    # The sprint requires an engineer report and an eligibility check
    def test_eligibility_requires_engineer_report_and_eligibility_check(
        self,
    ) -> None:
        for missing in ("hasEngineerReport", "eligibilityChecked"):
            with self.subTest(missing=missing):
                result = (
                    return_home_package_service
                    .check_return_home_package_eligibility(
                        {
                            **READY_REPORT,
                            missing: False,
                            "status": "REHABILITATION_COMPLETED",
                        },
                        budget_request_exists=True,
                    )
                )
                self.assertFalse(result.eligible)
                self.assertIn(
                    "An engineer report and an eligibility check are required",
                    result.reasons,
                )

    def test_damage_photos_are_not_required(self) -> None:
        result = return_home_package_service.check_return_home_package_eligibility(
            {
                **READY_REPORT,
                "hasDamagePhotos": False,
                "status": "REHABILITATION_COMPLETED",
            },
            budget_request_exists=True,
        )

        self.assertTrue(result.eligible)

    def test_pdf_generation_keeps_delay_and_rtl_support_without_writing_pdf(
        self,
    ) -> None:
        report = {
            "id": 1,
            "address": "רחוב הרצל 1",
            "apartmentCount": 8,
            "status": "REHABILITATION_COMPLETED",
        }
        with tempfile.TemporaryDirectory() as temporary_directory:
            package_directory = Path(temporary_directory) / "packages"
            with (
                patch.object(
                    return_home_package_pdf_service,
                    "PACKAGE_DIRECTORY",
                    package_directory,
                ),
                patch.object(
                    return_home_package_pdf_service,
                    "_find_hebrew_font",
                    return_value=Path(temporary_directory) / "font.ttf",
                ),
                patch.object(
                    return_home_package_pdf_service.pdfmetrics,
                    "registerFont",
                ),
                patch.object(return_home_package_pdf_service, "TTFont"),
                patch.object(return_home_package_pdf_service, "Paragraph"),
                patch.object(
                    return_home_package_pdf_service,
                    "SimpleDocTemplate",
                ) as document_class,
                patch.object(
                    return_home_package_pdf_service.time,
                    "sleep",
                ) as sleep,
                patch.object(
                    return_home_package_pdf_service,
                    "get_display",
                    wraps=return_home_package_pdf_service.get_display,
                ) as get_display,
            ):
                pdf_path = (
                    return_home_package_pdf_service.generate_return_home_package_pdf(
                        report
                    )
                )

            sleep.assert_called_once_with(1)
            self.assertTrue(
                pdf_path.name.startswith("return-home-package-")
            )
            document_class.return_value.build.assert_called_once()
            self.assertTrue(
                any(
                    "מדינת ישראל" in call.args[0]
                    for call in get_display.call_args_list
                )
            )
            self.assertTrue(
                all(
                    call.kwargs["base_dir"] == "R"
                    for call in get_display.call_args_list
                )
            )
            self.assertEqual(list(package_directory.glob("*.pdf")), [])


class ReturnHomePackageApiTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        root = Path(self.temporary_directory.name)
        self.previous_database_path = database.DATABASE_PATH
        database.DATABASE_PATH = root / "damage_reports.db"
        database.init_db()

        return_home_package_pdf_service.PACKAGE_DIRECTORY = root / "packages"
        static_route = next(
            route
            for route in app.routes
            if getattr(route, "name", None) == "return_home_packages"
        )
        static_route.app.directory = str(
            return_home_package_pdf_service.PACKAGE_DIRECTORY
        )
        static_route.app.all_directories = [
            str(return_home_package_pdf_service.PACKAGE_DIRECTORY)
        ]
        self.pdf_generation_patcher = patch.object(
            return_home_package_generation_service,
            "generate_return_home_package_pdf",
            side_effect=self.write_test_package_file,
        )
        self.pdf_generator = self.pdf_generation_patcher.start()
        self.notification_sender_patcher = patch.object(
            return_home_package_generation_service,
            "urlopen",
        )
        self.notification_sender = self.notification_sender_patcher.start()
        self.notification_log_path = root / "notifications.csv"
        self.notification_log_patcher = patch.object(
            mock_notification_service,
            "NOTIFICATION_LOG_PATH",
            self.notification_log_path,
        )
        self.notification_log_patcher.start()
        mock_notification_service.set_notification_mode("SUCCESS")
        self.pdf_generation_order: list[str] = []
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
        )

    async def asyncSetUp(self) -> None:
        await authenticate_test_client(self, self.client, database)

    def write_test_package_file(self, _report: dict) -> Path:
        self.pdf_generation_order.append("pdf")
        package_directory = return_home_package_pdf_service.PACKAGE_DIRECTORY
        package_directory.mkdir(parents=True, exist_ok=True)
        path = package_directory / (
            f"return-home-package-test-fixture-{_report['id']}.pdf"
        )
        path.write_bytes(b"test document fixture")
        return path

    async def asyncTearDown(self) -> None:
        await self.client.aclose()
        self.notification_log_patcher.stop()
        self.notification_sender_patcher.stop()
        self.pdf_generation_patcher.stop()
        database.DATABASE_PATH = self.previous_database_path
        self.temporary_directory.cleanup()

    async def create_building(
        self,
        *,
        has_damage_photos: bool = True,
        has_engineer_report: bool = True,
        eligibility_checked: bool = True,
        family_email: str = "family@example.com",
    ) -> int:
        response = await self.client.post(
            "/reports",
            json={
                "reporterName": "Test Reporter",
                "familyEmail": family_email,
                "address": "רחוב הרצל 1",
                "damageType": "Structural",
                "description": "Test report",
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
                "apartmentCount": 8,
            },
        )
        self.assertEqual(readiness_response.status_code, 200)
        return building_id

    async def test_family_email_is_created_returned_and_updated(self) -> None:
        building_id = await self.create_building(
            family_email="family@example.com",
        )
        report_before = await self.get_report_response(building_id)

        response = await self.client.patch(
            f"/reports/{building_id}/family-email",
            json={"familyEmail": "updated@example.org"},
        )

        self.assertEqual(response.status_code, 200)
        updated_report = response.json()
        self.assertEqual(updated_report["familyEmail"], "updated@example.org")
        self.assertEqual(updated_report["reporterName"], report_before["reporterName"])
        self.assertEqual(updated_report["address"], report_before["address"])
        self.assertEqual(updated_report["damageType"], report_before["damageType"])
        self.assertEqual(updated_report["description"], report_before["description"])

        list_response = await self.client.get("/reports")
        self.assertEqual(list_response.status_code, 200)
        listed_report = next(
            report
            for report in list_response.json()
            if report["id"] == building_id
        )
        self.assertEqual(listed_report["familyEmail"], "updated@example.org")

    async def test_duplicate_report_creation_returns_conflict(self) -> None:
        payload = {
            "reporterName": "Duplicate Reporter",
            "familyEmail": "duplicate@example.com",
            "address": "Duplicate Street 1",
            "damageType": "Structural",
            "description": "First report",
        }
        first_response = await self.client.post("/reports", json=payload)
        self.assertEqual(first_response.status_code, 200)

        duplicate_response = await self.client.post(
            "/reports",
            json={**payload, "description": "Different description"},
        )

        self.assertEqual(duplicate_response.status_code, 409)
        self.assertEqual(
            duplicate_response.json()["detail"],
            "A damage report with these details already exists",
        )

    async def test_family_email_validation_and_email_only_update_payload(
        self,
    ) -> None:
        invalid_create_response = await self.client.post(
            "/reports",
            json={
                "reporterName": "Invalid Email Reporter",
                "familyEmail": "not-an-email",
                "address": "Address",
                "damageType": "Structural",
                "description": "Test report",
            },
        )
        self.assertEqual(invalid_create_response.status_code, 422)

        building_id = await self.create_building()
        invalid_update_response = await self.client.patch(
            f"/reports/{building_id}/family-email",
            json={"familyEmail": "not-an-email"},
        )
        self.assertEqual(invalid_update_response.status_code, 422)

        extra_field_response = await self.client.patch(
            f"/reports/{building_id}/family-email",
            json={
                "familyEmail": "updated@example.org",
                "address": "Changed address",
            },
        )
        self.assertEqual(extra_field_response.status_code, 422)
        report = await self.get_report_response(building_id)
        self.assertEqual(report["familyEmail"], "family@example.com")
        self.assertEqual(report["address"], "רחוב הרצל 1")

    async def test_each_readiness_flag_can_be_set_from_false_to_true(self) -> None:
        building_id = await self.create_building(
            has_damage_photos=False,
            has_engineer_report=False,
            eligibility_checked=False,
        )

        for field_name in (
            "hasDamagePhotos",
            "hasEngineerReport",
            "eligibilityChecked",
        ):
            with self.subTest(field=field_name):
                response = await self.client.patch(
                    f"/reports/{building_id}/readiness",
                    json={field_name: True, "apartmentCount": 8},
                )
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.json()[field_name])

    async def test_explicit_true_for_already_true_readiness_flags_succeeds(
        self,
    ) -> None:
        building_id = await self.create_building()

        for field_name in (
            "hasDamagePhotos",
            "hasEngineerReport",
            "eligibilityChecked",
        ):
            with self.subTest(field=field_name):
                response = await self.client.patch(
                    f"/reports/{building_id}/readiness",
                    json={field_name: True, "apartmentCount": 8},
                )
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.json()[field_name])

    async def test_each_readiness_flag_can_be_unchecked(self) -> None:
        building_id = await self.create_building()

        for field_name in (
            "hasDamagePhotos",
            "hasEngineerReport",
            "eligibilityChecked",
        ):
            with self.subTest(field=field_name):
                before = await self.get_report_response(building_id)
                self.assertTrue(before["rehabilitationReady"])

                response = await self.client.patch(
                    f"/reports/{building_id}/readiness",
                    json={field_name: False, "apartmentCount": 8},
                )
                self.assertEqual(response.status_code, 200)

                report = await self.get_report_response(building_id)
                self.assertFalse(report[field_name])
                self.assertFalse(report["rehabilitationReady"])
                self.assertEqual(report["apartmentCount"], 8)

                restored = await self.client.patch(
                    f"/reports/{building_id}/readiness",
                    json={field_name: True, "apartmentCount": 8},
                )
                self.assertEqual(restored.status_code, 200)

    async def test_omitted_flags_are_preserved_while_other_fields_update(
        self,
    ) -> None:
        building_id = await self.create_building()

        response = await self.client.patch(
            f"/reports/{building_id}/readiness",
            json={"apartmentCount": 12, "hasSocialApproval": True},
        )

        self.assertEqual(response.status_code, 200)
        report = response.json()
        self.assertTrue(report["hasDamagePhotos"])
        self.assertTrue(report["hasEngineerReport"])
        self.assertTrue(report["eligibilityChecked"])
        self.assertEqual(report["apartmentCount"], 12)
        self.assertTrue(report["hasSocialApproval"])

    # WAITING_FOR_VALIDATION: forward only,
    # WAITING_FOR_VALIDATION -> NEW -> IN_REVIEW
    async def test_status_can_skip_forward_but_not_move_back(self) -> None:
        building_id = await self.create_building()

        async def move_to(status: str) -> httpx.Response:
            return await self.client.patch(
                f"/reports/{building_id}/status",
                json={"status": status},
            )

        skipped = await move_to("IN_REHABILITATION")
        self.assertEqual(skipped.status_code, 200)
        self.assertEqual(skipped.json()["status"], "IN_REHABILITATION")

        back = await move_to("IN_REVIEW")
        self.assertEqual(back.status_code, 409)

        completed = await move_to("REHABILITATION_COMPLETED")
        self.assertEqual(completed.status_code, 200)

    async def test_status_flow_is_waiting_for_validation_new_in_review(
        self,
    ) -> None:
        building_id = await self.create_building()
        created = await self.client.get(f"/reports/{building_id}")
        self.assertEqual(created.json()["status"], "WAITING_FOR_VALIDATION")

        async def move_to(status: str) -> httpx.Response:
            return await self.client.patch(
                f"/reports/{building_id}/status",
                json={"status": status},
            )

        validated = await move_to("NEW")
        self.assertEqual(validated.status_code, 200)
        self.assertEqual(validated.json()["status"], "NEW")

        in_review = await move_to("IN_REVIEW")
        self.assertEqual(in_review.status_code, 200)
        self.assertEqual(in_review.json()["status"], "IN_REVIEW")

        # Return-home package sprint: the rehabilitation statuses
        in_rehabilitation = await move_to("IN_REHABILITATION")
        self.assertEqual(in_rehabilitation.status_code, 200)
        self.assertEqual(in_rehabilitation.json()["status"], "IN_REHABILITATION")

        completed = await move_to("REHABILITATION_COMPLETED")
        self.assertEqual(completed.status_code, 200)
        self.assertEqual(
            completed.json()["status"], "REHABILITATION_COMPLETED"
        )

        for status in (
            "NEW", "IN_REVIEW", "IN_REHABILITATION", "REHABILITATION_COMPLETED"
        ):
            backwards_or_repeated = await move_to(status)
            self.assertEqual(backwards_or_repeated.status_code, 409, status)
            self.assertEqual(
                backwards_or_repeated.json()["detail"],
                "Status changes are forward only: WAITING_FOR_VALIDATION -> "
                "NEW -> IN_REVIEW -> IN_REHABILITATION -> "
                "REHABILITATION_COMPLETED",
            )

        back_to_waiting = await move_to("WAITING_FOR_VALIDATION")
        self.assertEqual(back_to_waiting.status_code, 409)
        self.assertEqual(
            back_to_waiting.json()["detail"],
            "Reports cannot be moved back to WAITING_FOR_VALIDATION",
        )

        saved = await self.client.get(f"/reports/{building_id}")
        self.assertEqual(saved.json()["status"], "REHABILITATION_COMPLETED")
        self.assertNotIn("rehabilitationStatus", saved.json())

        listed = await self.client.get("/reports")
        self.assertIn(
            (building_id, "REHABILITATION_COMPLETED"),
            [(report["id"], report["status"]) for report in listed.json()],
        )

    async def test_individual_report_package_url_is_relative(self) -> None:
        building_id = await self.create_building()
        filename = f"return-home-package-test-fixture-{building_id}.pdf"
        connection = database.get_connection()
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

        detail_response = await self.client.get(f"/reports/{building_id}")
        list_response = await self.client.get("/reports")
        package_path = str(
            app.url_path_for(
                "return_home_packages",
                path=filename,
            )
        )

        self.assertEqual(detail_response.status_code, 200)
        self.assertEqual(
            detail_response.json()["returnHomePackageUrl"],
            package_path,
        )
        self.assertEqual(list_response.status_code, 200)
        listed_report = next(
            report
            for report in list_response.json()
            if report["id"] == building_id
        )
        self.assertEqual(
            listed_report["returnHomePackageUrl"],
            f"http://testserver{package_path}",
        )

    async def complete_rehabilitation(self, building_id: int) -> None:
        # The rehabilitation statuses are part of the report status flow
        for status in (
            "NEW", "IN_REVIEW", "IN_REHABILITATION", "REHABILITATION_COMPLETED"
        ):
            response = await self.client.patch(
                f"/reports/{building_id}/status",
                json={"status": status},
            )
            self.assertEqual(response.status_code, 200, status)
        self.assertEqual(response.json()["status"], "REHABILITATION_COMPLETED")

    async def register_budget_request(self, building_id: int) -> None:
        response = await self.client.post(
            f"/buildings/{building_id}/budget-request"
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["buildingId"], building_id)

    def insert_budget_request_record(self, building_id: int) -> None:
        connection = database.get_connection()
        try:
            connection.execute(
                "INSERT INTO BudgetRequest (buildingId) VALUES (?)",
                (building_id,),
            )
            connection.commit()
        finally:
            connection.close()

    async def get_report_response(self, building_id: int) -> dict:
        response = await self.client.get(f"/reports/{building_id}")
        self.assertEqual(response.status_code, 200)
        return response.json()

    def get_package_filename(self, building_id: int) -> str | None:
        connection = database.get_connection()
        try:
            row = connection.execute(
                """
                SELECT returnHomePackageFilename
                FROM DamageReport
                WHERE id = ?
                """,
                (building_id,),
            ).fetchone()
            return row[0]
        finally:
            connection.close()

    async def get_package_eligibility(self, building_id: int) -> bool:
        report = await self.get_report_response(building_id)
        return report["returnHomePackageEligible"]

    async def assert_package_rejected(
        self,
        building_id: int,
        expected_reason: str,
    ) -> None:
        with patch.object(
            return_home_package_pdf_service.time,
            "sleep",
            wraps=return_home_package_pdf_service.time.sleep,
        ) as wait:
            response = await self.client.post(
                f"/buildings/{building_id}/return-home-package"
            )
        wait.assert_not_called()
        self.assertEqual(response.status_code, 409)
        self.assertIn(expected_reason, response.json()["detail"])

    async def test_missing_actual_budget_request_is_rejected(self) -> None:
        building_id = await self.create_building()
        await self.complete_rehabilitation(building_id)

        await self.assert_package_rejected(building_id, "actual budget request")

    async def test_in_progress_rehabilitation_is_rejected(self) -> None:
        building_id = await self.create_building()
        await self.register_budget_request(building_id)

        await self.assert_package_rejected(
            building_id,
            "Rehabilitation must be completed",
        )

    async def test_budget_request_rejects_unknown_building(self) -> None:
        response = await self.client.post(
            "/buildings/99999/budget-request"
        )

        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["detail"], "Building not found")

    async def test_budget_request_requires_each_readiness_flag(self) -> None:
        for index, missing_flag in enumerate(
            ("hasDamagePhotos", "hasEngineerReport", "eligibilityChecked")
        ):
            with self.subTest(missing_flag=missing_flag):
                create_response = await self.client.post(
                    "/reports",
                    json={
                        "reporterName": f"Budget Readiness {index}",
                        "familyEmail": f"budget-{index}@example.com",
                        "address": f"Budget Street {index}",
                        "damageType": "Structural",
                        "description": "Budget eligibility fixture",
                    },
                )
                self.assertEqual(create_response.status_code, 200)
                building_id = create_response.json()["id"]

                readiness = {
                    "hasDamagePhotos": True,
                    "hasEngineerReport": True,
                    "eligibilityChecked": True,
                    "apartmentCount": 8,
                }
                readiness[missing_flag] = False
                readiness_response = await self.client.patch(
                    f"/reports/{building_id}/readiness",
                    json=readiness,
                )
                self.assertEqual(readiness_response.status_code, 200)

                response = await self.client.post(
                    f"/buildings/{building_id}/budget-request"
                )

                self.assertEqual(response.status_code, 409)
                self.assertEqual(
                    response.json()["detail"],
                    "The building is not ready to open a budget request",
                )

    async def test_budget_request_allows_twenty_four_apartments_without_approval(
        self,
    ) -> None:
        building_id = await self.create_building()
        readiness_response = await self.client.patch(
            f"/reports/{building_id}/readiness",
            json={"apartmentCount": 24, "hasSocialApproval": False},
        )
        self.assertEqual(readiness_response.status_code, 200)

        response = await self.client.post(
            f"/buildings/{building_id}/budget-request"
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(
            set(response.json()),
            {"id", "buildingId", "createdAt"},
        )
        self.assertEqual(response.json()["buildingId"], building_id)

    async def test_budget_request_requires_social_approval_above_threshold(
        self,
    ) -> None:
        building_id = await self.create_building()
        readiness_response = await self.client.patch(
            f"/reports/{building_id}/readiness",
            json={"apartmentCount": 25, "hasSocialApproval": False},
        )
        self.assertEqual(readiness_response.status_code, 200)

        ineligible_response = await self.client.post(
            f"/buildings/{building_id}/budget-request"
        )
        self.assertEqual(ineligible_response.status_code, 409)
        self.assertEqual(
            ineligible_response.json()["detail"],
            "The building is not ready to open a budget request",
        )

        readiness_response = await self.client.patch(
            f"/reports/{building_id}/readiness",
            json={"apartmentCount": 25, "hasSocialApproval": True},
        )
        self.assertEqual(readiness_response.status_code, 200)

        created_response = await self.client.post(
            f"/buildings/{building_id}/budget-request"
        )
        self.assertEqual(created_response.status_code, 201)

        duplicate_response = await self.client.post(
            f"/buildings/{building_id}/budget-request"
        )
        self.assertEqual(duplicate_response.status_code, 409)
        self.assertEqual(
            duplicate_response.json()["detail"],
            "A budget request already exists for this building",
        )

        readiness_response = await self.client.patch(
            f"/reports/{building_id}/readiness",
            json={"apartmentCount": 25, "hasSocialApproval": False},
        )
        self.assertEqual(readiness_response.status_code, 200)
        ineligible_duplicate_response = await self.client.post(
            f"/buildings/{building_id}/budget-request"
        )
        self.assertEqual(ineligible_duplicate_response.status_code, 409)
        self.assertEqual(
            ineligible_duplicate_response.json()["detail"],
            "The building is not ready to open a budget request",
        )

    async def test_completed_eligible_building_returns_an_accessible_pdf_url(
        self,
    ) -> None:
        building_id = await self.create_building()
        await self.complete_rehabilitation(building_id)
        await self.register_budget_request(building_id)

        def record_notification(_request, timeout) -> MagicMock:
            self.assertEqual(timeout, 30)
            self.pdf_generation_order.append("notification")
            self.assertEqual(
                self.get_package_filename(building_id),
                f"return-home-package-test-fixture-{building_id}.pdf",
            )
            response = MagicMock()
            response.__enter__.return_value.read.return_value = (
                b'{"status":"SENT","messageId":"test-message"}'
            )
            return response

        self.notification_sender.side_effect = record_notification
        response = await self.client.post(
            f"/buildings/{building_id}/return-home-package"
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(set(response.json()), {"fileUrl"})
        self.pdf_generator.assert_called_once()
        self.notification_sender.assert_called_once()
        notification_request = self.notification_sender.call_args.args[0]
        self.assertEqual(
            notification_request.full_url,
            return_home_package_generation_service.NOTIFICATION_API_URL,
        )
        self.assertEqual(notification_request.method, "POST")
        notification = json.loads(notification_request.data.decode("utf-8"))
        self.assertEqual(notification["buildingId"], building_id)
        self.assertEqual(notification["idempotencyKey"], str(building_id))
        self.assertEqual(notification["email"], "family@example.com")
        self.assertEqual(
            notification["subject"],
            "אישור חזרה לבית רחוב הרצל 1",
        )
        self.assertEqual(
            notification["body"],
            "שלום,\n\n"
            "אנו שמחים לעדכן כי המבנה שלכם אושר לחזרה לבית.\n"
            "תיק האכלוס הוכן בהצלחה.\n\n"
            "בברכה,\n"
            "משרד הבינוי והשיכון",
        )
        self.assertEqual(
            self.pdf_generation_order,
            ["pdf", "notification"],
        )
        file_url = response.json()["fileUrl"]
        self.assertTrue(file_url.startswith("http"))
        filename = file_url.rsplit("/", 1)[-1]

        stored_filename = self.get_package_filename(building_id)
        self.assertEqual(stored_filename, filename)

        reports_response = await self.client.get("/reports")
        self.assertEqual(reports_response.status_code, 200)
        report = next(
            item
            for item in reports_response.json()
            if item["id"] == building_id
        )
        self.assertEqual(
            report["returnHomePackageUrl"],
            file_url,
        )

        pdf_response = await self.client.get(file_url)
        self.assertEqual(pdf_response.status_code, 200)
        self.assertEqual(
            pdf_response.headers["content-type"],
            "application/pdf",
        )
        self.assertEqual(pdf_response.content, b"test document fixture")

    async def test_failed_notification_retries_are_logged_but_pdf_is_returned(
        self,
    ) -> None:
        building_id = await self.create_building()
        await self.complete_rehabilitation(building_id)
        await self.register_budget_request(building_id)
        report = await self.get_report_response(building_id)
        mode_response = await self.client.put(
            "/notifications/mode",
            json={"mode": "ALWAYS_FAIL"},
        )
        self.assertEqual(mode_response.status_code, 200)

        loop = asyncio.get_running_loop()
        attempt_statuses: list[str] = []

        def send_notification_to_api(request, timeout) -> MagicMock:
            self.assertEqual(timeout, 30)
            self.assertEqual(request.method, "POST")
            api_response = asyncio.run_coroutine_threadsafe(
                self.client.post(
                    "/notifications/send",
                    json=json.loads(request.data.decode("utf-8")),
                ),
                loop,
            ).result(timeout=10)
            self.assertEqual(api_response.status_code, 200)
            attempt_statuses.append(api_response.json()["status"])
            response = MagicMock()
            response.__enter__.return_value.read.return_value = (
                api_response.content
            )
            return response

        self.notification_sender.side_effect = send_notification_to_api
        with self.assertLogs(
            "backend.app.services.return_home_package_generation_service",
            level="WARNING",
        ) as captured_logs:
            pdf_path = await asyncio.to_thread(
                return_home_package_generation_service.generate_and_save_return_home_package,
                report,
                True,
            )

        self.assertTrue(pdf_path.is_file())
        self.assertEqual(
            self.get_package_filename(building_id),
            pdf_path.name,
        )
        self.assertEqual(self.pdf_generator.call_count, 1)
        self.assertEqual(self.notification_sender.call_count, 3)
        self.assertEqual(attempt_statuses, ["FAILED", "FAILED", "FAILED"])
        self.assertIn(
            "Notification delivery failed after 3 attempts",
            "\n".join(captured_logs.output),
        )

        with self.notification_log_path.open(
            encoding="utf-8",
            newline="",
        ) as log_file:
            rows = list(csv.DictReader(log_file))
        self.assertEqual(len(rows), 3)
        self.assertEqual(
            [row["status"] for row in rows],
            ["FAILED", "FAILED", "FAILED"],
        )
        notifications_response = await self.client.get("/notifications")
        self.assertEqual(notifications_response.status_code, 200)
        self.assertEqual(
            [item["status"] for item in notifications_response.json()],
            ["FAILED", "FAILED", "FAILED"],
        )

    async def test_missing_family_email_skips_notification_and_returns_pdf(
        self,
    ) -> None:
        building_id = await self.create_building()
        connection = database.get_connection()
        try:
            connection.execute(
                "UPDATE DamageReport SET familyEmail = NULL WHERE id = ?",
                (building_id,),
            )
            connection.commit()
        finally:
            connection.close()

        await self.complete_rehabilitation(building_id)
        await self.register_budget_request(building_id)

        response = await self.client.post(
            f"/buildings/{building_id}/return-home-package"
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(set(response.json()), {"fileUrl"})
        self.pdf_generator.assert_called_once()
        self.notification_sender.assert_not_called()

    async def test_reports_without_generated_packages_return_null_url(
        self,
    ) -> None:
        building_id = await self.create_building()

        response = await self.client.get("/reports")

        self.assertEqual(response.status_code, 200)
        report = next(
            item for item in response.json() if item["id"] == building_id
        )
        self.assertIsNone(report["returnHomePackageUrl"])

    async def test_pdf_generation_failure_does_not_persist_filename(
        self,
    ) -> None:
        building_id = await self.create_building()
        await self.complete_rehabilitation(building_id)
        await self.register_budget_request(building_id)

        with patch(
            (
                "backend.app.services.return_home_package_generation_service."
                "generate_return_home_package_pdf"
            ),
            side_effect=OSError("PDF generation failed"),
        ):
            with self.assertRaisesRegex(OSError, "PDF generation failed"):
                await self.client.post(
                    f"/buildings/{building_id}/return-home-package"
                )

        self.notification_sender.assert_not_called()
        stored_filename = self.get_package_filename(building_id)
        self.assertIsNone(stored_filename)

    async def test_filename_persistence_failure_returns_server_error(
        self,
    ) -> None:
        building_id = await self.create_building()
        await self.complete_rehabilitation(building_id)
        await self.register_budget_request(building_id)
        connection = database.get_connection()
        try:
            connection.execute(
                """
                CREATE TRIGGER reject_package_filename
                BEFORE UPDATE OF returnHomePackageFilename ON DamageReport
                BEGIN
                    SELECT RAISE(FAIL, 'persistence rejected');
                END
                """
            )
        finally:
            connection.close()

        response = await self.client.post(
            f"/buildings/{building_id}/return-home-package"
        )

        self.assertEqual(response.status_code, 500)
        self.assertIn("filename could not be saved", response.json()["detail"])
        stored_filename = self.get_package_filename(building_id)
        self.assertIsNone(stored_filename)

    async def test_report_responses_include_true_for_eligible_building(self) -> None:
        building_id = await self.create_building()
        await self.complete_rehabilitation(building_id)
        await self.register_budget_request(building_id)

        detail_report = await self.get_report_response(building_id)
        self.assertTrue(detail_report["returnHomePackageEligible"])
        self.assertTrue(detail_report["budgetRequestExists"])

        reports_response = await self.client.get("/reports")
        self.assertEqual(reports_response.status_code, 200)
        report = next(
            item
            for item in reports_response.json()
            if item["id"] == building_id
        )
        self.assertTrue(report["returnHomePackageEligible"])
        self.assertTrue(report["budgetRequestExists"])

    async def test_budget_request_exists_is_false_in_report_responses_without_one(
        self,
    ) -> None:
        building_id = await self.create_building()

        detail_report = await self.get_report_response(building_id)
        self.assertFalse(detail_report["budgetRequestExists"])

        reports_response = await self.client.get("/reports")
        self.assertEqual(reports_response.status_code, 200)
        report = next(
            item
            for item in reports_response.json()
            if item["id"] == building_id
        )
        self.assertFalse(report["budgetRequestExists"])

    async def test_report_response_is_false_without_engineer_report(self) -> None:
        building_id = await self.create_building(has_engineer_report=False)
        await self.complete_rehabilitation(building_id)
        self.insert_budget_request_record(building_id)

        self.assertFalse(await self.get_package_eligibility(building_id))

    async def test_report_response_is_false_without_eligibility_check(self) -> None:
        building_id = await self.create_building(eligibility_checked=False)
        await self.complete_rehabilitation(building_id)
        self.insert_budget_request_record(building_id)

        self.assertFalse(await self.get_package_eligibility(building_id))

    async def test_report_response_is_false_without_budget_request(self) -> None:
        building_id = await self.create_building()
        await self.complete_rehabilitation(building_id)

        self.assertFalse(await self.get_package_eligibility(building_id))

    async def test_report_response_is_false_while_rehabilitation_in_progress(
        self,
    ) -> None:
        building_id = await self.create_building()
        self.insert_budget_request_record(building_id)

        self.assertFalse(await self.get_package_eligibility(building_id))

    def test_migration_preserves_reports_and_package_filename(self) -> None:
        legacy_path = Path(self.temporary_directory.name) / "legacy.db"
        connection = sqlite3.connect(legacy_path)
        try:
            connection.execute(
                """
                CREATE TABLE DamageReport (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    reporterName TEXT NOT NULL,
                    address TEXT NOT NULL,
                    damageType TEXT NOT NULL,
                    description TEXT NOT NULL,
                    status TEXT NOT NULL CHECK (
                        status IN ('NEW', 'IN_REVIEW')
                    ),
                    hasDamagePhotos INTEGER NOT NULL DEFAULT 0,
                    hasEngineerReport INTEGER NOT NULL DEFAULT 0,
                    eligibilityChecked INTEGER NOT NULL DEFAULT 0,
                    apartmentCount INTEGER NOT NULL DEFAULT 0,
                    hasSocialApproval INTEGER NOT NULL DEFAULT 0,
                    returnHomePackageFilename TEXT
                )
                """
            )
            connection.execute(
                """
                INSERT INTO DamageReport (
                    id, reporterName, address, damageType, description, status,
                    returnHomePackageFilename
                ) VALUES (
                    73, 'Reporter', 'Address', 'Structural', 'Details', 'NEW',
                    'return-home-package-existing.pdf'
                )
                """
            )
            connection.commit()
        finally:
            connection.close()

        database.DATABASE_PATH = legacy_path
        database.init_db()
        connection = sqlite3.connect(legacy_path)
        try:
            row = connection.execute(
                """
                SELECT id, reporterName, address, status,
                       returnHomePackageFilename, familyEmail
                FROM DamageReport
                WHERE id = 73
                """
            ).fetchone()
        finally:
            connection.close()

        self.assertEqual(
            row,
            (
                73,
                "Reporter",
                "Address",
                "NEW",
                "return-home-package-existing.pdf",
                None,
            ),
        )

    def test_migration_moves_completed_rehabilitation_into_status(self) -> None:
        legacy_path = Path(self.temporary_directory.name) / "legacy_rehab.db"
        connection = sqlite3.connect(legacy_path)
        try:
            connection.execute(
                """
                CREATE TABLE DamageReport (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    reporterName TEXT NOT NULL,
                    address TEXT NOT NULL,
                    damageType TEXT NOT NULL,
                    description TEXT NOT NULL,
                    status TEXT NOT NULL CHECK (
                        status IN (
                            'WAITING_FOR_VALIDATION', 'NEW', 'IN_REVIEW'
                        )
                    ),
                    rehabilitationStatus TEXT NOT NULL DEFAULT 'IN_PROGRESS'
                        CHECK (
                            rehabilitationStatus IN (
                                'IN_PROGRESS', 'COMPLETED'
                            )
                        )
                )
                """
            )
            connection.executemany(
                """
                INSERT INTO DamageReport (
                    id, reporterName, address, damageType, description,
                    status, rehabilitationStatus
                )
                VALUES (?, 'Reporter', 'Address', 'Structural', 'Details', ?, ?)
                """,
                [(1, "NEW", "COMPLETED"), (2, "IN_REVIEW", "IN_PROGRESS")],
            )
            connection.commit()
        finally:
            connection.close()

        database.DATABASE_PATH = legacy_path
        database.init_db()
        connection = sqlite3.connect(legacy_path)
        try:
            rows = connection.execute(
                "SELECT id, status FROM DamageReport ORDER BY id"
            ).fetchall()
            columns = {
                column[1]
                for column in connection.execute(
                    "PRAGMA table_info(DamageReport)"
                )
            }
        finally:
            connection.close()

        self.assertEqual(rows, [(1, "REHABILITATION_COMPLETED"), (2, "IN_REVIEW")])
        self.assertNotIn("rehabilitationStatus", columns)

    def test_existing_database_adds_nullable_family_email_without_rebuilding(
        self,
    ) -> None:
        legacy_path = Path(self.temporary_directory.name) / "pre_email.db"
        connection = sqlite3.connect(legacy_path)
        try:
            connection.execute(
                """
                CREATE TABLE DamageReport (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    reporterName TEXT NOT NULL,
                    address TEXT NOT NULL,
                    damageType TEXT NOT NULL,
                    description TEXT NOT NULL,
                    status TEXT NOT NULL CHECK (
                        status IN (
                            'WAITING_FOR_VALIDATION', 'NEW', 'IN_REVIEW',
                            'IN_REHABILITATION', 'REHABILITATION_COMPLETED'
                        )
                    ),
                    hasDamagePhotos INTEGER NOT NULL DEFAULT 0,
                    hasEngineerReport INTEGER NOT NULL DEFAULT 0,
                    eligibilityChecked INTEGER NOT NULL DEFAULT 0,
                    apartmentCount INTEGER NOT NULL DEFAULT 0,
                    hasSocialApproval INTEGER NOT NULL DEFAULT 0,
                    returnHomePackageFilename TEXT
                )
                """
            )
            connection.execute(
                """
                INSERT INTO DamageReport (
                    id, reporterName, address, damageType, description, status
                )
                VALUES (81, 'Reporter', 'Address', 'Structural', 'Details', 'NEW')
                """
            )
            connection.commit()
        finally:
            connection.close()

        database.DATABASE_PATH = legacy_path
        database.init_db()
        connection = sqlite3.connect(legacy_path)
        try:
            row = connection.execute(
                """
                SELECT id, reporterName, address, familyEmail
                FROM DamageReport
                WHERE id = 81
                """
            ).fetchone()
        finally:
            connection.close()

        self.assertEqual(row, (81, "Reporter", "Address", None))

    def test_table_rebuild_preserves_existing_family_email(self) -> None:
        legacy_path = Path(self.temporary_directory.name) / "family_email.db"
        connection = sqlite3.connect(legacy_path)
        try:
            connection.execute(
                """
                CREATE TABLE DamageReport (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    reporterName TEXT NOT NULL,
                    familyEmail TEXT,
                    address TEXT NOT NULL,
                    damageType TEXT NOT NULL,
                    description TEXT NOT NULL,
                    status TEXT NOT NULL CHECK (status IN ('NEW', 'IN_REVIEW'))
                )
                """
            )
            connection.execute(
                """
                INSERT INTO DamageReport (
                    id, reporterName, familyEmail, address, damageType,
                    description, status
                )
                VALUES (
                    82, 'Reporter', 'family@example.com', 'Address',
                    'Structural', 'Details', 'NEW'
                )
                """
            )
            connection.commit()
        finally:
            connection.close()

        database.DATABASE_PATH = legacy_path
        database.init_db()
        connection = sqlite3.connect(legacy_path)
        try:
            row = connection.execute(
                "SELECT id, familyEmail FROM DamageReport WHERE id = 82"
            ).fetchone()
        finally:
            connection.close()

        self.assertEqual(row, (82, "family@example.com"))


if __name__ == "__main__":
    unittest.main()
