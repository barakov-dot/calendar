"""Перенос выплаты зарплаты и аванса на следующий рабочий день."""

from datetime import date

import pytest
from sqlalchemy import select

from app.models import Role, Task
from app.services import tasks
from app.services.calendar.workdays import load_missing_years
from app.services.notify.messages import client_reminder
from tests.factories import assign, auth, link_client, make_company, make_user
from tests.rules_helpers import CALENDAR_DIR

pytestmark = pytest.mark.usefixtures("secrets")

FRIDAY = date(2026, 11, 27)


@pytest.fixture
async def world(db, monkeypatch):
    monkeypatch.setattr(tasks, "today", lambda: FRIDAY)
    await load_missing_years(db, CALENDAR_DIR)
    accountant = await make_user(db, 2)
    stranger = await make_user(db, 3)
    helper = await make_user(db, 4, Role.ASSISTANT)
    payer = await make_user(db, 5, Role.CLIENT)
    company = await make_company(db, accountant, advance_day=25, salary_day=10, has_employees=True)
    await assign(db, company, helper)
    await link_client(db, company, payer, can_mark_paid=True)
    return locals()


async def salary(db, company, due=FRIDAY, rule="salary_payment", **fields) -> Task:
    task = Task(
        company_id=company.id,
        source="rule",
        rule_code=rule,
        period_key=str(due),
        kind="payment",
        title="Выплата зарплаты",
        due_date=due,
        original_due_date=due,
        client_visible=True,
        **fields,
    )
    db.add(task)
    await db.commit()
    return task


async def postpone(client, user, task):
    return await client.post(f"/api/tasks/{task.id}/postpone", headers=auth(user))


@pytest.mark.parametrize(
    ("due", "expected"),
    [
        # пятница → понедельник
        (FRIDAY, "2026-11-30"),
        # прошедший срок переносится от сегодняшнего дня
        (date(2026, 11, 25), "2026-11-30"),
        # будущий — от своей даты
        (date(2026, 12, 10), "2026-12-11"),
    ],
)
async def test_moves_to_next_workday(client, db, world, due, expected):
    task = await salary(db, world["company"], due)

    response = await postpone(client, world["accountant"], task)

    body = response.json()
    assert response.status_code == 200, body
    assert (body["due_date"], body["postponed_from"]) == (expected, due.isoformat())


async def test_repeats_keep_first_date_and_can_be_undone(client, db, world):
    company_id = world["company"].id
    # настоящая задача из расписания выплат: зарплата в четверг 10.12
    await tasks.regenerate_company(db, company_id)
    task = await db.scalar(
        select(Task)
        .where(Task.rule_code == "salary_payment", Task.due_date >= date(2026, 12, 1))
        .order_by(Task.due_date)
        .limit(1)
    )
    assert task.due_date == date(2026, 12, 10)
    url = f"/api/tasks/{task.id}"
    headers = auth(world["accountant"])
    await postpone(client, world["accountant"], task)

    again = (await postpone(client, world["accountant"], task)).json()
    # ночная генерация перенос не отменяет
    db.expire_all()
    await tasks.regenerate_company(db, company_id)
    kept = (await client.get(url, headers=headers)).json()
    undone = (await client.patch(url, json={"reset_due": True}, headers=headers)).json()

    assert (again["due_date"], again["postponed_from"]) == ("2026-12-14", "2026-12-10")
    assert (kept["due_date"], kept["status"]) == ("2026-12-14", "planned")
    assert (undone["due_date"], undone["postponed_from"], undone["due_overridden"]) == (
        "2026-12-10",
        None,
        False,
    )


async def test_client_sees_new_date_and_note(client, db, world):
    task = await salary(db, world["company"])
    await postpone(client, world["accountant"], task)

    found = await client.get(f"/api/tasks/{task.id}", headers=auth(world["payer"]))

    assert found.json()["postponed_from"] == "2026-11-27"
    await db.refresh(task)
    text = client_reminder(task, world["company"], date(2026, 11, 30))
    assert "Срок перенесён с 27.11" in text and "сегодня" in text


@pytest.mark.parametrize(("user", "status"), [("helper", 403), ("payer", 403), ("stranger", 404)])
async def test_only_staff_of_the_company(client, db, world, user, status):
    task = await salary(db, world["company"])

    assert (await postpone(client, world[user], task)).status_code == status


@pytest.mark.parametrize("fields", [{"rule": "nds_payment"}, {"status": "paid"}])
async def test_only_open_paydays(client, db, world, fields):
    task = await salary(db, world["company"], **fields)

    assert (await postpone(client, world["accountant"], task)).status_code == 422


async def test_new_date_written_by_hand_clears_the_note(client, db, world):
    task = await salary(db, world["company"])
    await postpone(client, world["accountant"], task)

    changed = await client.patch(
        f"/api/tasks/{task.id}",
        json={"due_date": "2026-12-03"},
        headers=auth(world["accountant"]),
    )

    assert changed.json()["postponed_from"] is None
