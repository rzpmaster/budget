from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app, current_organization_id
from app.models import Category, Organization


@pytest.fixture
def context():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        org = Organization(name="测试家庭")
        session.add(org); session.flush()
        category = Category(organization_id=org.id, name="餐饮")
        session.add(category); session.commit()
        app.dependency_overrides[get_db] = lambda: session
        app.dependency_overrides[current_organization_id] = lambda: org.id
        try:
            yield TestClient(app), category.id
        finally:
            app.dependency_overrides.clear()
    engine.dispose()


def test_optional_months_and_project_total_are_independent(context):
    client, category_id = context
    plan = client.post("/api/v1/plans", json={"year": 2027, "name": "2027 Plan", "status": "active"}).json()
    item = client.post(f"/api/v1/plans/{plan['id']}/items", json={
        "name": "餐饮", "total_amount": "24000", "category_id": category_id
    }).json()
    assert item["allocations"] == []
    allocations = [{"month": month, "amount": "2000"} for month in range(1, 13)]
    assert client.put(f"/api/v1/plan-items/{item['id']}/allocations", json=allocations).status_code == 200
    assert client.put(f"/api/v1/plan-items/{item['id']}/allocations", json=[{"month": 1, "amount": "25000"}]).status_code == 422

    transaction = client.post("/api/v1/transactions", json={
        "merchant_name": "测试餐厅", "amount": "25000", "category_id": category_id,
        "plan_item_id": item["id"], "transaction_at": str(date(2027, 2, 1)),
    })
    assert transaction.status_code == 201
    overview = client.get("/api/v1/plans/overview?year=2027&month=1").json()
    assert Decimal(overview["items"][0]["actual"]) == Decimal(25000)
    assert overview["items"][0]["status"] == "over"
    assert overview["items"][0]["monthly_hint"] == "安排内"


def test_plan_item_can_be_created_with_monthly_allocations(context):
    client, _ = context
    plan = client.post("/api/v1/plans", json={"year": 2033, "name": "2033 Plan"}).json()

    response = client.post(f"/api/v1/plans/{plan['id']}/items", json={
        "name": "进修",
        "total_amount": "12000",
        "allocations": [
            {"month": 3, "amount": "5000"},
            {"month": 9, "amount": "7000"},
        ],
    })

    assert response.status_code == 201
    assert response.json()["allocations"] == [
        {"month": 3, "amount": "5000.0000"},
        {"month": 9, "amount": "7000.0000"},
    ]
    overflow = client.post(f"/api/v1/plans/{plan['id']}/items", json={
        "name": "超额项目",
        "total_amount": "100",
        "allocations": [{"month": 1, "amount": "101"}],
    })
    assert overflow.status_code == 422
    assert all(item["name"] != "超额项目" for item in client.get("/api/v1/plans").json()[0]["items"])


def test_transaction_without_plan_is_kept_unassigned(context):
    client, category_id = context
    response = client.post("/api/v1/transactions", json={
        "merchant_name": "计划外", "amount": "10", "category_id": category_id,
        "transaction_at": "2028-01-02",
    })
    assert response.status_code == 201
    assert response.json()["plan_item_id"] is None


def test_plan_item_can_be_edited_with_version_and_allocation_guard(context):
    client, _ = context
    plan_response = client.post("/api/v1/plans", json={"year": 2029, "name": "2029 Plan"})
    plan = plan_response.json()
    item_response = client.post(f"/api/v1/plans/{plan['id']}/items", json={
        "name": "旅行", "total_amount": "10000"
    })
    item = item_response.json()
    client.put(f"/api/v1/plan-items/{item['id']}/allocations", json=[
        {"month": 7, "amount": "8000"}
    ])
    changed = client.put(f"/api/v1/plan-items/{item['id']}", json={
        "name": "暑期旅行", "total_amount": "12000", "parent_id": None,
        "category_id": None, "color": "#395f6b", "icon": "plane",
        "description": "两人出行", "sort_order": 1, "version": 2,
    })
    assert changed.status_code == 200
    assert changed.json()["name"] == "暑期旅行"
    assert Decimal(changed.json()["total_amount"]) == Decimal(12000)
    assert client.put(f"/api/v1/plan-items/{item['id']}", json={
        **changed.json(), "total_amount": "7000", "version": changed.json()["version"],
    }).status_code == 422


def test_plan_item_can_update_total_and_monthly_allocations_together(context):
    client, _ = context
    plan = client.post("/api/v1/plans", json={"year": 2034, "name": "2034 Plan"}).json()
    item = client.post(f"/api/v1/plans/{plan['id']}/items", json={
        "name": "生活费",
        "total_amount": "36000",
        "allocations": [{"month": month, "amount": "3000"} for month in range(1, 13)],
    }).json()

    changed = client.put(f"/api/v1/plan-items/{item['id']}", json={
        "name": "生活费", "total_amount": "24000", "parent_id": None,
        "category_id": None, "color": item["color"], "icon": item["icon"],
        "description": item["description"], "sort_order": item["sort_order"],
        "version": item["version"],
        "allocations": [{"month": month, "amount": "2000"} for month in range(1, 13)],
    })

    assert changed.status_code == 200
    assert Decimal(changed.json()["total_amount"]) == Decimal(24000)
    assert changed.json()["allocations"] == [
        {"month": month, "amount": "2000.0000"} for month in range(1, 13)
    ]


