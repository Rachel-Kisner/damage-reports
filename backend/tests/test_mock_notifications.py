import asyncio
import csv
import socket
import smtplib
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import httpx

from backend.app import database
from backend.app.main import app
from backend.app.services import mock_notification_service
from backend.tests.auth_test_helpers import authenticate_test_client  # SPRINT 3 - NEW


class MockNotificationApiTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        temporary_root = Path(self.temporary_directory.name)
        self.log_path = temporary_root / "notifications.csv"
        self.previous_database_path = database.DATABASE_PATH
        database.DATABASE_PATH = temporary_root / "damage_reports.db"
        database.init_db()
        self.log_path_patcher = patch.object(
            mock_notification_service,
            "NOTIFICATION_LOG_PATH",
            self.log_path,
        )
        self.log_path_patcher.start()
        mock_notification_service.set_notification_mode("SUCCESS")

    async def asyncSetUp(self) -> None:
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
        )
        # SPRINT 3 - NEW: the notification endpoints now require a login.
        await authenticate_test_client(self, self.client, database)

    async def asyncTearDown(self) -> None:
        await self.client.aclose()
        self.log_path_patcher.stop()
        database.DATABASE_PATH = self.previous_database_path
        self.temporary_directory.cleanup()

    def read_rows(self) -> tuple[list[str] | None, list[dict[str, str]]]:
        with self.log_path.open(encoding="utf-8", newline="") as log_file:
            reader = csv.DictReader(log_file)
            return reader.fieldnames, list(reader)

    def add_building(self, building_id: int, address: str) -> None:
        connection = database.get_connection()
        try:
            connection.execute(
                """
                INSERT INTO DamageReport (
                    id, reporterName, address, damageType, description, status
                )
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    building_id,
                    "Test Reporter",
                    address,
                    "Structural",
                    "Test report",
                    "NEW",
                ),
            )
            connection.commit()
        finally:
            connection.close()

    def write_notification_rows(self, rows: list[dict[str, str]]) -> None:
        fieldnames = [
            "date",
            "time",
            "messageId",
            "buildingId",
            "email",
            "subject",
            "status",
        ]
        with self.log_path.open(
            "w",
            encoding="utf-8",
            newline="",
        ) as log_file:
            writer = csv.DictWriter(log_file, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(rows)

    # FIX - NEW: the background package job calls this endpoint without a
    # user session, so sending must not require a login.
    async def test_send_without_login_succeeds(self) -> None:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
        ) as anonymous_client:
            response = await anonymous_client.post(
                "/notifications/send",
                json={
                    "buildingId": 321,
                    "idempotencyKey": "321",
                    "email": "family@example.com",
                    "subject": "Return Home Approval",
                    "body": "Notification body",
                },
            )
            listing = await anonymous_client.get("/notifications")

        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["status"], "SENT")
        # Viewing the notifications still requires a login.
        self.assertEqual(listing.status_code, 401)

    async def test_valid_request_returns_sent_and_logs_one_complete_row(
        self,
    ) -> None:
        request = {
            "buildingId": 123,
            "idempotencyKey": "123",
            "email": "family@example.com",
            "subject": "Return Home Approval, Example Address",
            "body": "Notification body",
        }

        with (
            patch.object(smtplib, "SMTP") as smtp,
            patch.object(socket, "create_connection") as connect,
        ):
            response = await self.client.post(
                "/notifications/send",
                json=request,
            )

        self.assertEqual(response.status_code, 200)
        response_body = response.json()
        self.assertEqual(response_body["status"], "SENT")
        self.assertTrue(response_body["messageId"])
        smtp.assert_not_called()
        connect.assert_not_called()

        fieldnames, rows = self.read_rows()
        self.assertEqual(
            fieldnames,
            [
                "date",
                "time",
                "messageId",
                "buildingId",
                "email",
                "subject",
                "status",
            ],
        )
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["messageId"], response_body["messageId"])
        self.assertEqual(row["buildingId"], "123")
        self.assertEqual(row["email"], request["email"])
        self.assertEqual(row["subject"], request["subject"])
        self.assertEqual(row["status"], "SENT")
        datetime.strptime(row["date"], "%Y-%m-%d")
        datetime.strptime(row["time"], "%H:%M:%S")

    async def test_idempotency_key_is_required_and_must_match_building_id(
        self,
    ) -> None:
        request = {
            "buildingId": 123,
            "email": "family@example.com",
            "subject": "Notification",
            "body": "Notification body",
        }

        missing_key_response = await self.client.post(
            "/notifications/send",
            json=request,
        )
        mismatched_key_response = await self.client.post(
            "/notifications/send",
            json={**request, "idempotencyKey": "124"},
        )

        self.assertEqual(missing_key_response.status_code, 422)
        self.assertEqual(mismatched_key_response.status_code, 422)
        self.assertFalse(self.log_path.exists())

    async def test_successful_request_with_same_key_is_not_sent_or_logged_again(
        self,
    ) -> None:
        request = {
            "buildingId": 123,
            "idempotencyKey": "123",
            "email": "family@example.com",
            "subject": "Notification",
            "body": "Notification body",
        }

        with patch.object(
            mock_notification_service,
            "_notification_behavior",
            wraps=mock_notification_service._notification_behavior,
        ) as behavior:
            first = await self.client.post("/notifications/send", json=request)
            second = await self.client.post("/notifications/send", json=request)

        self.assertEqual(first.json()["status"], "SENT")
        self.assertEqual(second.json()["status"], "ALREADY_SENT")
        self.assertEqual(
            second.json()["messageId"],
            first.json()["messageId"],
        )
        behavior.assert_called_once_with(123)
        _, rows = self.read_rows()
        self.assertEqual(len(rows), 1)

    async def test_separate_requests_have_unique_message_ids_and_one_row_each(
        self,
    ) -> None:
        first_response = await self.client.post(
            "/notifications/send",
            json={
                "buildingId": 1,
                "idempotencyKey": "1",
                "email": "first@example.com",
                "subject": "First",
                "body": "First body",
            },
        )
        second_response = await self.client.post(
            "/notifications/send",
            json={
                "buildingId": 2,
                "idempotencyKey": "2",
                "email": "second@example.com",
                "subject": "Second",
                "body": "Second body",
            },
        )

        first_message_id = first_response.json()["messageId"]
        second_message_id = second_response.json()["messageId"]
        self.assertNotEqual(first_message_id, second_message_id)
        _, rows = self.read_rows()
        self.assertEqual(len(rows), 2)
        self.assertEqual(
            {row["messageId"] for row in rows},
            {first_message_id, second_message_id},
        )

    async def test_notification_mode_can_be_changed_and_reported(self) -> None:
        response = await self.client.put(
            "/notifications/mode",
            json={"mode": "ALWAYS_FAIL"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"mode": "ALWAYS_FAIL"})
        get_response = await self.client.get("/notifications/mode")
        self.assertEqual(get_response.json(), {"mode": "ALWAYS_FAIL"})

    async def test_response_lost_timeout_logs_sent_before_delaying_response(
        self,
    ) -> None:
        mode_response = await self.client.put(
            "/notifications/mode",
            json={"mode": "RESPONSE_LOST_TIMEOUT"},
        )
        self.assertEqual(mode_response.status_code, 200)
        self.assertEqual(
            mode_response.json(),
            {"mode": "RESPONSE_LOST_TIMEOUT"},
        )

        def verify_notification_is_logged(delay_seconds: float) -> None:
            self.assertGreater(delay_seconds, 30)
            _, rows = self.read_rows()
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["status"], "SENT")
            raise socket.timeout("notification response timed out")

        with patch.object(
            mock_notification_service.time,
            "sleep",
            side_effect=verify_notification_is_logged,
        ) as sleep:
            with self.assertRaises(socket.timeout):
                await self.client.post(
                    "/notifications/send",
                    json={
                        "buildingId": 123,
                        "idempotencyKey": "123",
                        "email": "family@example.com",
                        "subject": "Response lost test",
                        "body": "Notification body",
                    },
                )
        sleep.assert_called_once_with(
            mock_notification_service.RESPONSE_LOST_TIMEOUT_SECONDS
        )

        retry_response = await self.client.post(
            "/notifications/send",
            json={
                "buildingId": 123,
                "idempotencyKey": "123",
                "email": "family@example.com",
                "subject": "Response lost test",
                "body": "Notification body",
            },
        )

        self.assertEqual(retry_response.json()["status"], "ALREADY_SENT")
        _, rows = self.read_rows()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["status"], "SENT")

    async def test_always_fail_logs_failed_requests(self) -> None:
        await self.client.put(
            "/notifications/mode",
            json={"mode": "ALWAYS_FAIL"},
        )

        response = await self.client.post(
            "/notifications/send",
            json={
                "buildingId": 123,
                "idempotencyKey": "123",
                "email": "family@example.com",
                "subject": "Failed notification",
                "body": "Notification body",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "FAILED")
        _, rows = self.read_rows()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["status"], "FAILED")

    async def test_fail_first_attempt_only_fails_first_request(self) -> None:
        await self.client.put(
            "/notifications/mode",
            json={"mode": "FAIL_FIRST_ATTEMPT"},
        )
        request = {
            "buildingId": 123,
            "idempotencyKey": "123",
            "email": "family@example.com",
            "subject": "Notification",
            "body": "Notification body",
        }

        first = await self.client.post("/notifications/send", json=request)
        second = await self.client.post("/notifications/send", json=request)

        self.assertEqual(first.json()["status"], "FAILED")
        self.assertEqual(second.json()["status"], "SENT")
        _, rows = self.read_rows()
        self.assertEqual(
            [row["status"] for row in rows],
            ["FAILED", "SENT"],
        )
        duplicate = await self.client.post("/notifications/send", json=request)
        self.assertEqual(duplicate.json()["status"], "ALREADY_SENT")
        _, rows = self.read_rows()
        self.assertEqual([row["status"] for row in rows], ["FAILED", "SENT"])

    async def test_fail_first_attempt_retries_independently_for_each_building(
        self,
    ) -> None:
        await self.client.put(
            "/notifications/mode",
            json={"mode": "FAIL_FIRST_ATTEMPT"},
        )
        base_request = {
            "email": "family@example.com",
            "subject": "Notification",
            "body": "Notification body",
        }

        responses = []
        for building_id in (123, 124):
            request = {
                **base_request,
                "buildingId": building_id,
                "idempotencyKey": str(building_id),
            }
            responses.append(
                await self.client.post("/notifications/send", json=request)
            )
            responses.append(
                await self.client.post("/notifications/send", json=request)
            )

        self.assertEqual(
            [response.json()["status"] for response in responses],
            ["FAILED", "SENT", "FAILED", "SENT"],
        )
        _, rows = self.read_rows()
        self.assertEqual(
            [(row["buildingId"], row["status"]) for row in rows],
            [
                ("123", "FAILED"),
                ("123", "SENT"),
                ("124", "FAILED"),
                ("124", "SENT"),
            ],
        )
        self.assertEqual(len(rows), 4)
        self.assertEqual(
            len({row["messageId"] for row in rows}),
            4,
        )

    async def test_changing_notification_mode_resets_fail_first_tracking(
        self,
    ) -> None:
        request = {
            "buildingId": 123,
            "idempotencyKey": "123",
            "email": "family@example.com",
            "subject": "Notification",
            "body": "Notification body",
        }

        await self.client.put(
            "/notifications/mode",
            json={"mode": "FAIL_FIRST_ATTEMPT"},
        )
        first = await self.client.post("/notifications/send", json=request)
        await self.client.put(
            "/notifications/mode",
            json={"mode": "SUCCESS"},
        )
        success = await self.client.post(
            "/notifications/send",
            json={**request, "buildingId": 124, "idempotencyKey": "124"},
        )
        await self.client.put(
            "/notifications/mode",
            json={"mode": "FAIL_FIRST_ATTEMPT"},
        )
        after_mode_change = await self.client.post(
            "/notifications/send",
            json=request,
        )

        self.assertEqual(first.json()["status"], "FAILED")
        self.assertEqual(success.json()["status"], "SENT")
        self.assertEqual(after_mode_change.json()["status"], "FAILED")

    async def test_concurrent_requests_write_one_row_per_request(self) -> None:
        requests = [
            {
                "buildingId": building_id,
                "idempotencyKey": str(building_id),
                "email": f"family{building_id}@example.com",
                "subject": f"Approval {building_id}, ready",
                "body": f"Notification body {building_id}",
            }
            for building_id in range(20, 40)
        ]
        responses = await asyncio.gather(
            *(
                self.client.post("/notifications/send", json=request)
                for request in requests
            )
        )

        self.assertTrue(all(response.status_code == 200 for response in responses))
        message_ids = [response.json()["messageId"] for response in responses]
        self.assertEqual(len(set(message_ids)), len(requests))

        _, rows = self.read_rows()
        self.assertEqual(len(rows), len(requests))
        self.assertEqual(
            {row["messageId"] for row in rows},
            set(message_ids),
        )
        self.assertEqual(
            {row["buildingId"] for row in rows},
            {str(request["buildingId"]) for request in requests},
        )
        self.assertTrue(all(row["status"] == "SENT" for row in rows))

    async def test_get_notifications_returns_csv_rows_with_building_addresses(
        self,
    ) -> None:
        self.add_building(123, "123 Main Street")
        self.add_building(124, "124 Oak Avenue")
        self.write_notification_rows(
            [
                {
                    "date": "2026-12-01",
                    "time": "10:15:30",
                    "messageId": "message-123",
                    "buildingId": "123",
                    "email": "one@example.com",
                    "subject": "First approval",
                    "status": "SENT",
                },
                {
                    "date": "2026-12-01",
                    "time": "10:16:30",
                    "messageId": "message-124",
                    "buildingId": "124",
                    "email": "two@example.com",
                    "subject": "Second approval",
                    "status": "SENT",
                },
            ]
        )
        csv_before = self.log_path.read_bytes()

        response = await self.client.get("/notifications")

        self.assertEqual(response.status_code, 200)
        records = response.json()
        self.assertEqual(len(records), 2)
        self.assertEqual(
            set(records[0]),
            {
                "messageId",
                "buildingId",
                "idempotencyKey",
                "buildingAddress",
                "email",
                "subject",
                "date",
                "time",
                "status",
            },
        )
        self.assertEqual(
            records,
            [
                {
                    "messageId": "message-123",
                    "buildingId": 123,
                    "idempotencyKey": "123",
                    "buildingAddress": "123 Main Street",
                    "email": "one@example.com",
                    "subject": "First approval",
                    "date": "2026-12-01",
                    "time": "10:15:30",
                    "status": "SENT",
                },
                {
                    "messageId": "message-124",
                    "buildingId": 124,
                    "idempotencyKey": "124",
                    "buildingAddress": "124 Oak Avenue",
                    "email": "two@example.com",
                    "subject": "Second approval",
                    "date": "2026-12-01",
                    "time": "10:16:30",
                    "status": "SENT",
                },
            ],
        )
        self.assertEqual(self.log_path.read_bytes(), csv_before)

    async def test_get_notifications_returns_empty_without_creating_or_changing_log(
        self,
    ) -> None:
        missing_log_response = await self.client.get("/notifications")

        self.assertEqual(missing_log_response.status_code, 200)
        self.assertEqual(missing_log_response.json(), [])
        self.assertFalse(self.log_path.exists())

        self.log_path.touch()
        empty_csv_before = self.log_path.read_bytes()
        empty_log_response = await self.client.get("/notifications")

        self.assertEqual(empty_log_response.status_code, 200)
        self.assertEqual(empty_log_response.json(), [])
        self.assertEqual(self.log_path.read_bytes(), empty_csv_before)
