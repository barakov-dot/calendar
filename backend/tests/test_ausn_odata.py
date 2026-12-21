"""Налог АУСН из 1С: по кнопке и автоматически. База, организация и суммы выдуманы."""

from datetime import date, datetime
from urllib.parse import unquote
from zoneinfo import ZoneInfo

import httpx
import pytest
from sqlalchemy import select

from app.models import AuditLog, OdataConnection, Role, Task, TaskStatus
from app.services.odata import ausn, auto
from app.services.odata import client as odata
from tests.factories import auth, make_company, make_user

pytestmark = pytest.mark.usefixtures("secrets")

ZONE = "Europe/Moscow"
NOW = datetime(2026, 12, 16, 12, 0, tzinfo=ZoneInfo(ZONE))
ORG = "org-key"


def accrual(month, amount, kind="Налог", reduced=0, busy=False, number=1):
    return {
        "НалоговыйПериод": f"{month}-01T00:00:00",
        "ИдентификаторНачисления": str(number),
        "ТипНачисления": kind,
        "Начислено": amount,
        "Уменьшено": reduced,
        "ДатаЗапроса": "2026-12-15T09:00:00",
        "ВОбработке": busy,
    }


class Fake:
    def __init__(self, inn):
        self.inn = inn
        self.requests: list[str] = []
        self.missing: set[str] = set()
        self.status = 200
        self.accruals = [accrual("2026-10", 41000), accrual("2026-11", 52345.5)]
        self.calculations: list[dict] = []

    @property
    def transport(self):
        def handle(request: httpx.Request) -> httpx.Response:
            url = unquote(str(request.url))
            self.requests.append(url)
            assert request.method == "GET"
            name = url.split("/standard.odata/")[1].split("?")[0]
            if self.status != 200 or name in self.missing:
                return httpx.Response(404 if name in self.missing else self.status)
            if name == "Catalog_Организации":
                rows = [{"Ref_Key": ORG, "ИНН": self.inn, "DeletionMark": False}]
            else:
                source = self.accruals if name == ausn.ACCRUALS else self.calculations
                rows = [
                    row
                    for row in source
                    if f"НалоговыйПериод ge datetime'{row['НалоговыйПериод']}'" in url
                ]
            return httpx.Response(200, json={"value": rows})

        return httpx.MockTransport(handle)


@pytest.fixture
async def world(db, client, monkeypatch):
    admin = await make_user(db, 1, Role.ADMIN)
    accountant = await make_user(db, 2)
    company = await make_company(db, accountant)
    company.main_regime = "ausn_income"
    await db.commit()
    base = f"/api/companies/{company.id}"
    await client.put(
        f"{base}/odata",
        json={"url": "http://1c.example/base", "username": "u", "password": "p"},
        headers=auth(admin),
    )
    fake = Fake(company.inn)
    real = httpx.AsyncClient
    monkeypatch.setattr(
        odata.httpx,
        "AsyncClient",
        lambda **options: (
            real(**options | {"transport": options["transport"] or fake.transport})
            if "trust_env" in options
            else real(**options)
        ),
    )
    made = {}
    for key in ("2026-10", "2026-11"):
        task = Task(
            company_id=company.id,
            source="rule",
            rule_code="ausn_tax",
            period_key=key,
            kind="payment",
            title=f"АУСН {key}",
            due_date=date(2026, 12, 25),
            original_due_date=date(2026, 12, 25),
            needs_amount=True,
            client_visible=True,
        )
        db.add(task)
        made[key] = task
    await db.commit()
    return locals()


async def post(client, world, action, body):
    return await client.post(
        f"{world['base']}/ausn/{action}", json=body, headers=auth(world["accountant"])
    )


async def amounts_of(db) -> dict:
    rows = await db.scalars(select(Task).execution_options(populate_existing=True))
    return {task.period_key: task.amount_kopecks for task in rows if task.rule_code == "ausn_tax"}


async def test_button_shows_and_writes_the_month(client, db, world):
    shown = await post(client, world, "preview", {"month": "2026-11"})

    body = shown.json()
    assert shown.status_code == 200, body
    [row] = body["rows"]
    assert (row["new_kopecks"], row["kept"], body["warnings"]) == (5234550, "", [])
    assert "получены 15.12.2026" in row["source"]
    assert await amounts_of(db) == {"2026-10": None, "2026-11": None}
    assert any(
        "НалоговыйПериод lt datetime'2026-12-01T00:00:00'" in url for url in world["fake"].requests
    )

    written = await post(
        client,
        world,
        "apply",
        {"month": "2026-11", "amounts": [{"task_id": row["task_id"], "kopecks": 5234550}]},
    )

    assert written.json() == {"written": 1}, written.text
    assert await amounts_of(db) == {"2026-10": None, "2026-11": 5234550}


@pytest.mark.parametrize(
    ("accruals", "expected", "warning"),
    [
        ([accrual("2026-11", 1000, reduced=100)], 90000, "корректировки или уменьшения"),
        (
            [
                accrual("2026-11", 1000),
                accrual("2026-11", 50, "КорректировкаНаУвеличение", number=2),
                accrual("2026-11", 200, "КорректировкаНаУменьшение", number=3),
            ],
            85000,
            "корректировки или уменьшения",
        ),
        ([accrual("2026-11", 1000, busy=True)], 100000, "помечено «в обработке»"),
        ([accrual("2026-11", 0, busy=True)], None, "равен нулю"),
        ([accrual("2026-11", 1000, "Новое")], None, "Неизвестный вид"),
        ([accrual("2026-11", 100, reduced=100)], None, "уменьшено 100,00"),
    ],
)
async def test_unusual_accruals(client, world, accruals, expected, warning):
    world["fake"].accruals = accruals

    body = (await post(client, world, "preview", {"month": "2026-11"})).json()

    assert body["rows"][0]["new_kopecks"] == expected
    assert warning in " ".join(body["warnings"])