def test_plan_children_can_be_reordered_and_order_persists(context):
    client, _ = context
    plan = client.post("/api/v1/plans", json={"year": 2033, "name": "2033 Plan"}).json()
    parent = client.post(f"/api/v1/plans/{plan['id']}/items", json={
        "name": "家庭升级", "total_amount": "0",
    }).json()
    children = [client.post(f"/api/v1/plans/{plan['id']}/items", json={
        "name": name, "total_amount": "1000", "parent_id": parent["id"],
    }).json() for name in ["家具", "家电", "装修"]]
    requested_ids = [children[2]["id"], children[0]["id"], children[1]["id"]]

    reordered = client.put(f"/api/v1/plans/{plan['id']}/items/reorder", json={
        "groups": [{"parent_id": parent["id"], "item_ids": requested_ids}],
    })

    assert reordered.status_code == 200
    assert [item["id"] for item in reordered.json()] == requested_ids
    refreshed = client.get("/api/v1/plans").json()
    refreshed_plan = next(item for item in refreshed if item["id"] == plan["id"])
    refreshed_children = [item for item in refreshed_plan["items"] if item["parent_id"] == parent["id"]]
    assert [item["id"] for item in refreshed_children] == requested_ids
    assert [item["sort_order"] for item in refreshed_children] == [0, 1, 2]

    partial = client.put(f"/api/v1/plans/{plan['id']}/items/reorder", json={
        "groups": [{"parent_id": parent["id"], "item_ids": requested_ids[:2]}],
    })
    assert partial.status_code == 422


def test_plan_child_can_move_between_parent_groups(context):
    client, _ = context
    plan = client.post("/api/v1/plans", json={"year": 2034, "name": "2034 Plan"}).json()
    source = client.post(f"/api/v1/plans/{plan['id']}/items", json={
        "name": "来源组", "total_amount": "0",
    }).json()
    target = client.post(f"/api/v1/plans/{plan['id']}/items", json={
        "name": "目标组", "total_amount": "3000",
    }).json()
    moving = client.post(f"/api/v1/plans/{plan['id']}/items", json={
        "name": "可移动项", "total_amount": "1000", "parent_id": source["id"],
    }).json()
    existing = client.post(f"/api/v1/plans/{plan['id']}/items", json={
        "name": "已有项", "total_amount": "1000", "parent_id": target["id"],
    }).json()

    response = client.put(f"/api/v1/plans/{plan['id']}/items/reorder", json={
        "groups": [
            {"parent_id": source["id"], "item_ids": []},
            {"parent_id": target["id"], "item_ids": [moving["id"], existing["id"]]},
        ],
    })

    assert response.status_code == 200
    assert [(item["parent_id"], item["sort_order"]) for item in response.json()] == [
        (target["id"], 0), (target["id"], 1),
    ]


def test_child_budgets_cannot_exceed_parent_total(context):
    client, _ = context
    plan = client.post("/api/v1/plans", json={"year": 2030, "name": "2030 Plan"}).json()
    parent = client.post(f"/api/v1/plans/{plan['id']}/items", json={
        "name": "旅行", "total_amount": "10000"
    }).json()
    first = client.post(f"/api/v1/plans/{plan['id']}/items", json={
        "name": "住宿", "total_amount": "6000", "parent_id": parent["id"]
    })
    assert first.status_code == 201
    second = client.post(f"/api/v1/plans/{plan['id']}/items", json={
        "name": "交通", "total_amount": "4000", "parent_id": parent["id"]
    })
    assert second.status_code == 201
    overflow = client.post(f"/api/v1/plans/{plan['id']}/items", json={
        "name": "门票", "total_amount": "1", "parent_id": parent["id"]
    })
    assert overflow.status_code == 422


def test_blank_parent_total_is_derived_from_children(context):
    client, _ = context
    plan = client.post("/api/v1/plans", json={"year": 2031, "name": "2031 Plan"}).json()
    parent = client.post(f"/api/v1/plans/{plan['id']}/items", json={
        "name": "旅行", "total_amount": "0"
    }).json()
    for name, amount in [("住宿", "6000"), ("交通", "4000")]:
        assert client.post(f"/api/v1/plans/{plan['id']}/items", json={
            "name": name, "total_amount": amount, "parent_id": parent["id"]
        }).status_code == 201
    overview = client.get("/api/v1/plans/overview?year=2031&month=1").json()
    assert Decimal(overview["total_planned"]) == Decimal(10000)
    assert Decimal(overview["items"][0]["total_amount"]) == Decimal(10000)


def test_delete_project_cascades_empty_children_but_preserves_used_projects(context):
    client, category_id = context
    plan = client.post("/api/v1/plans", json={"year": 2032, "name": "2032 Plan"}).json()
    parent = client.post(f"/api/v1/plans/{plan['id']}/items", json={
        "name": "旅行", "total_amount": "0"
    }).json()
    client.post(f"/api/v1/plans/{plan['id']}/items", json={
        "name": "住宿", "total_amount": "6000", "parent_id": parent["id"]
    }).json()
    assert client.delete(f"/api/v1/plan-items/{parent['id']}?version={parent['version']}").status_code == 200
    assert client.get("/api/v1/plans").json()[0]["items"] == []

    used = client.post(f"/api/v1/plans/{plan['id']}/items", json={
        "name": "餐饮", "total_amount": "1000"
    }).json()
    client.post("/api/v1/transactions", json={
        "merchant_name": "餐厅", "amount": "10", "category_id": category_id,
        "plan_item_id": used["id"], "transaction_at": "2032-01-01",
    })
    response = client.delete(f"/api/v1/plan-items/{used['id']}?version={used['version']}")
    assert response.status_code == 409
