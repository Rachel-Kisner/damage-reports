# SPRINT 3 - NEW FILE: tests for "access limited by area of responsibility".
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

from backend.app.schemas import NotificationRecordResponse

JERUSALEM = "ירושלים"
SAFED = "צפת"
PASSWORD = "settlement-test-password"

APPROVAL = {
    "waterSupplyOperational": True,
    "electricitySupplyOperational": True,
    "accessRoadsOpen": True,
    "environmentalHazardsCleared": True,
    "comments": "Approval from the settlement tests.",
    "authorityApproved": True,
}
ASSESSMENT = {
    "severity": "MODERATE",
    "comments": "Assessment from the settlement tests.",
    "inspectionDate": "2026-12-09",
    "followUpRequired": False,
}


class SettlementScopeApiTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temporary_directory.name) / "test.db"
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

        previous_secure = os.environ.get("AUTH_COOKIE_SECURE")
        os.environ["AUTH_COOKIE_SECURE"] = "false"
        self.addCleanup(self._restore_cookie_setting, previous_secure)

    @staticmethod
    def _restore_cookie_setting(previous: str | None) -> None:
        if previous is None:
            os.environ.pop("AUTH_COOKIE_SECURE", None)
        else:
            os.environ["AUTH_COOKIE_SECURE"] = previous

    def query(self, sql: str, params: tuple = ()) -> list:
        connection = self.database.get_connection()
        try:
            return connection.execute(sql, params).fetchall()
        finally:
            connection.close()

    def settlement_id(self, name: str) -> int:
        return self.query("SELECT id FROM Settlement WHERE name = ?", (name,))[0][0]

    def make_user(self, username: str, role: str, settlement: str | None) -> int:
        from backend.app.domains.users.service import hash_password

        connection = self.database.get_connection()
        try:
            cursor = connection.execute(
                "INSERT INTO User (fullName, username, passwordHash, role, "
                "settlementId) VALUES (?, ?, ?, ?, ?)",
                (
                    username,
                    username,
                    self._hash,
                    role,
                    None if settlement is None else self.settlement_id(settlement),
                ),
            )
            connection.commit()
            return cursor.lastrowid
        finally:
            connection.close()

    async def client_for(self, username: str) -> httpx.AsyncClient:
        client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app),
            base_url="http://testserver",
        )
        self.addAsyncCleanup(client.aclose)
        response = await client.post(
            "/auth/login", json={"username": username, "password": PASSWORD}
        )
        self.assertEqual(response.status_code, 200)
        return client

    async def asyncSetUp(self) -> None:
        from backend.app.domains.users.service import hash_password

        self._hash = hash_password(PASSWORD)
        self.ids = {
            "ministry": self.make_user("ministry", "MINISTRY", None),
            "appraiser": self.make_user("appraiser", "APPRAISER", None),
            "jer": self.make_user("jer", "MUNICIPALITY", JERUSALEM),
            "safed": self.make_user("safed", "MUNICIPALITY", SAFED),
            "nowhere": self.make_user("nowhere", "MUNICIPALITY", None),
        }
        self.ministry = await self.client_for("ministry")
        self.appraiser = await self.client_for("appraiser")
        self.jer = await self.client_for("jer")
        self.safed = await self.client_for("safed")
        self.nowhere = await self.client_for("nowhere")
        self.anonymous = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app),
            base_url="http://testserver",
        )
        self.addAsyncCleanup(self.anonymous.aclose)

        self.jer_building = await self.create_building(self.ministry, JERUSALEM, 1)
        self.safed_building = await self.create_building(self.ministry, SAFED, 2)

    async def asyncTearDown(self) -> None:
        self.database.DATABASE_PATH = self.previous_database_path
        self.temporary_directory.cleanup()

    async def create_building(self, client, settlement: str, number: int) -> int:
        response = await client.post(
            "/reports",
            json={
                "reporterName": f"Reporter {number}",
                "familyEmail": f"family{number}@example.com",
                "address": f"Street {number}, {settlement}",
                "damageType": "Structural",
                "description": "Settlement scope fixture",
                "settlementId": self.settlement_id(settlement),
            },
        )
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["id"]

    def activity_count(self) -> int:
        return self.query("SELECT COUNT(*) FROM ActivityLog")[0][0]

    # ------------------------------------------------------------------ data
    def test_seed_assigns_settlement_to_the_municipality_user(self) -> None:
        from backend.scripts import seed_users as seed_users_module

        credentials = Path(self.temporary_directory.name) / "credentials.local"
        with patch.object(seed_users_module, "CREDENTIALS_PATH", credentials):
            seed_users_module.seed_users()
        rows = dict(
            self.query(
                "SELECT User.username, Settlement.name FROM User "
                "LEFT JOIN Settlement ON Settlement.id = User.settlementId "
                "WHERE User.username LIKE 'demo-user-%'"
            )
        )
        self.assertEqual(
            rows,
            {
                "demo-user-1": None,
                "demo-user-2": JERUSALEM,
                "demo-user-3": None,
                "demo-user-4": SAFED,
                "demo-user-5": "טבריה",
            },
        )

    def test_default_settlements_exist(self) -> None:
        names = {row[0] for row in self.query("SELECT name FROM Settlement")}
        self.assertEqual(names, {JERUSALEM, SAFED, "טבריה"})

    def test_migration_adds_columns_and_backfills_buildings_by_city(self) -> None:
        legacy_path = Path(self.temporary_directory.name) / "legacy.db"
        connection = sqlite3.connect(legacy_path)
        connection.execute(
            "CREATE TABLE User (id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "fullName TEXT NOT NULL, username TEXT NOT NULL COLLATE NOCASE "
            "UNIQUE, passwordHash TEXT NOT NULL, role TEXT)"
        )
        connection.execute(
            "CREATE TABLE DamageReport (id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "reporterName TEXT NOT NULL, familyEmail TEXT, address TEXT NOT "
            "NULL, damageType TEXT NOT NULL, description TEXT NOT NULL, "
            "status TEXT NOT NULL CHECK (status IN ('WAITING_FOR_VALIDATION',"
            "'NEW','IN_REVIEW')), hasDamagePhotos INTEGER NOT NULL DEFAULT 0, "
            "hasEngineerReport INTEGER NOT NULL DEFAULT 0, eligibilityChecked "
            "INTEGER NOT NULL DEFAULT 0, apartmentCount INTEGER NOT NULL "
            "DEFAULT 0, hasSocialApproval INTEGER NOT NULL DEFAULT 0, "
            "returnHomePackageFilename TEXT, rehabilitationStatus TEXT NOT "
            "NULL DEFAULT 'IN_PROGRESS' CHECK (rehabilitationStatus IN "
            "('IN_PROGRESS','COMPLETED')))"
        )
        for number, address in enumerate(
            [
                f"Street 1, {JERUSALEM}",
                f"Street 2, {SAFED}",
                "Street 3, Nowhere",
                f"Street 4, {JERUSALEM} ",
            ],
            start=1,
        ):
            connection.execute(
                "INSERT INTO DamageReport (reporterName, address, damageType, "
                "description, status) VALUES (?, ?, 'X', 'Y', 'NEW')",
                (f"R{number}", address),
            )
        connection.commit()
        connection.close()

        original_path = self.database.DATABASE_PATH
        self.database.DATABASE_PATH = legacy_path
        try:
            self.database.init_db()
            connection = self.database.get_connection()
            try:
                user_columns = {
                    row[1] for row in connection.execute("PRAGMA table_info(User)")
                }
                assigned = [
                    row[0]
                    for row in connection.execute(
                        "SELECT Settlement.name FROM DamageReport LEFT JOIN "
                        "Settlement ON Settlement.id = DamageReport.settlementId "
                        "ORDER BY DamageReport.id"
                    )
                ]
            finally:
                connection.close()
        finally:
            self.database.DATABASE_PATH = original_path
        self.assertIn("settlementId", user_columns)
        self.assertEqual(assigned, [JERUSALEM, SAFED, None, JERUSALEM])

    # ----------------------------------------------------------------- lists
    async def test_municipality_list_contains_only_own_settlement(self) -> None:
        def ids(response):
            self.assertEqual(response.status_code, 200)
            return {report["id"] for report in response.json()}

        both = {self.jer_building, self.safed_building}
        self.assertEqual(ids(await self.jer.get("/reports")), {self.jer_building})
        self.assertEqual(ids(await self.safed.get("/reports")), {self.safed_building})
        self.assertEqual(ids(await self.ministry.get("/reports")), both)
        self.assertEqual(ids(await self.appraiser.get("/reports")), both)
        # a municipality user with no settlement sees nothing (fail closed)
        self.assertEqual(ids(await self.nowhere.get("/reports")), set())

    async def test_anonymous_requests_are_rejected(self) -> None:
        for method, url in (
            ("GET", "/reports"),
            ("GET", f"/reports/{self.jer_building}"),
            ("GET", f"/buildings/{self.jer_building}/activity"),
            ("GET", "/notifications"),
        ):
            response = await self.anonymous.request(method, url)
            self.assertEqual(response.status_code, 401, (method, url))

    # ------------------------------------------------------ reading a building
    async def test_direct_read_of_other_settlement_is_blocked(self) -> None:
        own = await self.jer.get(f"/reports/{self.jer_building}")
        self.assertEqual(own.status_code, 200)
        other = await self.jer.get(f"/reports/{self.safed_building}")
        self.assertEqual(other.status_code, 403)
        self.assertNotIn("Reporter 2", other.text)
        self.assertEqual((await self.jer.get("/reports/9999")).status_code, 404)
        self.assertEqual(
            (await self.nowhere.get(f"/reports/{self.jer_building}")).status_code,
            403,
        )
        for client in (self.ministry, self.appraiser):
            for building in (self.jer_building, self.safed_building):
                response = await client.get(f"/reports/{building}")
                self.assertEqual(response.status_code, 200)

    # ---------------------------------------------------- changing a building
    async def test_every_write_on_other_settlement_is_blocked_and_not_logged(
        self,
    ) -> None:
        target = self.safed_building
        before_row = self.query("SELECT * FROM DamageReport WHERE id = ?", (target,))
        activity_before = self.activity_count()

        attempts = [
            ("PATCH", f"/reports/{target}/family-email",
             {"familyEmail": "hacker@example.com"}),
            ("PATCH", f"/reports/{target}/readiness",
             {"hasDamagePhotos": True, "apartmentCount": 9}),
            ("PATCH", f"/reports/{target}/status", {"status": "IN_REVIEW"}),
            ("GET", f"/buildings/{target}/local-authority-approval", None),
            ("PUT", f"/buildings/{target}/local-authority-approval", APPROVAL),
            ("GET", f"/buildings/{target}/activity", None),
            ("POST", f"/buildings/{target}/return-home-package", None),
            ("POST", "/return-home-package-jobs", {"buildingIds": [target]}),
            # FIX: "/notifications/send" was removed from this list. No sprint
            # requires a login for sending (the server calls it itself).
        ]
        for method, url, body in attempts:
            response = await self.jer.request(method, url, json=body)
            self.assertEqual(response.status_code, 403, (method, url))
            self.assertIn("detail", response.json())

        self.assertEqual(
            self.query("SELECT * FROM DamageReport WHERE id = ?", (target,)),
            before_row,
        )
        self.assertEqual(
            self.query("SELECT COUNT(*) FROM LocalAuthorityApproval")[0][0], 0
        )
        self.assertEqual(
            self.query("SELECT COUNT(*) FROM ReturnHomePackageJob")[0][0], 0
        )
        self.assertEqual(self.activity_count(), activity_before)

    async def test_allowed_write_on_own_settlement_is_logged_once(self) -> None:
        before = self.activity_count()
        response = await self.jer.put(
            f"/buildings/{self.jer_building}/local-authority-approval",
            json=APPROVAL,
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.activity_count(), before + 1)
        history = await self.jer.get(f"/buildings/{self.jer_building}/activity")
        self.assertEqual(history.status_code, 200)
        self.assertEqual(history.json()[0]["userId"], self.ids["jer"])
        family = await self.jer.patch(
            f"/reports/{self.jer_building}/family-email",
            json={"familyEmail": "new@example.com"},
        )
        self.assertEqual(family.status_code, 200)

    async def test_ministry_and_appraiser_still_work_on_every_building(
        self,
    ) -> None:
        for building in (self.jer_building, self.safed_building):
            ministry = await self.ministry.put(
                f"/buildings/{building}/local-authority-approval", json=APPROVAL
            )
            appraiser = await self.appraiser.put(
                f"/buildings/{building}/appraiser-assessment", json=ASSESSMENT
            )
            readiness = await self.appraiser.patch(
                f"/reports/{building}/readiness",
                json={"hasDamagePhotos": True, "apartmentCount": 3},
            )
            self.assertEqual(
                (ministry.status_code, appraiser.status_code, readiness.status_code),
                (200, 200, 200),
            )

    async def test_role_restrictions_are_unchanged(self) -> None:
        # A municipality user is still not an appraiser / ministry user,
        # even inside its own settlement.
        building = self.jer_building
        for method, url, body in (
            ("PUT", f"/buildings/{building}/appraiser-assessment", ASSESSMENT),
            ("GET", f"/buildings/{building}/appraiser-assessment", None),
            ("POST", f"/buildings/{building}/budget-request", None),
        ):
            response = await self.jer.request(method, url, json=body)
            self.assertEqual(response.status_code, 403, (method, url))
        appraiser = await self.appraiser.put(
            f"/buildings/{building}/local-authority-approval", json=APPROVAL
        )
        self.assertEqual(appraiser.status_code, 403)

    # -------------------------------------------------------- creating reports
    async def test_creating_reports_respects_the_settlement(self) -> None:
        payload = {
            "reporterName": "New Reporter",
            "familyEmail": "new@example.com",
            "address": "Some Street 1, Somewhere",
            "damageType": "Structural",
            "description": "d",
        }
        # municipality: always its own settlement, even if none is sent
        created = await self.jer.post("/reports", json=payload)
        self.assertEqual(created.status_code, 200)
        self.assertEqual(created.json()["settlementId"], self.settlement_id(JERUSALEM))
        # ... and never another settlement
        other = await self.jer.post(
            "/reports",
            json={**payload, "reporterName": "Other",
                  "settlementId": self.settlement_id(SAFED)},
        )
        self.assertEqual(other.status_code, 403)
        # no settlement assigned -> cannot create
        none_assigned = await self.nowhere.post(
            "/reports", json={**payload, "reporterName": "Nobody"}
        )
        self.assertEqual(none_assigned.status_code, 403)
        # ministry: explicit id, id derived from the address city, or unknown id
        explicit = await self.ministry.post(
            "/reports",
            json={**payload, "reporterName": "A",
                  "settlementId": self.settlement_id(SAFED)},
        )
        self.assertEqual(explicit.json()["settlementId"], self.settlement_id(SAFED))
        derived = await self.ministry.post(
            "/reports",
            json={**payload, "reporterName": "B", "address": f"Street 7, {JERUSALEM}"},
        )
        self.assertEqual(derived.json()["settlementId"], self.settlement_id(JERUSALEM))
        unknown = await self.ministry.post(
            "/reports", json={**payload, "reporterName": "C", "settlementId": 9999}
        )
        self.assertEqual(unknown.status_code, 422)

    # --------------------------------------------------------------------- jobs
    async def test_bulk_jobs_are_limited_to_the_users_settlement(self) -> None:
        with patch(
            "backend.app.domains.buildings.router.process_return_home_package_job"
        ):
            mixed = await self.jer.post(
                "/return-home-package-jobs",
                json={"buildingIds": [self.jer_building, self.safed_building]},
            )
            self.assertEqual(mixed.status_code, 403)
            self.assertEqual(
                self.query("SELECT COUNT(*) FROM ReturnHomePackageJob")[0][0], 0
            )
            own = await self.jer.post(
                "/return-home-package-jobs",
                json={"buildingIds": [self.jer_building]},
            )
            self.assertEqual(own.status_code, 202)
            job_id = own.json()["jobId"]
            self.assertEqual(
                (await self.jer.get(f"/return-home-package-jobs/{job_id}")).status_code,
                200,
            )
            self.assertEqual(
                (await self.safed.get(f"/return-home-package-jobs/{job_id}")).status_code,
                403,
            )
            self.assertEqual(
                (await self.ministry.get(f"/return-home-package-jobs/{job_id}")).status_code,
                200,
            )

    # ------------------------------------------------------------ notifications
    async def test_notification_list_is_filtered_for_municipality(self) -> None:
        def record(building_id: int) -> NotificationRecordResponse:
            return NotificationRecordResponse(
                messageId=f"m{building_id}", buildingId=building_id,
                idempotencyKey=str(building_id), buildingAddress="addr",
                email="a@example.com", subject="s", date="2026-12-10",
                time="10:00:00", status="SENT",
            )

        records = [record(self.jer_building), record(self.safed_building)]
        with patch("backend.app.main.get_mock_notifications", return_value=records):
            jer = await self.jer.get("/notifications")
            ministry = await self.ministry.get("/notifications")
            nowhere = await self.nowhere.get("/notifications")
        self.assertEqual([r["buildingId"] for r in jer.json()], [self.jer_building])
        self.assertEqual(len(ministry.json()), 2)
        self.assertEqual(nowhere.json(), [])


if __name__ == "__main__":
    unittest.main()
