import sqlite3
import uuid  # CORRELATION ID - NEW
from contextlib import contextmanager
from collections.abc import Iterator
from pathlib import Path

# SPRINT 3 - NEW: settlement helpers used for the seed rows and the backfill.
from .services.settlement_service import (
    backfill_building_settlements,
    seed_default_settlements,
)

DATABASE_PATH = Path(__file__).resolve().parent.parent / "damage_reports.db"


def get_connection() -> sqlite3.Connection:
    connection = sqlite3.connect(DATABASE_PATH)
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


@contextmanager
def sqlite_connection() -> Iterator[sqlite3.Connection]:
    connection = get_connection()
    try:
        connection.isolation_level = None
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def existing_damage_report_columns(connection: sqlite3.Connection) -> set[str]:
    return {
        column[1]
        for column in connection.execute("PRAGMA table_info(DamageReport)")
    }


def _create_damage_report_table(
    connection: sqlite3.Connection, table_name: str
) -> None:
    connection.execute(
        f"""
        CREATE TABLE {table_name} (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            reporterName TEXT NOT NULL,
            familyEmail TEXT,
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
            returnHomePackageFilename TEXT,
            -- SPRINT 3 - NEW: the settlement the building belongs to
            settlementId INTEGER REFERENCES Settlement(id)
        )
        """
    )


