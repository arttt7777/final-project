"""
HTTP-тесты расширения «Отчёт по загрузке». Как и приёмочные, работают с
сервисом как с чёрным ящиком (BASE_URL) и в интернет не ходят.

Каждый тест берёт свою неделю в далёком будущем: так сохранённые отчёты
не пересекаются по периодам ни между тестами, ни между запусками.
"""

from __future__ import annotations

import random
from datetime import date, datetime, time, timedelta
from typing import Any

import pytest

from tests.acceptance.conftest import MSK, assert_error_shape, idem

pytestmark = pytest.mark.asyncio

PATH = "/utilization-reports"


def random_monday() -> date:
    """Понедельник в 2080–2099 годах: будний день и уникальный период."""
    day = date(2080, 1, 1) + timedelta(weeks=random.randrange(0, 1000))
    return day - timedelta(days=day.weekday())


def booking(resource_id: int, day: date, hour: int, minutes: int) -> dict[str, Any]:
    starts = datetime.combine(day, time(hour, 0), tzinfo=MSK)
    return {
        "resource_id": resource_id,
        "starts_at": starts.isoformat(),
        "ends_at": (starts + timedelta(minutes=minutes)).isoformat(),
    }


def row_for(body: dict[str, Any], resource_id: int) -> dict[str, Any]:
    return next(r for r in body["rows"] if r["resource_id"] == resource_id)


async def book(client, resource_id: int, day: date, hour: int, minutes: int) -> dict:
    response = await client.post(
        "/bookings", json=booking(resource_id, day, hour, minutes), headers=idem()
    )
    assert response.status_code == 201, response.text
    return response.json()


async def test_preview_counts_hours_per_resource(alice, resource):
    monday = random_monday()
    await book(alice, resource["id"], monday, 10, 120)
    await book(alice, resource["id"], monday + timedelta(days=1), 14, 30)

    response = await alice.get(
        f"{PATH}/preview",
        params={
            "date_from": monday.isoformat(),
            "date_to": (monday + timedelta(days=4)).isoformat(),
        },
    )

    assert response.status_code == 200, response.text
    row = row_for(response.json(), resource["id"])
    assert row["bookings_count"] == 2
    assert row["booked_hours"] == 2.5


async def test_booking_on_period_edge_is_clipped(alice, resource):
    # Бронь пн 23:00 – вт 01:00, отчёт только за понедельник: в него входит 1 час.
    monday = random_monday()
    await book(alice, resource["id"], monday, 23, 120)

    response = await alice.get(
        f"{PATH}/preview",
        params={"date_from": monday.isoformat(), "date_to": monday.isoformat()},
    )

    row = row_for(response.json(), resource["id"])
    assert (row["bookings_count"], row["booked_hours"]) == (1, 1.0)


async def test_cancelled_booking_is_not_counted(alice, resource):
    monday = random_monday()
    created = await book(alice, resource["id"], monday, 10, 60)
    cancelled = await alice.post(f"/bookings/{created['id']}/cancel")
    assert cancelled.status_code == 200

    response = await alice.get(
        f"{PATH}/preview",
        params={"date_from": monday.isoformat(), "date_to": monday.isoformat()},
    )

    row = row_for(response.json(), resource["id"])
    assert (row["bookings_count"], row["booked_hours"]) == (0, 0.0)


async def test_admin_saves_snapshot_with_location(admin, alice, resource):
    monday = random_monday()
    await book(alice, resource["id"], monday, 9, 90)

    response = await admin.post(
        PATH, json={"date_from": monday.isoformat(), "date_to": monday.isoformat()}
    )

    assert response.status_code == 201, response.text
    body = response.json()
    assert response.headers["Location"].endswith(f"{PATH}/{body['id']}")
    assert body["status"] == "draft" and body["approved_at"] is None
    assert row_for(body, resource["id"])["booked_hours"] == 1.5


async def test_snapshot_does_not_change_after_new_bookings(admin, alice, resource):
    monday = random_monday()
    period = {"date_from": monday.isoformat(), "date_to": monday.isoformat()}
    saved = (await admin.post(PATH, json=period)).json()

    await book(alice, resource["id"], monday, 10, 60)

    stored = (await admin.get(f"{PATH}/{saved['id']}")).json()
    preview = (await alice.get(f"{PATH}/preview", params=period)).json()
    assert row_for(stored, resource["id"])["booked_hours"] == 0.0
    assert row_for(preview, resource["id"])["booked_hours"] == 1.0


async def test_second_report_for_same_period_is_conflict(admin):
    monday = random_monday()
    period = {
        "date_from": monday.isoformat(),
        "date_to": (monday + timedelta(days=6)).isoformat(),
    }

    first = await admin.post(PATH, json=period)
    assert first.status_code == 201

    second = await admin.post(PATH, json=period)
    assert second.status_code == 409
    assert_error_shape(second.json(), "UTILIZATION_REPORT_EXISTS")


async def test_regular_user_cannot_save_report(alice):
    monday = random_monday()
    response = await alice.post(
        PATH, json={"date_from": monday.isoformat(), "date_to": monday.isoformat()}
    )
    assert response.status_code == 403
    assert_error_shape(response.json(), "FORBIDDEN")


async def test_approve_only_once(admin):
    monday = random_monday()
    period = {"date_from": monday.isoformat(), "date_to": monday.isoformat()}
    report = (await admin.post(PATH, json=period)).json()

    approved = await admin.post(f"{PATH}/{report['id']}/approve")
    assert approved.status_code == 200
    assert approved.json()["status"] == "approved"
    assert approved.json()["approved_at"] is not None

    again = await admin.post(f"{PATH}/{report['id']}/approve")
    assert again.status_code == 409
    assert_error_shape(again.json(), "REPORT_ALREADY_APPROVED")


async def test_approved_report_cannot_be_deleted(admin):
    monday = random_monday()
    period = {"date_from": monday.isoformat(), "date_to": monday.isoformat()}
    report = (await admin.post(PATH, json=period)).json()
    await admin.post(f"{PATH}/{report['id']}/approve")

    response = await admin.delete(f"{PATH}/{report['id']}")
    assert response.status_code == 409
    assert_error_shape(response.json(), "REPORT_APPROVED")


async def test_draft_is_deleted_and_period_freed(admin):
    monday = random_monday()
    period = {"date_from": monday.isoformat(), "date_to": monday.isoformat()}
    report = (await admin.post(PATH, json=period)).json()

    deleted = await admin.delete(f"{PATH}/{report['id']}")
    assert deleted.status_code == 204

    missing = await admin.get(f"{PATH}/{report['id']}")
    assert missing.status_code == 404
    assert_error_shape(missing.json(), "NOT_FOUND")

    again = await admin.post(PATH, json=period)
    assert again.status_code == 201


@pytest.mark.parametrize(
    ("days_from", "days_to"),
    [pytest.param(3, 1, id="end-before-start"), pytest.param(0, 400, id="longer-than-year")],
)
async def test_invalid_period_is_422(alice, days_from, days_to):
    monday = random_monday()
    response = await alice.get(
        f"{PATH}/preview",
        params={
            "date_from": (monday + timedelta(days=days_from)).isoformat(),
            "date_to": (monday + timedelta(days=days_to)).isoformat(),
        },
    )
    assert response.status_code == 422
    body = response.json()
    assert_error_shape(body, "VALIDATION_ERROR")
    assert body["error"]["details"][0]["field"] == "date_to"
