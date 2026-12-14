import json
import tempfile
import unittest
import uuid
from pathlib import Path
from urllib.error import URLError
from unittest.mock import MagicMock, patch

from backend.app import database
from backend.app.services import (
    return_home_package_generation_service,
    return_home_package_job_service,
    return_home_package_pdf_service,
)


def notification_response(status: str) -> MagicMock:
    response = MagicMock()
    response.__enter__.return_value.read.return_value = json.dumps(
        {"status": status, "messageId": f"test-{status.lower()}"}
    ).encode("utf-8")
    return response


class ReturnHomePackageJobServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary_directory.name)
        self.previous_database_path = database.DATABASE_PATH
        self.previous_package_directory = (
            return_home_package_pdf_service.PACKAGE_DIRECTORY
        )
        database.DATABASE_PATH = self.root / "test_database.db"
        return_home_package_pdf_service.PACKAGE_DIRECTORY = (
            self.root / "packages"
        )
        database.init_db()

    def tearDown(self) -> None:
        database.DATABASE_PATH = self.previous_database_path
        return_home_package_pdf_service.PACKAGE_DIRECTORY = (
            self.previous_package_directory
        )
        self.temporary_directory.cleanup()

    def create_building(
        self,
        *,
        status: str = "REHABILITATION_COMPLETED",
        budget_request_exists: bool = True,
        family_email: str | None = None,
    ) -> int:
        connection = database.get_connection()
        try:
            cursor = connection.execute(
                """
                INSERT INTO DamageReport (
                    reporterName, familyEmail, address, damageType, description,
                    status, hasEngineerReport, eligibilityChecked
                )
                VALUES (?, ?, ?, ?, ?, ?, 1, 1)
                """,
                (
                    f"Reporter {uuid.uuid4().hex}",
                    family_email,
                    "Test Address",
                    "Structural",
                    "Test",
                    status,
                ),
            )
            building_id = int(cursor.lastrowid)
            if budget_request_exists:
                connection.execute(
                    "INSERT INTO BudgetRequest (buildingId) VALUES (?)",
                    (building_id,),
                )
            connection.commit()
            return building_id
        finally:
            connection.close()

    def create_job(self, building_ids: list[int]) -> str:
        job_id = uuid.uuid4().hex
        connection = database.get_connection()
        try:
            connection.execute(
                """
                INSERT INTO ReturnHomePackageJob (
                    id, status, total, processed, succeeded, failed, skipped
                )
                VALUES (?, 'PENDING', ?, 0, 0, 0, 0)
                """,
                (job_id, len(building_ids)),
            )
            connection.executemany(
                """
                INSERT INTO ReturnHomePackageJobResult (jobId, buildingId)
                VALUES (?, ?)
                """,
                [(job_id, building_id) for building_id in building_ids],
            )
            connection.commit()
            return job_id
        finally:
            connection.close()

    def read_job_and_results(
        self,
        job_id: str,
    ) -> tuple[tuple, list[tuple]]:
        connection = database.get_connection()
        try:
            job = connection.execute(
                """
                SELECT id, status, total, processed, succeeded, failed, skipped,
                       failureReason
                FROM ReturnHomePackageJob
                WHERE id = ?
                """,
                (job_id,),
            ).fetchone()
            results = connection.execute(
                """
                SELECT buildingId, outcome, failureReason, generatedFilename
                FROM ReturnHomePackageJobResult
                WHERE jobId = ?
                ORDER BY rowid
                """,
                (job_id,),
            ).fetchall()
            return job, results
        finally:
            connection.close()

    def fake_pdf_path(self, report: dict[str, object]) -> Path:
        return self.root / "packages" / f"return-home-package-{report['id']}.pdf"

    def test_successful_generation_records_filenames_and_final_counts(
        self,
    ) -> None:
        created_building_ids = [self.create_building(), self.create_building()]
        building_ids = list(reversed(created_building_ids))
        job_id = self.create_job(building_ids)

        with (
            patch.object(
                return_home_package_generation_service,
                "generate_return_home_package_pdf",
                side_effect=self.fake_pdf_path,
            ) as pdf_generator,
            patch.object(
                return_home_package_generation_service,
                "urlopen",
            ) as notification_sender,
        ):
            return_home_package_job_service.process_return_home_package_job(
                job_id
            )

        notification_sender.assert_not_called()
        job, results = self.read_job_and_results(job_id)
        self.assertEqual(
            job,
            (job_id, "COMPLETED", 2, 2, 2, 0, 0, None),
        )
        self.assertEqual(
            results,
            [
                (
                    building_id,
                    "SUCCEEDED",
                    None,
                    f"return-home-package-{building_id}.pdf",
                )
                for building_id in building_ids
            ],
        )
        self.assertEqual(
            [call.args[0]["id"] for call in pdf_generator.call_args_list],
            building_ids,
        )
        self.assertFalse((self.root / "packages").exists())

    def test_individual_failure_does_not_stop_later_buildings(self) -> None:
        building_ids = [
            self.create_building(),
            self.create_building(family_email="family@example.com"),
            self.create_building(),
        ]
        job_id = self.create_job(building_ids)

        def generate_pdf(report: dict[str, object]) -> Path:
            if report["id"] == building_ids[1]:
                raise OSError("PDF generation failed")
            return self.fake_pdf_path(report)

        with (
            patch.object(
                return_home_package_generation_service,
                "generate_return_home_package_pdf",
                side_effect=generate_pdf,
            ) as pdf_generator,
            patch.object(
                return_home_package_generation_service,
                "urlopen",
            ) as notification_sender,
        ):
            notification_sender.return_value = notification_response("SENT")
            return_home_package_job_service.process_return_home_package_job(
                job_id
            )

        notification_sender.assert_not_called()
        job, results = self.read_job_and_results(job_id)
        self.assertEqual(
            job,
            (job_id, "COMPLETED", 3, 3, 2, 1, 0, None),
        )
        self.assertEqual(
            [result[1] for result in results],
            ["SUCCEEDED", "FAILED", "SUCCEEDED"],
        )
        self.assertEqual(results[1][2], "PDF generation failed")
        self.assertEqual(
            [call.args[0]["id"] for call in pdf_generator.call_args_list],
            building_ids,
        )

    def test_ineligible_building_is_failed_and_later_building_is_processed(
        self,
    ) -> None:
        ineligible_building_id = self.create_building(
            status="IN_REHABILITATION",
        )
        eligible_building_id = self.create_building()
        job_id = self.create_job(
            [ineligible_building_id, eligible_building_id]
        )

        with patch.object(
            return_home_package_generation_service,
            "generate_return_home_package_pdf",
            side_effect=self.fake_pdf_path,
        ) as pdf_generator:
            return_home_package_job_service.process_return_home_package_job(
                job_id
            )

        job, results = self.read_job_and_results(job_id)
        self.assertEqual(
            job,
            (job_id, "COMPLETED", 2, 2, 1, 1, 0, None),
        )
        self.assertEqual(
            [result[1] for result in results],
            ["FAILED", "SUCCEEDED"],
        )
        self.assertEqual(results[0][2], "Rehabilitation must be completed")
        self.assertIsNone(results[0][3])
        self.assertEqual(pdf_generator.call_count, 1)
        self.assertEqual(
            pdf_generator.call_args.args[0]["id"],
            eligible_building_id,
        )

    def test_bulk_generation_sends_one_notification_after_pdf_is_saved(
        self,
    ) -> None:
        building_id = self.create_building(family_email="family@example.com")
        job_id = self.create_job([building_id])

        with (
            patch.object(
                return_home_package_generation_service,
                "generate_return_home_package_pdf",
                side_effect=self.fake_pdf_path,
            ),
            patch.object(
                return_home_package_generation_service,
                "urlopen",
            ) as notification_sender,
        ):
            notification_sender.return_value = notification_response("SENT")
            return_home_package_job_service.process_return_home_package_job(
                job_id
            )

        notification_sender.assert_called_once()
        notification_request = notification_sender.call_args.args[0]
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
            "אישור חזרה לבית Test Address",
        )
        self.assertEqual(
            notification["body"],
            (
                "שלום,\n\n"
                "אנו שמחים לעדכן כי המבנה שלכם אושר לחזרה לבית.\n"
                "תיק האכלוס הוכן בהצלחה.\n\n"
                "בברכה,\n"
                "משרד הבינוי והשיכון"
            ),
        )
        connection = database.get_connection()
        try:
            filename = connection.execute(
                """
                SELECT returnHomePackageFilename
                FROM DamageReport
                WHERE id = ?
                """,
                (building_id,),
            ).fetchone()[0]
        finally:
            connection.close()
        self.assertEqual(
            filename,
            f"return-home-package-{building_id}.pdf",
        )
        job, results = self.read_job_and_results(job_id)
        self.assertEqual(
            job,
            (job_id, "COMPLETED", 1, 1, 1, 0, 0, None),
        )
        self.assertEqual(
            results,
            [
                (
                    building_id,
                    "SUCCEEDED",
                    None,
                    f"return-home-package-{building_id}.pdf",
                )
            ],
        )

    def test_fail_first_notification_attempt_retries_once_and_succeeds(
        self,
    ) -> None:
        building_id = self.create_building(family_email="family@example.com")
        job_id = self.create_job([building_id])

        with (
            patch.object(
                return_home_package_generation_service,
                "generate_return_home_package_pdf",
                side_effect=self.fake_pdf_path,
            ),
            patch.object(
                return_home_package_generation_service,
                "urlopen",
                side_effect=[
                    notification_response("FAILED"),
                    notification_response("SENT"),
                ],
            ) as notification_sender,
        ):
            return_home_package_job_service.process_return_home_package_job(
                job_id
            )

        self.assertEqual(notification_sender.call_count, 2)
        self.assertNotEqual(
            notification_sender.call_args_list[0].args[0],
            notification_sender.call_args_list[1].args[0],
        )
        job, results = self.read_job_and_results(job_id)
        self.assertEqual(job[1:7], ("COMPLETED", 1, 1, 1, 0, 0))
        self.assertEqual(results[0][1], "SUCCEEDED")

    def test_temporary_notification_connection_error_is_retried(
        self,
    ) -> None:
        building_id = self.create_building(family_email="family@example.com")
        job_id = self.create_job([building_id])

        with (
            patch.object(
                return_home_package_generation_service,
                "generate_return_home_package_pdf",
                side_effect=self.fake_pdf_path,
            ),
            patch.object(
                return_home_package_generation_service,
                "urlopen",
                side_effect=[
                    URLError("temporarily unavailable"),
                    notification_response("ALREADY_SENT"),
                ],
            ) as notification_sender,
        ):
            return_home_package_job_service.process_return_home_package_job(
                job_id
            )

        self.assertEqual(notification_sender.call_count, 2)
        first_request = notification_sender.call_args_list[0].args[0]
        retry_request = notification_sender.call_args_list[1].args[0]
        self.assertEqual(first_request.data, retry_request.data)
        notification = json.loads(retry_request.data.decode("utf-8"))
        self.assertEqual(
            notification["idempotencyKey"],
            str(building_id),
        )
        _, results = self.read_job_and_results(job_id)
        self.assertEqual(results[0][1], "SUCCEEDED")

    def test_always_failed_notification_stops_after_three_attempts(
        self,
    ) -> None:
        building_id = self.create_building(family_email="family@example.com")
        job_id = self.create_job([building_id])

        with (
            patch.object(
                return_home_package_generation_service,
                "generate_return_home_package_pdf",
                side_effect=self.fake_pdf_path,
            ),
            patch.object(
                return_home_package_generation_service,
                "urlopen",
                side_effect=[
                    notification_response("FAILED"),
                    notification_response("FAILED"),
                    notification_response("FAILED"),
                ],
            ) as notification_sender,
        ):
            return_home_package_job_service.process_return_home_package_job(
                job_id
            )

        self.assertEqual(notification_sender.call_count, 3)
        job, results = self.read_job_and_results(job_id)
        self.assertEqual(job[1:7], ("COMPLETED", 1, 1, 1, 0, 0))
        self.assertEqual(
            results[0],
            (
                building_id,
                "SUCCEEDED",
                None,
                f"return-home-package-{building_id}.pdf",
            ),
        )

    def test_job_level_failure_marks_job_failed(self) -> None:
        building_id = self.create_building()
        job_id = self.create_job([building_id])

        with patch.object(
            return_home_package_job_service,
            "_start_job",
            side_effect=RuntimeError("Could not load job results"),
        ):
            with self.assertRaisesRegex(
                RuntimeError,
                "Could not load job results",
            ):
                return_home_package_job_service.process_return_home_package_job(
                    job_id
                )

        job, _ = self.read_job_and_results(job_id)
        self.assertEqual(job[1:7], ("FAILED", 1, 0, 0, 0, 0))
        self.assertEqual(job[7], "Could not load job results")


if __name__ == "__main__":
    unittest.main()
