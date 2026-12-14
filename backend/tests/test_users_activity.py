import io
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import httpx

from backend.tests.auth_test_helpers import (
    TEST_PASSWORD,
    TEST_USERNAME,
    authenticate_test_client,
)


class UsersAndActivityApiTests(unittest.IsolatedAsyncioTestCase):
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

    async def asyncTearDown(self) -> None:
        await self.client.aclose()
        self.database.DATABASE_PATH = self.previous_database_path
        self.temporary_directory.cleanup()

    async def create_building(self) -> int:
        suffix = uuid4().hex
        response = await self.client.post(
            "/reports",
            json={
                "reporterName": f"Activity Test {suffix}",
                "familyEmail": f"{suffix}@example.com",
                "address": f"{suffix} Main Street, Example City",
                "damageType": "Structural",
                "description": "Activity history fixture",
            },
        )
        self.assertEqual(response.status_code, 200)
        return response.json()["id"]

    async def get_history(self, building_id: int) -> list[dict]:
        response = await self.client.get(
            f"/buildings/{building_id}/activity"
        )
        self.assertEqual(response.status_code, 200)
        return response.json()

    async def test_login_current_user_logout_and_cookie_attributes(self) -> None:
        response = await self.client.post(
            "/auth/login",
            json={"username": TEST_USERNAME, "password": "wrong-password"},
        )
        self.assertEqual(response.status_code, 401)

        secure_client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app),
            base_url="https://testserver",
        )
        self.addAsyncCleanup(secure_client.aclose)
        with patch.dict(os.environ, {"AUTH_COOKIE_SECURE": "true"}):
            secure_login = await secure_client.post(
                "/auth/login",
                json={
                    "username": TEST_USERNAME,
                    "password": TEST_PASSWORD,
                },
            )
        self.assertEqual(secure_login.status_code, 200)
        set_cookie = secure_login.headers["set-cookie"].lower()
        self.assertIn("httponly", set_cookie)
        self.assertIn("secure", set_cookie)
        self.assertIn("samesite=lax", set_cookie)

        self.database.init_db()
        secure_current_user = await secure_client.get("/auth/me")
        self.assertEqual(secure_current_user.status_code, 200)
        current_user = await self.client.get("/auth/me")
        self.assertEqual(current_user.status_code, 200)
        self.assertEqual(
            current_user.json(),
            {
                "id": self.user.id,
                "fullName": self.user.full_name,
                "username": self.user.username,
                "role": "MINISTRY",
            },
        )

        logout = await self.client.post("/auth/logout")
        self.assertEqual(logout.status_code, 204)
        current_user_after_logout = await self.client.get("/auth/me")
        self.assertEqual(current_user_after_logout.status_code, 401)
        secure_logout = await secure_client.post("/auth/logout")
        self.assertEqual(secure_logout.status_code, 204)

        connection = self.database.get_connection()
        try:
            session_count = connection.execute(
                "SELECT COUNT(*) FROM UserSession WHERE userId = ?",
                (self.user.id,),
            ).fetchone()[0]
        finally:
            connection.close()
        self.assertEqual(session_count, 0)

    async def test_seed_creates_and_reuses_local_credentials_safely(
        self,
    ) -> None:
        from backend.app.domains.users.service import verify_password
        from backend.scripts import seed_users as seed_users_module

        credentials_path = (
            Path(self.temporary_directory.name)
            / "seeded-user-credentials.local"
        )
        stdout = io.StringIO()
        stderr = io.StringIO()
        with patch.object(
            seed_users_module,
            "CREDENTIALS_PATH",
            credentials_path,
        ):
            with redirect_stdout(stdout), redirect_stderr(stderr):
                with self.assertNoLogs(level="DEBUG"):
                    seed_users_module.main()

            first_file_contents = credentials_path.read_bytes()
            credentials = json.loads(first_file_contents.decode("utf-8"))
            self.assertEqual(
                [(user["fullName"], user["username"]) for user in credentials],
                [
                    (full_name, username)
                    for full_name, username, _ in
                    seed_users_module.PREDEFINED_IDENTITIES
                ],
            )
            connection = self.database.get_connection()
            try:
                seeded_roles = connection.execute(
                    "SELECT username, role FROM User "
                    "WHERE username LIKE 'demo-user-%' ORDER BY username"
                ).fetchall()
                seeded_roles = [tuple(row) for row in seeded_roles]
            finally:
                connection.close()
            self.assertEqual(
                seeded_roles,
                [
                    ("demo-user-1", "MINISTRY"),
                    ("demo-user-2", "MUNICIPALITY"),
                    ("demo-user-3", "APPRAISER"),
                    ("demo-user-4", "MUNICIPALITY"),
                    ("demo-user-5", "MUNICIPALITY"),
                ],
            )
            passwords = [user["password"] for user in credentials]
            self.assertEqual(len(set(passwords)), 5)
            self.assertTrue(all(len(password) >= 32 for password in passwords))

            with redirect_stdout(stdout), redirect_stderr(stderr):
                with self.assertNoLogs(level="DEBUG"):
                    seed_users_module.main()

            self.assertEqual(credentials_path.read_bytes(), first_file_contents)

        output = stdout.getvalue() + stderr.getvalue()
        for password in passwords:
            self.assertNotIn(password, output)
        self.assertIn("Seeded 5 predefined user(s)", output)
        self.assertIn("5 already existed", output)

        connection = self.database.get_connection()
        try:
            connection.row_factory = sqlite3.Row
            rows = connection.execute(
                "SELECT username, passwordHash FROM User "
                "WHERE username LIKE 'demo-user-%' ORDER BY username"
            ).fetchall()
        finally:
            connection.close()

        self.assertEqual(len(rows), 5)
        for row, credential in zip(rows, credentials):
            self.assertNotEqual(row["passwordHash"], credential["password"])
            self.assertTrue(
                verify_password(credential["password"], row["passwordHash"])
            )

    async def test_existing_database_user_and_password_hash_are_preserved(
        self,
    ) -> None:
        from backend.app.domains.users.service import hash_password
        from backend.scripts import seed_users as seed_users_module

        credentials_path = (
            Path(self.temporary_directory.name)
            / "seeded-user-credentials.local"
        )
        credentials = [
            {
                "fullName": full_name,
                "username": username,
                "password": f"temporary-test-password-{index}",
            }
            for index, (full_name, username, _) in enumerate(
                seed_users_module.PREDEFINED_IDENTITIES
            )
        ]
        credentials_path.write_text(
            json.dumps(credentials),
            encoding="utf-8",
        )
        existing_hash = hash_password("existing-test-password")
        connection = self.database.get_connection()
        try:
            connection.execute(
                """
                INSERT INTO User (fullName, username, passwordHash)
                VALUES (?, ?, ?)
                """,
                ("Existing Demo Identity", "demo-user-1", existing_hash),
            )
            connection.commit()
        finally:
            connection.close()

        with patch.object(
            seed_users_module,
            "CREDENTIALS_PATH",
            credentials_path,
        ):
            self.assertEqual(seed_users_module.seed_users(), 4)
            self.assertEqual(seed_users_module.seed_users(), 0)

        connection = self.database.get_connection()
        try:
            connection.row_factory = sqlite3.Row
            row = connection.execute(
                "SELECT fullName, passwordHash FROM User "
                "WHERE username = ?",
                ("demo-user-1",),
            ).fetchone()
            predefined_user_count = connection.execute(
                "SELECT COUNT(*) FROM User "
                "WHERE username LIKE 'demo-user-%'"
            ).fetchone()[0]
            seeded_roles = connection.execute(
                "SELECT username, role FROM User "
                "WHERE username LIKE 'demo-user-%' ORDER BY username"
            ).fetchall()
            seeded_roles = [tuple(row) for row in seeded_roles]
        finally:
            connection.close()
        self.assertEqual(row["fullName"], "Existing Demo Identity")
        self.assertEqual(row["passwordHash"], existing_hash)
        self.assertEqual(predefined_user_count, 5)
        self.assertEqual(
            seeded_roles,
            [
                ("demo-user-1", "MINISTRY"),
                ("demo-user-2", "MUNICIPALITY"),
                ("demo-user-3", "APPRAISER"),
                ("demo-user-4", "MUNICIPALITY"),
                ("demo-user-5", "MUNICIPALITY"),
            ],
        )

    # SPRINT 3 - NEW: a credentials file from before users 4-5 is completed,
    # and the passwords already in it are kept.
    async def test_legacy_credentials_file_is_completed_with_new_users(
        self,
    ) -> None:
        from backend.app.domains.users.service import verify_password
        from backend.scripts import seed_users as seed_users_module

        credentials_path = (
            Path(self.temporary_directory.name)
            / "seeded-user-credentials.local"
        )
        legacy_credentials = [
            {
                "fullName": full_name,
                "username": username,
                "password": f"legacy-test-password-{index}",
            }
            for index, (full_name, username, _) in enumerate(
                seed_users_module.PREDEFINED_IDENTITIES[:3]
            )
        ]
        credentials_path.write_text(
            json.dumps(legacy_credentials),
            encoding="utf-8",
        )

        with patch.object(
            seed_users_module,
            "CREDENTIALS_PATH",
            credentials_path,
        ):
            self.assertEqual(seed_users_module.seed_users(), 5)
            completed = json.loads(
                credentials_path.read_text(encoding="utf-8")
            )
            self.assertEqual(seed_users_module.seed_users(), 0)
            self.assertEqual(
                json.loads(credentials_path.read_text(encoding="utf-8")),
                completed,
            )

        self.assertEqual(completed[:3], legacy_credentials)
        self.assertEqual(
            [user["username"] for user in completed],
            [
                username
                for _, username, _ in seed_users_module.PREDEFINED_IDENTITIES
            ],
        )
        connection = self.database.get_connection()
        try:
            hashes = dict(
                connection.execute(
                    "SELECT username, passwordHash FROM User "
                    "WHERE username LIKE 'demo-user-%'"
                ).fetchall()
            )
        finally:
            connection.close()
        for user in completed:
            self.assertTrue(
                verify_password(user["password"], hashes[user["username"]])
            )

    async def test_invalid_credentials_files_fail_without_being_modified(
        self,
    ) -> None:
        from backend.scripts import seed_users as seed_users_module

        credentials_path = (
            Path(self.temporary_directory.name)
            / "seeded-user-credentials.local"
        )
        valid_credentials = [
            {
                "fullName": full_name,
                "username": username,
                "password": f"temporary-test-password-{index}",
            }
            for index, (full_name, username, _) in enumerate(
                seed_users_module.PREDEFINED_IDENTITIES
            )
        ]
        invalid_contents = {
            "malformed JSON": "{",
            "incomplete users": json.dumps(valid_credentials[:2]),
            "unexpected identity": json.dumps(
                [
                    *valid_credentials[:2],
                    {
                        **valid_credentials[2],
                        "username": "unexpected-user",
                    },
                ]
            ),
            "empty password": json.dumps(
                [
                    *valid_credentials[:2],
                    {**valid_credentials[2], "password": " "},
                ]
            ),
        }

        with patch.object(
            seed_users_module,
            "CREDENTIALS_PATH",
            credentials_path,
        ):
            for label, contents in invalid_contents.items():
                with self.subTest(case=label):
                    credentials_path.write_text(contents, encoding="utf-8")
                    original_contents = credentials_path.read_bytes()
                    with self.assertRaisesRegex(ValueError, "credentials|user"):
                        seed_users_module.seed_users()
                    self.assertEqual(
                        credentials_path.read_bytes(),
                        original_contents,
                    )

        connection = self.database.get_connection()
        try:
            predefined_user_count = connection.execute(
                "SELECT COUNT(*) FROM User "
                "WHERE username LIKE 'demo-user-%'"
            ).fetchone()[0]
        finally:
            connection.close()
        self.assertEqual(predefined_user_count, 0)

    async def test_successful_operations_each_create_activity_records(
        self,
    ) -> None:
        building_id = await self.create_building()
        assessment_payload = {
            "severity": "MODERATE",
            "comments": "Assessment recorded.",
            "inspectionDate": "2026-12-08",
            "followUpRequired": False,
        }
        assessment_response = await self.client.put(
            f"/buildings/{building_id}/appraiser-assessment",
            json=assessment_payload,
        )
        self.assertEqual(assessment_response.status_code, 200)
        assessment_update = await self.client.put(
            f"/buildings/{building_id}/appraiser-assessment",
            json={**assessment_payload, "severity": "SEVERE"},
        )
        self.assertEqual(assessment_update.status_code, 200)

        approval_payload = {
            "waterSupplyOperational": True,
            "electricitySupplyOperational": True,
            "accessRoadsOpen": True,
            "environmentalHazardsCleared": True,
            "comments": "Approval recorded.",
            "authorityApproved": False,
        }
        approval_response = await self.client.put(
            f"/buildings/{building_id}/local-authority-approval",
            json=approval_payload,
        )
        self.assertEqual(approval_response.status_code, 200)
        approval_update = await self.client.put(
            f"/buildings/{building_id}/local-authority-approval",
            json={**approval_payload, "authorityApproved": True},
        )
        self.assertEqual(approval_update.status_code, 200)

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
        budget_response = await self.client.post(
            f"/buildings/{building_id}/budget-request"
        )
        self.assertEqual(budget_response.status_code, 201)
        duplicate_budget_response = await self.client.post(
            f"/buildings/{building_id}/budget-request"
        )
        self.assertEqual(duplicate_budget_response.status_code, 409)

        history = await self.get_history(building_id)
        self.assertEqual(
            [entry["action"] for entry in history],
            [
                "Budget request created",
                "Municipal approval updated",
                "Municipal approval updated",
                "Appraiser assessment updated",
                "Appraiser assessment updated",
            ],
        )
        self.assertTrue(
            all(entry["userName"] == "Sprint Test User" for entry in history)
        )
        self.assertTrue(
            all(entry["userId"] == self.user.id for entry in history)
        )
        approval_history = [
            entry
            for entry in history
            if entry["action"] == "Municipal approval updated"
        ]
        self.assertEqual(
            [entry["details"] for entry in approval_history],
            [
                {"authorityApproved": True},
                {"authorityApproved": False},
            ],
        )
        self.assertTrue(
            all(
                entry["entityType"] == "Building"
                and entry["entityId"] == building_id
                for entry in approval_history
            )
        )
        budget_history = next(
            entry for entry in history if entry["action"] == "Budget request created"
        )
        self.assertIsNone(budget_history["details"])

        connection = self.database.get_connection()
        try:
            approval_details = connection.execute(
                """
                SELECT details FROM ActivityLog
                WHERE entityId = ? AND action = 'Municipal approval updated'
                ORDER BY id
                """,
                (building_id,),
            ).fetchall()
        finally:
            connection.close()
        self.assertEqual(
            [json.loads(row[0]) for row in approval_details],
            [
                {"authorityApproved": False},
                {"authorityApproved": True},
            ],
        )

    async def test_failed_operations_do_not_create_activity_records(
        self,
    ) -> None:
        building_id = await self.create_building()
        response = await self.client.post(
            f"/buildings/{building_id}/budget-request"
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(await self.get_history(building_id), [])

        missing_building_response = await self.client.put(
            "/buildings/999999/appraiser-assessment",
            json={
                "severity": "MINOR",
                "comments": "No building.",
                "inspectionDate": "2026-12-08",
                "followUpRequired": False,
            },
        )
        self.assertEqual(missing_building_response.status_code, 404)
        self.assertEqual(await self.get_history(building_id), [])

    async def test_activity_insert_failure_rolls_back_all_three_writes(
        self,
    ) -> None:
        from backend.app.domains.assessments.schemas import (
            AppraiserAssessmentCreate,
        )
        from backend.app.domains.buildings import service as buildings_service
        from backend.app.domains.municipal_approvals.schemas import (
            LocalAuthorityApprovalCreate,
        )
        from backend.app.domains.assessments import (
            service as appraiser_assessment_service,
        )
        from backend.app.domains.municipal_approvals import (
            service as local_authority_approval_service,
        )

        building_id = await self.create_building()
        connection = self.database.get_connection()
        try:
            connection.execute(
                """
                UPDATE DamageReport
                SET hasDamagePhotos = 1,
                    hasEngineerReport = 1,
                    eligibilityChecked = 1,
                    apartmentCount = 8,
                    hasSocialApproval = 0
                WHERE id = ?
                """,
                (building_id,),
            )
            connection.execute(
                """
                CREATE TRIGGER reject_activity
                BEFORE INSERT ON ActivityLog
                BEGIN
                    SELECT RAISE(ABORT, 'activity insert failed');
                END
                """
            )
            connection.commit()
        finally:
            connection.close()

        with self.assertRaises(sqlite3.IntegrityError):
            appraiser_assessment_service.save_assessment(
                building_id,
                AppraiserAssessmentCreate(
                    severity="MODERATE",
                    comments="Assessment fixture.",
                    inspectionDate="2026-12-08",
                    followUpRequired=False,
                ),
                self.user,
            )
        with self.assertRaises(sqlite3.IntegrityError):
            local_authority_approval_service.save_approval(
                building_id,
                LocalAuthorityApprovalCreate(
                    waterSupplyOperational=True,
                    electricitySupplyOperational=True,
                    accessRoadsOpen=True,
                    environmentalHazardsCleared=True,
                    comments="Approval fixture.",
                    authorityApproved=False,
                ),
                self.user,
            )
        with self.assertRaises(sqlite3.IntegrityError):
            buildings_service.create_budget_request(building_id, self.user)

        connection = self.database.get_connection()
        try:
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
            activity_count = connection.execute(
                "SELECT COUNT(*) FROM ActivityLog WHERE entityId = ?",
                (building_id,),
            ).fetchone()[0]
        finally:
            connection.close()

        self.assertEqual(assessment_count, 0)
        self.assertEqual(approval_count, 0)
        self.assertEqual(budget_count, 0)
        self.assertEqual(activity_count, 0)

    async def test_activity_history_requires_login_and_unknown_building_is_404(
        self,
    ) -> None:
        building_id = await self.create_building()
        self.assertEqual((await self.get_history(building_id)), [])

        await self.client.post("/auth/logout")
        unauthenticated = await self.client.get(
            f"/buildings/{building_id}/activity"
        )
        self.assertEqual(unauthenticated.status_code, 401)

        await self.client.post(
            "/auth/login",
            json={"username": TEST_USERNAME, "password": TEST_PASSWORD},
        )
        missing = await self.client.get("/buildings/999999/activity")
        self.assertEqual(missing.status_code, 404)

    async def test_logged_operations_require_an_identified_user(self) -> None:
        building_id = await self.create_building()
        await self.client.post("/auth/logout")
        assessment_response = await self.client.put(
            f"/buildings/{building_id}/appraiser-assessment",
            json={
                "severity": "MINOR",
                "comments": "Assessment fixture.",
                "inspectionDate": "2026-12-08",
                "followUpRequired": False,
            },
        )
        approval_response = await self.client.put(
            f"/buildings/{building_id}/local-authority-approval",
            json={
                "waterSupplyOperational": True,
                "electricitySupplyOperational": True,
                "accessRoadsOpen": True,
                "environmentalHazardsCleared": True,
                "comments": "Approval fixture.",
                "authorityApproved": True,
            },
        )
        budget_response = await self.client.post(
            f"/buildings/{building_id}/budget-request"
        )

        self.assertEqual(assessment_response.status_code, 401)
        self.assertEqual(approval_response.status_code, 401)
        self.assertEqual(budget_response.status_code, 401)
        connection = self.database.get_connection()
        try:
            activity_count = connection.execute(
                "SELECT COUNT(*) FROM ActivityLog WHERE entityId = ?",
                (building_id,),
            ).fetchone()[0]
        finally:
            connection.close()
        self.assertEqual(activity_count, 0)


class SeedUsersModuleInvocationTests(unittest.TestCase):
    def test_project_root_module_invocation_uses_only_temporary_resources(
        self,
    ) -> None:
        source_root = Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory() as temporary_directory:
            temporary_root = Path(temporary_directory)
            source_files = (
                Path("app/__init__.py"),
                Path("app/database.py"),
                Path("app/domains/users/__init__.py"),
                Path("app/domains/users/schemas.py"),
                Path("app/domains/users/service.py"),
                Path("app/services/__init__.py"),  # SPRINT 3 - NEW
                Path("app/services/settlement_service.py"),  # SPRINT 3 - NEW
                Path("scripts/seed_users.py"),
            )
            for relative_path in source_files:
                source = source_root / "backend" / relative_path
                destination = temporary_root / "backend" / relative_path
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, destination)

            environment = os.environ.copy()
            environment.pop("PYTHONPATH", None)
            environment["PYTHONDONTWRITEBYTECODE"] = "1"
            command = [
                sys.executable,
                "-m",
                "backend.scripts.seed_users",
            ]
            first_run = subprocess.run(
                command,
                cwd=temporary_root,
                env=environment,
                capture_output=True,
                check=True,
                text=True,
                timeout=30,
            )
            credentials_path = (
                temporary_root
                / "backend"
                / "seeded-user-credentials.local"
            )
            credentials = json.loads(
                credentials_path.read_text(encoding="utf-8")
            )
            passwords = [user["password"] for user in credentials]
            self.assertIn("Seeded 5 predefined user(s)", first_run.stdout)
            self.assertIn("0 already existed", first_run.stdout)

            second_run = subprocess.run(
                command,
                cwd=temporary_root,
                env=environment,
                capture_output=True,
                check=True,
                text=True,
                timeout=30,
            )
            self.assertIn("Seeded 0 predefined user(s)", second_run.stdout)
            self.assertIn("5 already existed", second_run.stdout)
            for password in passwords:
                self.assertNotIn(password, first_run.stdout + first_run.stderr)
                self.assertNotIn(password, second_run.stdout + second_run.stderr)

            database_path = temporary_root / "backend" / "damage_reports.db"
            connection = sqlite3.connect(database_path)
            try:
                user_count = connection.execute(
                    "SELECT COUNT(*) FROM User "
                    "WHERE username LIKE 'demo-user-%'"
                ).fetchone()[0]
                seeded_roles = connection.execute(
                    "SELECT username, role FROM User "
                    "WHERE username LIKE 'demo-user-%' ORDER BY username"
                ).fetchall()
            finally:
                connection.close()
            self.assertEqual(user_count, 5)
            self.assertEqual(
                seeded_roles,
                [
                    ("demo-user-1", "MINISTRY"),
                    ("demo-user-2", "MUNICIPALITY"),
                    ("demo-user-3", "APPRAISER"),
                    ("demo-user-4", "MUNICIPALITY"),
                    ("demo-user-5", "MUNICIPALITY"),
                ],
            )
