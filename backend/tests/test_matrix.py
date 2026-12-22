"""Сводная таблица сроков."""

from datetime import date

import pytest

from app.models import Demand, Role, Task
from tests.factories import assign, auth, link_client, make_company, make_user

pytestmark = pytest.mark.usefixtures("secrets")

DUE = date(2026, 11, 25)


@pytest.fixture
async def world(db):
    admin = await make_user(db, 1, Role.ADMIN)
    first = await make_user(db, 2)
    second = await make_user(db, 3)
    helper = await make_user(db, 4, Role.ASSISTANT)
    payer = await make_user(db, 5, Role.CLIENT)
    alpha = await make_company(db, first, 1, short_name="Альфа")
    beta = await make_company(db, second, 2, short_name="Бета", calendar_start=date(2026, 12, 1))
    await make_company(db, first, 3, short_name="Архив", is_archived=True)
    await assign(db, alpha, helper)
    await link_client(db, alpha, payer)
    return locals()


async def add(db, company, title="РСВ", kind="report", due=DUE, **fields) -> Task:
    values = {"source": "custom", "due_date": due, "original_due_date": due} | fields
    task = Task(company_id=company.id, title=title, kind=kind, **values)
    db.add(task)
    await db.commit()
    return task


async def matrix(client, user, **params) -> dict:
    params = {"from": "2026-11-01", "to": "2026-12-31"} | params
    response = await client.get("/api/matrix", params=params, headers=auth(user))
    assert response.status_code == 200, response.text
    return response.json()


def rule(**fields):
    return {"source": "rule", "rule_code": "rsv", "period_key": "2026-Q3"} | fields


async def test_one_column_for_the_same_deadline(client, db, world):
    alpha, beta = world["alpha"], world["beta"]
    done = await add(db, alpha, status="done", **rule())
    # у второй организации срок перенесён вручную: столбец тот же
    moved = await add(
        db,
        beta,
        **rule(due=date(2026, 11, 27), original_due_date=DUE, due_overridden=True),
    )
    await add(db, alpha, "Налог", "payment", amount_kopecks=100_00)
    await add(db, alpha, "Позже", due=date(2027, 3, 1))

    found = await matrix(client, world["admin"])

    assert [(row["name"], row["entity_type"]) for row in found["companies"]] == [
        ("Альфа", "ooo"),
        ("Бета", "ooo"),
    ]
    assert [(column["title"], column["due_date"]) for column in found["columns"]] == [
        ("РСВ", "2026-11-25"),
        ("Налог", "2026-11-25"),
    ]
    cells = {cell["task_id"]: cell for cell in found["cells"]}
    assert cells[done.id]["column"] == cells[moved.id]["column"]
    assert (cells[done.id]["status"], cells[done.id]["before_start"]) == ("done", False)
    assert cells[moved.id]["due_date"] == "2026-11-27"
    assert found["columns"][0]["due_date"] == "2026-11-25"


async def test_deadlines_before_calendar_start_are_marked(client, db, world):
    task = await add(db, world["beta"], **rule())

    (cell,) = (await matrix(client, world["admin"]))["cells"]

    assert (cell["task_id"], cell["before_start"]) == (task.id, True)


@pytest.mark.parametrize(
    ("user", "companies"),
    [
        ("admin", ["Альфа", "Бета"]),
        ("first", ["Альфа"]),
        ("second", ["Бета"]),
        ("helper", ["Альфа"]),
        ("payer", ["Альфа"]),
    ],
)
async def test_limited_to_accessible(client, db, world, user, companies):
    for company in (world["alpha"], world["beta"]):
        await add(db, company, client_visible=True)
    hidden = await add(db, world["alpha"], "Внутреннее", "other")

    found = await matrix(client, world[user])

    assert [row["name"] for row in found["companies"]] == companies
    assert len(found["cells"]) >= len(companies)
    assert (hidden.id in {cell["task_id"] for cell in found["cells"]}) == (
        "Альфа" in companies and user != "payer"
    )


async def test_own_payments_are_marked(client, db, world):
    alpha = world["alpha"]
    await add(db, alpha, "Аренда", "payment")
    await add(db, alpha, "Налог", "payment", **rule(rule_code="nds_payment"))
    await add(db, alpha, "Свой отчёт", "report")

    found = await matrix(client, world["admin"])

    assert {column["title"]: column["own_payment"] for column in found["columns"]} == {
        "Аренда": True,
        "Налог": False,
        "Свой отчёт": False,
    }


async def test_patents_and_own_payments_go_to_the_common_column(client, db, world):
    company = world["alpha"]
    await add(db, company, "Патент", "payment", **rule(rule_code="patent_payment"))
    await add(db, company, "НДС", "payment", **rule(rule_code="vat"))
    await add(db, company, "Аренда", "payment")

    found = await matrix(client, world["first"])

    assert {column["title"]: column["group"] for column in found["columns"]} == {
        "Патент": "payments",
        "Аренда": "payments",
        "НДС": None,
    }


async def test_demands_are_shown_in_common_columns(client, db, world):
    alpha = world["alpha"]
    demand = Demand(
        company_id=alpha.id,
        knd="1160001",
        doc_date=DUE,
        sent_date=DUE,
        receipt_date=DUE,
        created_by=world["first"].id,
    )
    db.add(demand)
    await db.commit()
    common = {"demand_id": demand.id, "client_visible": False}
    await add(db, alpha, "Уплатить", "payment", demand_step="response", **common)
    await add(db, alpha, "Квитанция", "other", demand_step="receipt", **common)

    found = await matrix(client, world["first"])

    assert {
        column["title"]: (column["group"], column["own_payment"]) for column in found["columns"]
    } == {"Уплатить": ("payments", False), "Квитанция": ("demands", False)}
    assert (await matrix(client, world["payer"]))["columns"] == []


async def test_period_is_checked(client, world):
    headers = auth(world["admin"])
    for params in (
        {"from": "2026-12-01", "to": "2026-11-01"},
        {"from": "2025-01-01", "to": "2026-12-31"},
    ):
        response = await client.get("/api/matrix", params=params, headers=headers)
        assert response.status_code == 422
    assert (await client.get("/api/matrix?from=2026-01-01&to=2026-02-01")).status_code == 401