async def test_calculation_is_only_for_comparison(client, world):
    world["fake"].calculations = [
        {
            "НалоговыйПериод": "2026-11-01T00:00:00",
            "Сумма": "999",
            "СтавкаНалога": 8,
            "ПредварительныйРасчет": True,
        }
    ]
    body = (await post(client, world, "preview", {"month": "2026-11"})).json()
    warnings = " ".join(body["warnings"])
    assert "предварительный" in warnings and "отличается от начисления" in warnings
    assert "ставка 8%" in body["rows"][0]["source"]

    world["fake"].accruals = []
    body = (await post(client, world, "preview", {"month": "2026-11"})).json()
    assert body["rows"][0]["new_kopecks"] is None
    assert "есть только расчёт на 999" in " ".join(body["warnings"])

    world["fake"].missing = {ausn.CALCULATION}
    assert (await post(client, world, "preview", {"month": "2026-11"})).status_code == 200


async def test_busy_accrual_confirmed_by_calculation_loads_quietly(client, world):
    world["fake"].accruals = [accrual("2026-11", 1000, busy=True)]
    world["fake"].calculations = [
        {"НалоговыйПериод": "2026-11-01T00:00:00", "Сумма": "1000", "СтавкаНалога": 8}
    ]

    body = (await post(client, world, "preview", {"month": "2026-11"})).json()

    assert (body["rows"][0]["new_kopecks"], body["warnings"]) == (100000, [])


@pytest.mark.parametrize(
    "rows",
    [
        [accrual("2026-11", 1000, reduced=1000, busy=True)],
        [
            accrual("2026-11", 1000),
            accrual("2026-11", 0, "КорректировкаНаУменьшение", reduced=1000, number=2),
        ],
    ],
)
async def test_full_reduction_takes_the_calculated_tax(client, world, rows):
    calculation = {"НалоговыйПериод": "2026-11-01T00:00:00", "Сумма": "1000", "СтавкаНалога": 8}
    world["fake"].accruals = rows
    world["fake"].calculations = [calculation]

    body = (await post(client, world, "preview", {"month": "2026-11"})).json()

    assert body["rows"][0]["new_kopecks"] == 100000
    assert "Берётся сумма расчёта" in " ".join(body["warnings"])

    # предварительный расчёт суммой к уплате не считается
    world["fake"].calculations = [calculation | {"ПредварительныйРасчет": True}]
    body = (await post(client, world, "preview", {"month": "2026-11"})).json()
    assert body["rows"][0]["new_kopecks"] is None


async def test_unpublished_register_is_explained(client, world):
    world["fake"].missing = {ausn.ACCRUALS}

    response = await post(client, world, "preview", {"month": "2026-11"})

    assert response.status_code == 422
    assert "Налоговые начисления АУСН" in response.json()["detail"]


async def switch(client, world, enabled=True, user="admin"):
    return await client.patch(
        f"{world['base']}/odata", json={"auto_ausn": enabled}, headers=auth(world[user])
    )


async def run(db, world, now=NOW):
    return await auto.run_due(db, now, ZONE, world["fake"].transport)


async def connection_of(db) -> OdataConnection:
    return await db.scalar(select(OdataConnection).execution_options(populate_existing=True))


async def test_only_managers_switch_automatic_loading(client, db, world):
    assert (await switch(client, world, user="accountant")).status_code == 403
    assert await run(db, world) == 0

    response = await switch(client, world)

    assert response.json()["auto_ausn"] is True


async def test_automatic_loading_writes_two_months_once_a_day(client, db, world):
    await switch(client, world)
    paid = world["made"]["2026-10"]
    paid.status, paid.amount_kopecks = TaskStatus.PAID, 100
    await db.commit()

    assert await run(db, world) == 1

    assert await amounts_of(db) == {"2026-10": 100, "2026-11": 5234550}
    message = (await connection_of(db)).auto_message
    assert "10.2026 не меняется: уже оплачен" in message
    assert "предупреждения" not in message
    assert "11.2026 записано 52 345,50" in message.replace("\xa0", " ")
    record = await db.scalar(select(AuditLog).where(AuditLog.action == "task.odata_amounts"))
    assert record.user_id is None
    # в тот же день не повторяется, до семи утра следующего — тоже
    assert await run(db, world) == 0
    assert await run(db, world, NOW.replace(day=17, hour=6)) == 0
    world["fake"].accruals[1]["Начислено"] = 60000
    assert await run(db, world, NOW.replace(day=17, hour=7)) == 1
    assert (await amounts_of(db))["2026-11"] == 6000000


async def test_automatic_loading_reports_errors(client, db, world):
    await switch(client, world)
    world["fake"].status = 401

    assert await run(db, world) == 1

    assert "логин или пароль" in (await connection_of(db)).auto_message
    assert set((await amounts_of(db)).values()) == {None}


async def test_automatic_loading_skips_other_regimes(client, db, world):
    await switch(client, world)
    world["company"].main_regime = "usn6"
    await db.commit()

    assert await run(db, world) == 0
