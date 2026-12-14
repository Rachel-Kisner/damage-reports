# PROCESS LOGS - NEW FILE: technical log of the occupancy-package process.
import json
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import MagicMock, patch

from backend.app import database
from backend.app.domains.settlement_processes import (
    service as settlement_processes_service,
)
from backend.app.services import (
    process_log_service,
    return_home_package_generation_service,
    return_home_package_job_service,
    return_home_package_pdf_service,
)

FAMILY_EMAIL = "family-secret@example.com"


def notification_response(status: str) -> MagicMock:
    response = MagicMock()
    response.__enter__.return_value.read.return_value = json.dumps(
        {"status": status, "messageId": f"test-{status.lower()}"}
    ).encode("utf-8")
    return response


class ProcessLogTests(unittest.TestCase):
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

    # ----------------------------------------------------------------- helpers
    def create_building(self, *, eligible: bool = True) -> int:
        connection = database.get_connection()
        try:
            cursor = connection.execute(
                """
                INSERT INTO DamageReport (
                    reporterName, familyEmail, address, damageType,
                    description, status,
                    hasEngineerReport, eligibilityChecked
                )
                VALUES (?, ?, 'Street 1, צפת', 'Structural', 'Test', ?, 1, 1)
                """,
                (
                    f"Reporter {uuid.uuid4().hex}",
                    FAMILY_EMAIL,
                    "REHABILITATION_COMPLETED" if eligible else "IN_REHABILITATION",
                ),
            )
            building_id = int(cursor.lastrowid)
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
                "INSERT INTO ReturnHomePackageJob "
                "(id, status, total, processed, succeeded, failed, skipped) "
                "VALUES (?, 'PENDING', ?, 0, 0, 0, 0)",
                (job_id, len(building_ids)),
            )
            connection.executemany(
                "INSERT INTO ReturnHomePackageJobResult (jobId, buildingId) "
                "VALUES (?, ?)",
                [(job_id, building_id) for building_id in building_ids],
            )
            connection.commit()
            return job_id
        finally:
            connection.close()

    def create_process(self, settlement_name: str) -> int:
        connection = database.get_connection()
        try:
            user_id = connection.execute(
                "INSERT INTO User (fullName, username, passwordHash) "
                "VALUES ('Log Test User', ?, 'not-a-real-hash')",
                (uuid.uuid4().hex,),
            ).lastrowid
            connection.commit()
        finally:
            connection.close()
        user = MagicMock(id=user_id)
        return settlement_processes_service.start_process(
            settlement_name, user
        )

    def fake_pdf_path(self, report: dict[str, object]) -> Path:
        return self.root / "packages" / f"package-{report['id']}.pdf"

    def run_job(self, job_id: str, notification_side_effect: list) -> None:
        with (
            patch.object(
                return_home_package_generation_service,
                "generate_return_home_package_pdf",
                side_effect=self.fake_pdf_path,
            ),
            patch.object(
                return_home_package_generation_service,
                "urlopen",
                side_effect=notification_side_effect,
            ),
        ):
            return_home_package_job_service.process_return_home_package_job(
                job_id
            )

    def log_lines(self) -> list[str]:
        path = process_log_service.log_file_path()
        self.assertEqual(path, self.root / "logs" / "occupancy-packages.log")
        return path.read_text(encoding="utf-8").splitlines()

    def parsed(self) -> list[tuple[str, str, dict[str, str]]]:
        records = []
        for line in self.log_lines():
            timestamp, level, event, *fields = line.split(" | ")
            self.assertRegex(timestamp, r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}")
            records.append(
                (
                    level,
                    event,
                    dict(field.split("=", 1) for field in fields),
                )
            )
        return records

    # ------------------------------------------------------------------- tests
    def test_settlement_run_logs_every_step_with_retry(self) -> None:
        building_id = self.create_building()
        job_id = self.create_job([building_id])
        process_id = self.create_process("צפת")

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
            ),
        ):
            settlement_processes_service.run_job_for_settlement_process(
                job_id, process_id
            )

        building = str(building_id)
        self.assertEqual(
            [(level, event) for level, event, _ in self.parsed()],
            [
                ("INFO", "PROCESS_STARTED"),
                ("INFO", "ELIGIBLE_BUILDINGS_FOUND"),
                ("INFO", "BUILDING_STARTED"),
                ("INFO", "PDF_GENERATION_STARTED"),
                ("INFO", "PDF_GENERATION_FINISHED"),
                ("INFO", "NOTIFICATION_SENDING_STARTED"),
                ("WARN", "NOTIFICATION_ATTEMPT_FAILED"),
                ("INFO", "NOTIFICATION_RETRY_STARTED"),
                ("INFO", "NOTIFICATION_SENT"),
                ("INFO", "BUILDING_FINISHED"),
                ("INFO", "PROCESS_COMPLETED"),
            ],
        )
        records = self.parsed()
        for _, _, fields in records:
            self.assertEqual(fields["settlement"], "צפת")
        self.assertEqual(records[1][2]["eligibleBuildings"], "1")
        for _, _, fields in records[2:10]:
            self.assertEqual(fields["buildingId"], building)
        self.assertEqual(records[6][2]["attempt"], "1")
        self.assertIn("error", records[6][2])
        self.assertEqual(records[7][2]["attempt"], "2")
        self.assertEqual(records[8][2]["attempt"], "2")

        # Settlement process behaviour is unchanged.
        connection = database.get_connection()
        try:
            status = connection.execute(
                "SELECT status FROM SettlementProcess WHERE id = ?",
                (process_id,),
            ).fetchone()[0]
        finally:
            connection.close()
        self.assertEqual(status, "COMPLETED")

    def test_bulk_run_is_logged_without_settlement(self) -> None:
        building_id = self.create_building()
        job_id = self.create_job([building_id])

        self.run_job(job_id, [notification_response("SENT")])

        records = self.parsed()
        self.assertEqual(records[0][1], "PROCESS_STARTED")
        self.assertEqual(records[-1][1], "PROCESS_COMPLETED")
        for _, _, fields in records:
            self.assertNotIn("settlement", fields)

    def test_final_notification_failure_is_error(self) -> None:
        job_id = self.create_job([self.create_building()])

        self.run_job(job_id, [notification_response("FAILED")] * 3)

        failures = [
            (level, fields["attempt"])
            for level, event, fields in self.parsed()
            if event == "NOTIFICATION_ATTEMPT_FAILED"
        ]
        self.assertEqual(
            failures, [("WARN", "1"), ("WARN", "2"), ("ERROR", "3")]
        )
        retries = [
            fields["attempt"]
            for _, event, fields in self.parsed()
            if event == "NOTIFICATION_RETRY_STARTED"
        ]
        self.assertEqual(retries, ["2", "3"])

    def test_ineligible_building_finishes_with_warning(self) -> None:
        building_id = self.create_building(eligible=False)
        job_id = self.create_job([building_id])

        self.run_job(job_id, [])

        finished = [
            (level, fields)
            for level, event, fields in self.parsed()
            if event == "BUILDING_FINISHED"
        ]
        self.assertEqual(len(finished), 1)
        self.assertEqual(finished[0][0], "WARN")
        self.assertEqual(finished[0][1]["buildingId"], str(building_id))
        self.assertTrue(finished[0][1]["error"])

    def test_unhandled_process_failure_is_error(self) -> None:
        job_id = self.create_job([self.create_building()])

        with patch.object(
            return_home_package_job_service,
            "_start_job",
            side_effect=RuntimeError("Could not load job results"),
        ):
            with self.assertRaises(RuntimeError):
                return_home_package_job_service.process_return_home_package_job(
                    job_id
                )

        self.assertEqual(
            self.parsed(),
            [
                (
                    "ERROR",
                    "PROCESS_FAILED",
                    {"error": "Could not load job results"},
                )
            ],
        )

    # ---------------------------------------------------- correlation ID
    def correlation_id_of(self, process_id: int) -> str:
        connection = database.get_connection()
        try:
            return connection.execute(
                "SELECT correlationId FROM SettlementProcess WHERE id = ?",
                (process_id,),
            ).fetchone()[0]
        finally:
            connection.close()

    def run_settlement(
        self, settlement_name: str, notification_side_effect: list
    ) -> int:
        job_id = self.create_job([self.create_building()])
        process_id = self.create_process(settlement_name)
        with (
            patch.object(
                return_home_package_generation_service,
                "generate_return_home_package_pdf",
                side_effect=self.fake_pdf_path,
            ),
            patch.object(
                return_home_package_generation_service,
                "urlopen",
                side_effect=notification_side_effect,
            ),
        ):
            settlement_processes_service.run_job_for_settlement_process(
                job_id, process_id
            )
        return process_id

    def test_every_record_of_a_process_has_its_correlation_id(self) -> None:
        process_id = self.run_settlement(
            "צפת",
            [notification_response("FAILED"), notification_response("SENT")],
        )

        correlation_id = self.correlation_id_of(process_id)
        self.assertRegex(correlation_id, r"^[0-9a-f]{32}$")
        records = self.parsed()
        events = {event for _, event, _ in records}
        # PDF, notification, retry and completion are all included.
        self.assertTrue(
            {
                "PDF_GENERATION_STARTED",
                "PDF_GENERATION_FINISHED",
                "NOTIFICATION_SENDING_STARTED",
                "NOTIFICATION_ATTEMPT_FAILED",
                "NOTIFICATION_RETRY_STARTED",
                "NOTIFICATION_SENT",
                "PROCESS_COMPLETED",
            }
            <= events
        )
        for _, _, fields in records:
            self.assertEqual(fields["correlationId"], correlation_id)
        # The existing line structure is kept; the ID is one more field.
        self.assertEqual(
            self.log_lines()[0].split(" | ")[3:],
            [f"correlationId={correlation_id}", "settlement=צפת"],
        )

    def test_each_process_has_its_own_fixed_correlation_id(self) -> None:
        first = self.run_settlement("צפת", [notification_response("SENT")])
        second = self.run_settlement("טבריה", [notification_response("SENT")])

        first_id = self.correlation_id_of(first)
        second_id = self.correlation_id_of(second)
        self.assertNotEqual(first_id, second_id)
        by_settlement: dict[str, set[str]] = {}
        for _, _, fields in self.parsed():
            by_settlement.setdefault(fields["settlement"], set()).add(
                fields["correlationId"]
            )
        self.assertEqual(
            by_settlement, {"צפת": {first_id}, "טבריה": {second_id}}
        )
        # The ID does not change after the process has completed.
        self.assertEqual(self.correlation_id_of(first), first_id)

    def test_bulk_run_has_no_correlation_id(self) -> None:
        job_id = self.create_job([self.create_building()])

        self.run_job(job_id, [notification_response("SENT")])

        for _, _, fields in self.parsed():
            self.assertNotIn("correlationId", fields)

    def test_existing_processes_get_a_correlation_id(self) -> None:
        connection = database.get_connection()
        try:
            connection.execute("DROP TABLE SettlementProcess")
            connection.execute(
                """
                CREATE TABLE SettlementProcess (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    settlementName TEXT NOT NULL,
                    startedBy INTEGER NOT NULL,
                    startedAt TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    completedAt TEXT,
                    status TEXT NOT NULL
                )
                """
            )
            connection.executemany(
                "INSERT INTO SettlementProcess "
                "(settlementName, startedBy, status) VALUES (?, 1, 'COMPLETED')",
                [("צפת",), ("טבריה",)],
            )
            connection.commit()
        finally:
            connection.close()

        database.init_db()
        first_ids = [self.correlation_id_of(1), self.correlation_id_of(2)]
        database.init_db()

        self.assertTrue(all(first_ids))
        self.assertNotEqual(first_ids[0], first_ids[1])
        self.assertEqual(
            [self.correlation_id_of(1), self.correlation_id_of(2)], first_ids
        )

    def test_no_sensitive_data_is_written(self) -> None:
        job_id = self.create_job([self.create_building()])

        self.run_job(job_id, [notification_response("SENT")])

        contents = "\n".join(self.log_lines())
        self.assertNotIn(FAMILY_EMAIL, contents)
        self.assertNotIn("שלום", contents)  # notification body
        self.assertNotIn("password", contents.lower())


if __name__ == "__main__":
    unittest.main()