def _create_appraiser_assessment_table(
    connection: sqlite3.Connection, table_name: str
) -> None:
    connection.execute(
        f"""
        CREATE TABLE {table_name} (
            buildingId INTEGER PRIMARY KEY NOT NULL,
            severity TEXT NOT NULL CHECK (
                severity IN ('MINOR', 'MODERATE', 'SEVERE')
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


def _migrate_appraiser_assessment_table(
    connection: sqlite3.Connection,
) -> None:
    _create_appraiser_assessment_table(
        connection, "AppraiserAssessment_migration"
    )
    connection.execute(
        """
        INSERT INTO AppraiserAssessment_migration (
            buildingId, severity, comments, inspectionDate, followUpRequired
        )
        SELECT
            buildingId,
            CASE severity
                WHEN 'Minor' THEN 'MINOR'
                WHEN 'Moderate' THEN 'MODERATE'
                WHEN 'Severe' THEN 'SEVERE'
                ELSE severity
            END,
            comments,
            inspectionDate,
            followUpRequired
        FROM AppraiserAssessment
        """
    )
    connection.execute("DROP TABLE AppraiserAssessment")
    connection.execute(
        "ALTER TABLE AppraiserAssessment_migration "
        "RENAME TO AppraiserAssessment"
    )


def init_db() -> None:
    connection = get_connection()
    # Table rebuilds (DROP + RENAME) must not trip foreign keys of the
    # tables that reference DamageReport; they are verified before commit.
    connection.execute("PRAGMA foreign_keys = OFF")
    try:
        connection.execute("BEGIN IMMEDIATE")
        # SPRINT 3 - NEW: reference table of settlements (+ default rows).
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS Settlement (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE
            )
            """
        )
        seed_default_settlements(connection)
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS User (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                fullName TEXT NOT NULL,
                username TEXT NOT NULL COLLATE NOCASE UNIQUE,
                passwordHash TEXT NOT NULL,
                role TEXT CHECK (
                    role IS NULL
                    OR role IN ('MINISTRY', 'MUNICIPALITY', 'APPRAISER')
                ),
                -- SPRINT 3 - NEW: the user's area of responsibility
                settlementId INTEGER REFERENCES Settlement(id)
            )
            """
        )
        user_columns = {
            column[1] for column in connection.execute("PRAGMA table_info(User)")
        }
        if "role" not in user_columns:
            connection.execute(
                """
                ALTER TABLE User ADD COLUMN role TEXT CHECK (
                    role IS NULL
                    OR role IN ('MINISTRY', 'MUNICIPALITY', 'APPRAISER')
                )
                """
            )
        # SPRINT 3 - NEW: add User.settlementId to databases created before it.
        # Existing users keep NULL (no settlement) until the seed is re-run.
        if "settlementId" not in user_columns:
            connection.execute(
                "ALTER TABLE User ADD COLUMN settlementId "
                "INTEGER REFERENCES Settlement(id)"
            )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS UserSession (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                userId INTEGER NOT NULL,
                tokenHash TEXT NOT NULL UNIQUE,
                createdAt TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (userId) REFERENCES User(id) ON DELETE CASCADE
            )
            """
        )
        table = connection.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?",
            ("DamageReport",),
        ).fetchone()

        supported_statuses = (
            "'WAITING_FOR_VALIDATION'",
            "'NEW'",
            "'IN_REVIEW'",
            "'IN_REHABILITATION'",
            "'REHABILITATION_COMPLETED'",
        )

        if table is None:
            _create_damage_report_table(connection, "DamageReport")
        elif not all(
            status in table[0] for status in supported_statuses
        ) or "rehabilitationStatus" in existing_damage_report_columns(connection):
            sequence = connection.execute(
                "SELECT seq FROM sqlite_sequence WHERE name = ?",
                ("DamageReport",),
            ).fetchone()
            previous_sequence = sequence[0] if sequence else 0
            existing_columns = {
                column[1]
                for column in connection.execute("PRAGMA table_info(DamageReport)")
            }
            migration_columns = [
                "id",
                "reporterName",
                "familyEmail",
                "address",
                "damageType",
                "description",
                "status",
                "hasDamagePhotos",
                "hasEngineerReport",
                "eligibilityChecked",
                "apartmentCount",
                "hasSocialApproval",
                "returnHomePackageFilename",
                "settlementId",  # SPRINT 3 - NEW
            ]
            columns_to_copy = [
                column for column in migration_columns if column in existing_columns
            ]
            columns_sql = ", ".join(columns_to_copy)
            # The rehabilitation statuses moved from the separate
            # rehabilitationStatus column into status.
            select_sql = columns_sql
            if "rehabilitationStatus" in existing_columns:
                select_sql = ", ".join(
                    "CASE WHEN rehabilitationStatus = 'COMPLETED' "
                    "THEN 'REHABILITATION_COMPLETED' ELSE status END"
                    if column == "status"
                    else column
                    for column in columns_to_copy
                )

            _create_damage_report_table(connection, "DamageReport_migration")
            connection.execute(
                f"""
                INSERT INTO DamageReport_migration ({columns_sql})
                SELECT {select_sql}
                FROM DamageReport
                """
            )
            connection.execute("DROP TABLE DamageReport")
            connection.execute(
                "ALTER TABLE DamageReport_migration RENAME TO DamageReport"
            )

            sequence = connection.execute(
                "SELECT seq FROM sqlite_sequence WHERE name = ?",
                ("DamageReport",),
            ).fetchone()
            current_sequence = sequence[0] if sequence else 0
            preserved_sequence = max(previous_sequence, current_sequence)
            if sequence:
                connection.execute(
                    "UPDATE sqlite_sequence SET seq = ? WHERE name = ?",
                    (preserved_sequence, "DamageReport"),
                )
            else:
                connection.execute(
                    "INSERT INTO sqlite_sequence (name, seq) VALUES (?, ?)",
                    ("DamageReport", preserved_sequence),
                )

        existing_columns = {
            column[1]
            for column in connection.execute("PRAGMA table_info(DamageReport)")
        }
        readiness_columns = (
            ("hasDamagePhotos", "INTEGER NOT NULL DEFAULT 0"),
            ("hasEngineerReport", "INTEGER NOT NULL DEFAULT 0"),
            ("eligibilityChecked", "INTEGER NOT NULL DEFAULT 0"),
            ("apartmentCount", "INTEGER NOT NULL DEFAULT 0"),
            ("hasSocialApproval", "INTEGER NOT NULL DEFAULT 0"),
        )
        for column_name, column_definition in readiness_columns:
            if column_name not in existing_columns:
                connection.execute(
                    f"ALTER TABLE DamageReport ADD COLUMN "
                    f"{column_name} {column_definition}"
                )

        if "returnHomePackageFilename" not in existing_columns:
            connection.execute(
                "ALTER TABLE DamageReport "
                "ADD COLUMN returnHomePackageFilename TEXT"
            )

        if "familyEmail" not in existing_columns:
            connection.execute(
                "ALTER TABLE DamageReport ADD COLUMN familyEmail TEXT"
            )

        # SPRINT 3 - NEW: add DamageReport.settlementId to older databases,
        # index it, and give existing buildings a settlement by their city.
        if "settlementId" not in existing_columns:
            connection.execute(
                "ALTER TABLE DamageReport ADD COLUMN settlementId "
                "INTEGER REFERENCES Settlement(id)"
            )
        connection.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_DamageReport_settlementId
            ON DamageReport (settlementId)
            """
        )
        backfill_building_settlements(connection)

        assessment_table = connection.execute(
            "SELECT sql FROM sqlite_master "
            "WHERE type = 'table' AND name = ?",
            ("AppraiserAssessment",),
        ).fetchone()
        supported_severities = ("'MINOR'", "'MODERATE'", "'SEVERE'")

        if assessment_table is None:
            _create_appraiser_assessment_table(
                connection, "AppraiserAssessment"
            )
        elif not all(
            severity in assessment_table[0]
            for severity in supported_severities
        ):
            _migrate_appraiser_assessment_table(connection)

        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS LocalAuthorityApproval (
                buildingId INTEGER PRIMARY KEY NOT NULL,
                waterSupplyOperational INTEGER NOT NULL CHECK (
                    waterSupplyOperational IN (0, 1)
                ),
                electricitySupplyOperational INTEGER NOT NULL CHECK (
                    electricitySupplyOperational IN (0, 1)
                ),
                accessRoadsOpen INTEGER NOT NULL CHECK (
                    accessRoadsOpen IN (0, 1)
                ),
                environmentalHazardsCleared INTEGER NOT NULL CHECK (
                    environmentalHazardsCleared IN (0, 1)
                ),
                comments TEXT NOT NULL,
                authorityApproved INTEGER NOT NULL CHECK (
                    authorityApproved IN (0, 1)
                ),
                FOREIGN KEY (buildingId)
                    REFERENCES DamageReport(id) ON DELETE CASCADE
            )
            """
        )

        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS BudgetRequest (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                buildingId INTEGER NOT NULL UNIQUE,
                createdAt TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (buildingId) REFERENCES DamageReport(id)
            )
            """
        )

        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS ActivityLog (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                userId INTEGER NOT NULL,
                userName TEXT NOT NULL,
                action TEXT NOT NULL,
                entityType TEXT NOT NULL,
                entityId INTEGER NOT NULL,
                timestamp TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                details TEXT,
                FOREIGN KEY (userId) REFERENCES User(id) ON DELETE RESTRICT
            )
            """
        )
        connection.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_ActivityLog_entity
            ON ActivityLog (entityType, entityId, timestamp DESC, id DESC)
            """
        )

        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS ReturnHomePackageJob (
                id TEXT PRIMARY KEY NOT NULL,
                status TEXT NOT NULL CHECK (
                    status IN ('PENDING', 'IN_PROGRESS', 'COMPLETED', 'FAILED')
                ),
                total INTEGER NOT NULL CHECK (total >= 0),
                processed INTEGER NOT NULL CHECK (
                    processed >= 0 AND processed <= total
                ),
                succeeded INTEGER NOT NULL CHECK (succeeded >= 0),
                failed INTEGER NOT NULL CHECK (failed >= 0),
                skipped INTEGER NOT NULL CHECK (skipped >= 0),
                createdAt TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                completedAt TEXT,
                failureReason TEXT,
                CHECK (processed = succeeded + failed + skipped),
                CHECK (
                    (status = 'PENDING'
                        AND processed = 0
                        AND completedAt IS NULL
                        AND failureReason IS NULL)
                    OR
                    (status = 'IN_PROGRESS'
                        AND completedAt IS NULL
                        AND failureReason IS NULL)
                    OR
                    (status = 'COMPLETED'
                        AND processed = total
                        AND completedAt IS NOT NULL
                        AND failureReason IS NULL)
                    OR
                    (status = 'FAILED'
                        AND completedAt IS NOT NULL
                        AND failureReason IS NOT NULL
                        AND length(trim(failureReason)) > 0)
                )
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS ReturnHomePackageJobResult (
                jobId TEXT NOT NULL,
                buildingId INTEGER NOT NULL,
                outcome TEXT NOT NULL DEFAULT 'PENDING' CHECK (
                    outcome IN ('PENDING', 'SUCCEEDED', 'FAILED', 'SKIPPED')
                ),
                failureReason TEXT,
                generatedFilename TEXT,
                createdAt TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updatedAt TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                completedAt TEXT,
                PRIMARY KEY (jobId, buildingId),
                FOREIGN KEY (jobId)
                    REFERENCES ReturnHomePackageJob(id) ON DELETE CASCADE,
                FOREIGN KEY (buildingId)
                    REFERENCES DamageReport(id) ON DELETE RESTRICT,
                CHECK (
                    (outcome = 'PENDING'
                        AND failureReason IS NULL
                        AND generatedFilename IS NULL
                        AND completedAt IS NULL)
                    OR
                    (outcome = 'SUCCEEDED'
                        AND failureReason IS NULL
                        AND generatedFilename IS NOT NULL
                        AND length(trim(generatedFilename)) > 0
                        AND completedAt IS NOT NULL)
                    OR
                    (outcome = 'FAILED'
                        AND failureReason IS NOT NULL
                        AND length(trim(failureReason)) > 0
                        AND generatedFilename IS NULL
                        AND completedAt IS NOT NULL)
                    OR
                    (outcome = 'SKIPPED'
                        AND failureReason IS NULL
                        AND generatedFilename IS NULL
                        AND completedAt IS NOT NULL)
                )
            )
            """
        )
        connection.execute(
            """
            CREATE INDEX IF NOT EXISTS
                idx_ReturnHomePackageJobResult_buildingId
            ON ReturnHomePackageJobResult (buildingId)
            """
        )
        connection.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS
                idx_ReturnHomePackageJob_single_active
            ON ReturnHomePackageJob (
                CASE
                    WHEN status IN ('PENDING', 'IN_PROGRESS') THEN 1
                END
            )
            """
        )
        # SETTLEMENT PROCESSES - NEW: one row for every run of
        # "generate occupancy packages for a settlement".
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS SettlementProcess (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                settlementName TEXT NOT NULL,
                startedBy INTEGER NOT NULL REFERENCES User(id),
                startedAt TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                completedAt TEXT,
                status TEXT NOT NULL CHECK (
                    status IN ('PROCESSING', 'COMPLETED')
                )
            )
            """
        )
        # CORRELATION ID - NEW: a fixed unique ID per settlement process; every
        # log record of the process carries it. Older rows get one here.
        process_columns = {
            column[1]
            for column in connection.execute(
                "PRAGMA table_info(SettlementProcess)"
            )
        }
        if "correlationId" not in process_columns:
            connection.execute(
                "ALTER TABLE SettlementProcess ADD COLUMN correlationId TEXT"
            )
        for (process_id,) in connection.execute(
            "SELECT id FROM SettlementProcess WHERE correlationId IS NULL"
        ).fetchall():
            connection.execute(
                "UPDATE SettlementProcess SET correlationId = ? WHERE id = ?",
                (uuid.uuid4().hex, process_id),
            )
        connection.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS
                idx_SettlementProcess_correlationId
            ON SettlementProcess (correlationId)
            """
        )

        if connection.execute("PRAGMA foreign_key_check").fetchone():
            raise sqlite3.IntegrityError("FOREIGN KEY constraint failed")
        connection.commit()
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise
    finally:
        connection.close()


init_db()
