import argparse
import asyncio
import json
import os
from http.cookiejar import CookieJar
from collections.abc import Awaitable, Callable
from urllib.request import (
    HTTPCookieProcessor,
    Request,
    build_opener,
)


DEFAULT_BASE_URL = "http://127.0.0.1:8000"
SAMPLE_REPORTER_PREFIX = "Sprint 1 Sample Building "
SAMPLE_BUILDING_COUNT = 20
ELIGIBLE_SAMPLE_COUNT = 10

JsonRequester = Callable[
    [str, str, dict[str, object] | None],
    Awaitable[object],
]

_HTTP_OPENER = build_opener(HTTPCookieProcessor(CookieJar()))


def _sample_buildings() -> list[dict[str, object]]:
    return [
        {
            "reporterName": f"{SAMPLE_REPORTER_PREFIX}{number:02d}",
            "familyEmail": f"family.sample{number:02d}@example.com",
            "address": f"Sample Street {number:02d}, Sample City",
            "damageType": "Structural",
            "description": "Development sample building.",
            "eligible": number <= ELIGIBLE_SAMPLE_COUNT,
        }
        for number in range(1, SAMPLE_BUILDING_COUNT + 1)
    ]


def _request_json_sync(
    method: str,
    url: str,
    payload: dict[str, object] | None,
) -> object:
    headers = {"Accept": "application/json"}
    body = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(payload).encode("utf-8")

    request = Request(url, data=body, headers=headers, method=method)
    with _HTTP_OPENER.open(request, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))


async def _request_json(
    method: str,
    url: str,
    payload: dict[str, object] | None,
) -> object:
    return await asyncio.to_thread(_request_json_sync, method, url, payload)


def _as_reports(response: object) -> list[dict[str, object]]:
    if not isinstance(response, list) or any(
        not isinstance(report, dict) for report in response
    ):
        raise RuntimeError("The reports API returned an unexpected response.")
    return response


def _assert_existing_seed_is_complete(
    existing_reports: list[dict[str, object]],
    sample_buildings: list[dict[str, object]],
) -> bool:
    sample_names = {
        str(building["reporterName"]) for building in sample_buildings
    }
    seed_reports = [
        report
        for report in existing_reports
        if isinstance(report.get("reporterName"), str)
        and str(report["reporterName"]).startswith(SAMPLE_REPORTER_PREFIX)
    ]

    if not seed_reports:
        return False

    existing_by_name = {
        str(report["reporterName"]): report for report in seed_reports
    }
    if len(seed_reports) != SAMPLE_BUILDING_COUNT or set(existing_by_name) != sample_names:
        raise RuntimeError(
            "A partial or inconsistent sample seed already exists; "
            "refusing to modify existing buildings."
        )

    for building in sample_buildings:
        existing = existing_by_name[str(building["reporterName"])]
        for field in (
            "reporterName",
            "familyEmail",
            "address",
            "damageType",
            "description",
        ):
            if existing.get(field) != building[field]:
                raise RuntimeError(
                    "The existing sample seed does not match the expected "
                    "records; refusing to modify existing buildings."
                )
        if existing.get("returnHomePackageEligible") is not building["eligible"]:
            raise RuntimeError(
                "The existing sample seed has unexpected eligibility; "
                "refusing to modify existing buildings."
            )

    return True


