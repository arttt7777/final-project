"""
HTTP-тесты расширения «Оборудование». Как и приёмочные, работают с
сервисом как с чёрным ящиком (BASE_URL), в интернет не ходят.
"""

from __future__ import annotations

from uuid import uuid4

import pytest

from tests.acceptance.conftest import assert_error_shape

pytestmark = pytest.mark.asyncio


def unique(name: str) -> str:
    return f"{name}-{uuid4().hex[:8]}"


async def create_equipment(admin, name: str | None = None) -> dict:
    response = await admin.post(
        "/equipment", json={"name": name or unique("Проектор"), "description": "4K"}
    )
    assert response.status_code == 201, response.text
    return response.json()


async def test_admin_creates_equipment_with_location(admin):
    response = await admin.post("/equipment", json={"name": unique("Доска")})

    assert response.status_code == 201, response.text
    body = response.json()
    assert set(body) == {"id", "name", "description", "created_at"}
    assert response.headers["Location"].endswith(f"/equipment/{body['id']}")


async def test_regular_user_cannot_create_equipment(alice):
    response = await alice.post("/equipment", json={"name": unique("ВКС")})
    assert response.status_code == 403
    assert_error_shape(response.json(), "FORBIDDEN")


async def test_duplicate_name_is_conflict_case_insensitive(admin):
    name = unique("Флипчарт")
    await create_equipment(admin, name)

    response = await admin.post("/equipment", json={"name": name.upper()})
    assert response.status_code == 409
    assert_error_shape(response.json(), "EQUIPMENT_NAME_TAKEN")


async def test_attach_and_list_resource_equipment(admin, alice, resource):
    item = await create_equipment(admin)

    attached = await admin.post(
        f"/resources/{resource['id']}/equipment",
        json={"equipment_id": item["id"], "quantity": 2},
    )
    assert attached.status_code == 201, attached.text
    assert attached.json()["quantity"] == 2

    listing = await alice.get(f"/resources/{resource['id']}/equipment")
    assert listing.status_code == 200
    data = listing.json()["data"]
    assert [(d["equipment_id"], d["name"]) for d in data] == [(item["id"], item["name"])]


async def test_attach_twice_is_conflict(admin, resource):
    item = await create_equipment(admin)
    path = f"/resources/{resource['id']}/equipment"

    first = await admin.post(path, json={"equipment_id": item["id"]})
    assert first.status_code == 201

    second = await admin.post(path, json={"equipment_id": item["id"], "quantity": 3})
    assert second.status_code == 409
    assert_error_shape(second.json(), "EQUIPMENT_ALREADY_ATTACHED")


async def test_cannot_delete_equipment_in_use(admin, resource):
    item = await create_equipment(admin)
    await admin.post(
        f"/resources/{resource['id']}/equipment", json={"equipment_id": item["id"]}
    )

    response = await admin.delete(f"/equipment/{item['id']}")
    assert response.status_code == 409
    assert_error_shape(response.json(), "EQUIPMENT_IN_USE")


async def test_detach_then_delete_succeeds(admin, resource):
    item = await create_equipment(admin)
    await admin.post(
        f"/resources/{resource['id']}/equipment", json={"equipment_id": item["id"]}
    )

    detached = await admin.delete(f"/resources/{resource['id']}/equipment/{item['id']}")
    assert detached.status_code == 204

    deleted = await admin.delete(f"/equipment/{item['id']}")
    assert deleted.status_code == 204

    missing = await admin.get(f"/equipment/{item['id']}")
    assert missing.status_code == 404
    assert_error_shape(missing.json(), "NOT_FOUND")


async def test_filter_resources_by_equipment(admin, alice, resource):
    item = await create_equipment(admin)
    other = await admin.post("/resources", json={"name": unique("Room"), "capacity": 2})
    assert other.status_code == 201

    await admin.post(
        f"/resources/{resource['id']}/equipment", json={"equipment_id": item["id"]}
    )

    response = await alice.get(f"/equipment/{item['id']}/resources")
    assert response.status_code == 200
    body = response.json()
    assert [r["id"] for r in body["data"]] == [resource["id"]]
    assert body["pagination"]["total"] == 1


async def test_attach_validation_error(admin, resource):
    response = await admin.post(
        f"/resources/{resource['id']}/equipment",
        json={"equipment_id": 1, "quantity": 0},
    )
    assert response.status_code == 422
    body = response.json()
    assert_error_shape(body, "VALIDATION_ERROR")
    assert body["error"]["details"][0]["field"] == "quantity"


async def test_attach_to_missing_resource_is_404(admin):
    item = await create_equipment(admin)
    response = await admin.post(
        "/resources/99999999/equipment", json={"equipment_id": item["id"]}
    )
    assert response.status_code == 404
    assert_error_shape(response.json(), "NOT_FOUND")
