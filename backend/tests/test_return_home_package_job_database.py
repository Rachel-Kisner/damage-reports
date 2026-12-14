import sqlite3
import tempfile
import unittest
from pathlib import Path

from backend.app import database


class ReturnHomePackageJobDatabaseTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.previous_database_path = database.DATABASE_PATH
        database.DATABASE_PATH = (
            Path(self.temporary_directory.name) / "test_database.db"
        )
        database.init_db()

    def tearDown(self) -> None:
        database.DATABASE_PATH = self.previous_database_path
        self.temporary_directory.cleanup()

    def insert_building(self, connection: sqlite3.Connection) -> int:
        cursor = connection.execute(
            """
            INSERT INTO DamageReport (
                reporterName, address, damageType, description, status
            )
            VALUES (?, ?, ?, ?, ?)
            """,
            ("Test Reporter", "Test Address", "Structural", "Test", "NEW"),
        )
        return int(cursor.lastrowid)

    def create_job(
        self,
        connection: sqlite3.Connection,
        job_id: str,
        total: int,
    ) -> None:
        connection.execute(
            """
            INSERT INTO ReturnHomePackageJob (
                id, status, total, processed, succeeded, failed, skipped
            )
            VALUES (?, 'PENDING', ?, 0, 0, 0, 0)
            """,
            (job_id, total),
        )

    def test_creates_job_and_building_result_records(self) -> None:
        connection = database.get_connection()
        try:
            building_id = self.insert_building(connection)
            self.create_job(connection, "job-create", 1)
            connection.execute(
                """
                INSERT INTO ReturnHomePackageJobResult (jobId, buildingId)
                VALUES (?, ?)
                """,
                ("job-create", building_id),
            )
            connection.commit()

            job = connection.execute(
                """
                SELECT id, status, total, processed, succeeded, failed, skipped,
                       createdAt, completedAt, failureReason
                FROM ReturnHomePackageJob
                WHERE id = ?
                """,
                ("job-create",),
            ).fetchone()
            result = connection.execute(
                """
                SELECT jobId, buildingId, outcome, failureReason,
                       generatedFilename, createdAt, updatedAt, completedAt
                FROM ReturnHomePackageJobResult
                WHERE jobId = ? AND buildingId = ?
                """,
                ("job-create", building_id),
            ).fetchone()

            self.assertEqual(job[:7], ("job-create", "PENDING", 1, 0, 0, 0, 0))
            self.assertIsNotNone(job[7])
            self.assertIsNone(job[8])
            self.assertIsNone(job[9])
            self.assertEqual(
                result[:5],
                ("job-create", building_id, "PENDING", None, None),
            )
            self.assertIsNotNone(result[5])
            self.assertIsNotNone(result[6])
            self.assertIsNone(result[7])
        finally:
            connection.close()

    def test_updates_job_and_building_result_with_valid_counters(self) -> None:
        connection = database.get_connection()
        try:
            building_ids = [self.insert_building(connection) for _ in range(3)]
            self.create_job(connection, "job-outcomes", len(building_ids))
            connection.executemany(
                """
                INSERT INTO ReturnHomePackageJobResult (jobId, buildingId)
                VALUES ('job-outcomes', ?)
                """,
                [(building_id,) for building_id in building_ids],
            )

            connection.execute(
                """
                UPDATE ReturnHomePackageJobResult
                SET outcome = 'SUCCEEDED',
                    generatedFilename = 'package.pdf',
                    updatedAt = CURRENT_TIMESTAMP,
                    completedAt = CURRENT_TIMESTAMP
                WHERE jobId = ? AND buildingId = ?
                """,
                ("job-outcomes", building_ids[0]),
            )
            connection.execute(
                """
                UPDATE ReturnHomePackageJobResult
                SET outcome = 'FAILED',
                    failureReason = 'PDF generation failed',
                    updatedAt = CURRENT_TIMESTAMP,
                    completedAt = CURRENT_TIMESTAMP
                WHERE jobId = ? AND buildingId = ?
                """,
                ("job-outcomes", building_ids[1]),
            )
            connection.execute(
                """
                UPDATE ReturnHomePackageJobResult
                SET outcome = 'SKIPPED',
                    updatedAt = CURRENT_TIMESTAMP,
                    completedAt = CURRENT_TIMESTAMP
                WHERE jobId = ? AND buildingId = ?
                """,
                ("job-outcomes", building_ids[2]),
            )
            connection.execute(
                """
                UPDATE ReturnHomePackageJob
                SET status = 'COMPLETED',
                    processed = 3,
                    succeeded = 1,
                    failed = 1,
                    skipped = 1,
                    completedAt = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                ("job-outcomes",),
            )
            connection.commit()

            job = connection.execute(
                """
                SELECT status, total, processed, succeeded, failed, skipped,
                       completedAt
                FROM ReturnHomePackageJob
                WHERE id = ?
                """,
                ("job-outcomes",),
            ).fetchone()
            outcomes = connection.execute(
                """
                SELECT outcome, failureReason, generatedFilename, completedAt
                FROM ReturnHomePackageJobResult
                WHERE jobId = ?
                ORDER BY buildingId
                """,
                ("job-outcomes",),
            ).fetchall()

            self.assertEqual(job[:6], ("COMPLETED", 3, 3, 1, 1, 1))
            self.assertIsNotNone(job[6])
            self.assertEqual(
                [outcome[0] for outcome in outcomes],
                ["SUCCEEDED", "FAILED", "SKIPPED"],
            )
            self.assertEqual(outcomes[0][2], "package.pdf")
            self.assertEqual(outcomes[1][1], "PDF generation failed")
            self.assertTrue(all(outcome[3] for outcome in outcomes))
            self.assertEqual(job[2], sum(job[3:6]))
        finally:
            connection.close()

    def test_rejects_counter_invariant_and_multiple_active_jobs_violations(
        self,
    ) -> None:
        connection = database.get_connection()
        try:
            self.create_job(connection, "job-active", 1)
            connection.commit()

            with self.assertRaises(sqlite3.IntegrityError):
                connection.execute(
                    """
                    UPDATE ReturnHomePackageJob
                    SET processed = 1
                    WHERE id = ?
                    """,
                    ("job-active",),
                )
            connection.rollback()

            with self.assertRaises(sqlite3.IntegrityError):
                self.create_job(connection, "job-second-active", 1)
            connection.rollback()

            connection.execute(
                """
                UPDATE ReturnHomePackageJob
                SET status = 'FAILED',
                    failureReason = 'Interrupted by backend restart',
                    completedAt = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                ("job-active",),
            )
            self.create_job(connection, "job-after-terminal", 0)
            connection.commit()
        finally:
            connection.close()

    def test_initialization_is_idempotent_and_preserves_existing_records(
        self,
    ) -> None:
        connection = database.get_connection()
        try:
            building_id = self.insert_building(connection)
            connection.execute(
                "INSERT INTO BudgetRequest (buildingId) VALUES (?)",
                (building_id,),
            )
            self.create_job(connection, "job-preserved", 1)
            connection.execute(
                """
                INSERT INTO ReturnHomePackageJobResult (jobId, buildingId)
                VALUES (?, ?)
                """,
                ("job-preserved", building_id),
            )
            connection.commit()

            report_before = connection.execute(
                "SELECT * FROM DamageReport WHERE id = ?",
                (building_id,),
            ).fetchone()
            budget_before = connection.execute(
                "SELECT * FROM BudgetRequest WHERE buildingId = ?",
                (building_id,),
            ).fetchone()
        finally:
            connection.close()

        database.init_db()
        database.init_db()

        connection = database.get_connection()
        try:
            report_after = connection.execute(
                "SELECT * FROM DamageReport WHERE id = ?",
                (building_id,),
            ).fetchone()
            budget_after = connection.execute(
                "SELECT * FROM BudgetRequest WHERE buildingId = ?",
                (building_id,),
            ).fetchone()
            job_count = connection.execute(
                "SELECT COUNT(*) FROM ReturnHomePackageJob WHERE id = ?",
                ("job-preserved",),
            ).fetchone()[0]
            result_count = connection.execute(
                """
                SELECT COUNT(*)
                FROM ReturnHomePackageJobResult
                WHERE jobId = ? AND buildingId = ?
                """,
                ("job-preserved", building_id),
            ).fetchone()[0]
        finally:
            connection.close()

        self.assertEqual(report_after, report_before)
        self.assertEqual(budget_after, budget_before)
        self.assertEqual(job_count, 1)
        self.assertEqual(result_count, 1)

    def test_result_foreign_keys_and_per_job_building_uniqueness(self) -> None:
        connection = database.get_connection()
        try:
            building_id = self.insert_building(connection)
            self.create_job(connection, "job-constraints", 1)
            connection.execute(
                """
                INSERT INTO ReturnHomePackageJobResult (jobId, buildingId)
                VALUES (?, ?)
                """,
                ("job-constraints", building_id),
            )
            connection.commit()

            with self.assertRaises(sqlite3.IntegrityError):
                connection.execute(
                    """
                    INSERT INTO ReturnHomePackageJobResult (jobId, buildingId)
                    VALUES (?, ?)
                    """,
                    ("job-constraints", building_id),
                )
            connection.rollback()

            with self.assertRaises(sqlite3.IntegrityError):
                connection.execute(
                    """
                    INSERT INTO ReturnHomePackageJobResult (jobId, buildingId)
                    VALUES (?, ?)
                    """,
                    ("missing-job", building_id),
                )
            connection.rollback()

            with self.assertRaises(sqlite3.IntegrityError):
                connection.execute(
                    """
                    INSERT INTO ReturnHomePackageJobResult (jobId, buildingId)
                    VALUES (?, ?)
                    """,
                    ("job-constraints", building_id + 1000),
                )
        finally:
            connection.close()