async def seed_sample_buildings(
    base_url: str = DEFAULT_BASE_URL,
    requester: JsonRequester = _request_json,
) -> int:
    base_url = base_url.rstrip("/")
    username = os.getenv("DAMAGE_REPORT_SEED_USERNAME")
    password = os.getenv("DAMAGE_REPORT_SEED_PASSWORD")
    if not username or not password:
        raise RuntimeError(
            "DAMAGE_REPORT_SEED_USERNAME and "
            "DAMAGE_REPORT_SEED_PASSWORD must be configured"
        )

    login_response = await requester(
        "POST",
        f"{base_url}/auth/login",
        {"username": username, "password": password},
    )
    if not isinstance(login_response, dict) or not isinstance(
        login_response.get("id"),
        int,
    ):
        raise RuntimeError("The login API did not return an authenticated user.")

    sample_buildings = _sample_buildings()
    existing_reports = _as_reports(
        await requester("GET", f"{base_url}/reports", None)
    )

    if _assert_existing_seed_is_complete(existing_reports, sample_buildings):
        return 0

    existing_keys = {
        (
            report.get("reporterName"),
            report.get("address"),
            report.get("damageType"),
        )
        for report in existing_reports
    }
    sample_keys = {
        (
            building["reporterName"],
            building["address"],
            building["damageType"],
        )
        for building in sample_buildings
    }
    if existing_keys.intersection(sample_keys):
        raise RuntimeError(
            "A sample building identity already exists; refusing to create "
            "duplicates or modify existing buildings."
        )

    existing_ids = {report.get("id") for report in existing_reports}
    created_by_name: dict[str, dict[str, object]] = {}
    for building in sample_buildings:
        payload = {
            key: value
            for key, value in building.items()
            if key != "eligible"
        }
        created = await requester("POST", f"{base_url}/reports", payload)
        if not isinstance(created, dict) or not isinstance(created.get("id"), int):
            raise RuntimeError("The reports API returned an invalid created report.")
        created_by_name[str(building["reporterName"])] = created

    for building in sample_buildings[:ELIGIBLE_SAMPLE_COUNT]:
        building_id = created_by_name[str(building["reporterName"])]["id"]
        await requester(
            "PATCH",
            f"{base_url}/reports/{building_id}/readiness",
            {
                "hasDamagePhotos": True,
                "hasEngineerReport": True,
                "eligibilityChecked": True,
                "apartmentCount": 8,
                "hasSocialApproval": False,
            },
        )
        await requester(
            "POST",
            f"{base_url}/buildings/{building_id}/budget-request",
            None,
        )
        # The rehabilitation statuses are part of the report status flow
        for status in (
            "NEW", "IN_REVIEW", "IN_REHABILITATION", "REHABILITATION_COMPLETED"
        ):
            await requester(
                "PATCH",
                f"{base_url}/reports/{building_id}/status",
                {"status": status},
            )

    verified_reports = _as_reports(
        await requester("GET", f"{base_url}/reports", None)
    )
    expected_by_name = {
        str(building["reporterName"]): building
        for building in sample_buildings
    }
    verified_sample_reports = [
        report
        for report in verified_reports
        if isinstance(report.get("reporterName"), str)
        and str(report["reporterName"]).startswith(SAMPLE_REPORTER_PREFIX)
    ]
    verified_by_name = {
        str(report["reporterName"]): report
        for report in verified_sample_reports
        if report.get("reporterName") in expected_by_name
    }
    if (
        len(verified_sample_reports) != SAMPLE_BUILDING_COUNT
        or set(verified_by_name) != set(expected_by_name)
    ):
        raise RuntimeError("The seed run did not create exactly 20 sample buildings.")

    sample_reports = verified_sample_reports
    if any(report.get("id") in existing_ids for report in sample_reports):
        raise RuntimeError("A sample building existed before this seed run.")

    for reporter_name, building in expected_by_name.items():
        report = verified_by_name[reporter_name]
        if report.get("familyEmail") != building["familyEmail"]:
            raise RuntimeError("A sample building has an unexpected Family Email.")
        if report.get("returnHomePackageEligible") is not building["eligible"]:
            raise RuntimeError(
                "Sample eligibility does not match the existing API rules."
            )

    eligible_count = sum(
        report.get("returnHomePackageEligible") is True
        for report in sample_reports
    )
    ineligible_count = sum(
        report.get("returnHomePackageEligible") is False
        for report in sample_reports
    )
    if (
        len(sample_reports) != SAMPLE_BUILDING_COUNT
        or eligible_count != ELIGIBLE_SAMPLE_COUNT
        or ineligible_count != SAMPLE_BUILDING_COUNT - ELIGIBLE_SAMPLE_COUNT
    ):
        raise RuntimeError("The sample building counts did not match the plan.")

    return len(sample_reports)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Create the Sprint 1 sample buildings through the existing API."
    )
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL)
    args = parser.parse_args()

    created_count = asyncio.run(seed_sample_buildings(args.base_url))
    if created_count == 0:
        print("The 20 sample buildings already exist and were verified; no changes made.")
    else:
        print(
            f"Created {created_count} sample buildings: "
            f"{ELIGIBLE_SAMPLE_COUNT} eligible and "
            f"{SAMPLE_BUILDING_COUNT - ELIGIBLE_SAMPLE_COUNT} not eligible."
        )


if __name__ == "__main__":
    main()
