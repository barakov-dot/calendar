"""Загрузка сумм по зарплате из 1С. База, организация и суммы выдуманы."""

from datetime import date
from urllib.parse import unquote

import httpx
import pytest
from sqlalchemy import select

from app.models import AuditLog, Role, Task, TaskStatus
from app.services import tasks as task_service
from app.services.odata import amounts, payroll
from app.services.odata import client as odata
from tests.factories import auth, link_client, make_company, make_user

pytestmark = pytest.mark.usefixtures("secrets")

TODAY = date(2026, 9, 10)
MONTH = date(2026, 8, 1)
ORG, OTHER_ORG = "org-key", "other-org"
ADVANCE, FINAL, BETWEEN = "way-advance", "way-salary", "way-between"
BANK, CASH = payroll.PAYOUT_DOCUMENTS


def document(month, paid, way, to_pay, ndfl=(), posted=True, deleted=False):
    return {
        "Date": f"{paid}T12:00:00",
        "ДатаВыплаты": f"{paid}T00:00:00",
        "ПериодРегистрации": f"{month}-01T00:00:00",
        "СпособВыплаты_Key": way,
        "Posted": posted,
        "DeletionMark": deleted,
        "СуммаПоДокументу": 999999,
        "Зарплата": [{"КВыплате": value} for value in to_pay],
        # Int64 1С отдаёт строкой
        "НДФЛ": [{"Сумма": str(value), "СуммаСПревышения": 0} for value in ndfl],
    }


def turnover(account, amount, organisation=ORG):
    return {"Account_Key": account, "Организация_Key": organisation, "СуммаTurnoverCr": amount}


class Fake:
    """Опубликованная база: отвечает на запросы, которые делает сервис."""

    def __init__(self, inn):
        self.requests: list[str] = []
        self.missing: set[str] = set()
        self.data = {
            "Catalog_Организации": [{"Ref_Key": ORG, "ИНН": inn, "DeletionMark": False}],
            "Catalog_СпособыВыплатыЗарплаты": [
                {"Ref_Key": ADVANCE, "ХарактерВыплаты": "Аванс"},
                {"Ref_Key": FINAL, "ХарактерВыплаты": "Зарплата"},
                {"Ref_Key": BETWEEN, "ХарактерВыплаты": "Межрасчет"},
            ],
            BANK: [
                # зарплата за июль, выплачена в августе: только её НДФЛ
                document("2026-07", "2026-08-05", FINAL, [11000], [1300]),
                document("2026-08", "2026-08-20", ADVANCE, [10000.10, 5000], [1495, 747]),
                document("2026-08", "2026-09-04", FINAL, [20000], [2600]),
                document("2026-08", "2026-08-28", BETWEEN, [3000], [450]),
                document("2026-08", "2026-08-21", ADVANCE, [77], [7], posted=False),
                document("2026-08", "2026-08-21", ADVANCE, [88], [8], deleted=True),
            ],
            CASH: [document("2026-08", "2026-09-04", FINAL, [4000.55], [520])],
            "ChartOfAccounts_Хозрасчетный": [
                {"Ref_Key": "a69", "Code": "69"},
                {"Ref_Key": "a6909", "Code": "69.09"},
                {"Ref_Key": "a6911", "Code": "69.11"},
                {"Ref_Key": "a6901", "Code": "69.01"},
                {"Ref_Key": "a70", "Code": "70"},
            ],
            "turnovers": [
                turnover("a6909", 9000.5),
                turnover("a6909", 1000),
                turnover("a6909", 5555, OTHER_ORG),
                turnover("a6911", 120.3),
                turnover("a70", 50000),
            ],
        }

    @property
    def transport(self):
        def handle(request: httpx.Request) -> httpx.Response:
            url = unquote(str(request.url))
            self.requests.append(url)
            assert request.method == "GET"
            name = url.split("/standard.odata/")[1].split("?")[0]
            if name.startswith("AccountingRegister_Хозрасчетный/Turnovers("):
                name = "turnovers"
            if name in self.missing:
                return httpx.Response(404)
            rows = self.data[name]
            if name in payroll.PAYOUT_DOCUMENTS and ORG not in url:
                rows = []
            return httpx.Response(200, json={"value": rows})

        return httpx.MockTransport(handle)


@pytest.fixture
async def world(db, client, monkeypatch):
    monkeypatch.setattr(task_service, "today", lambda: TODAY)
    admin = await make_user(db, 1, Role.ADMIN)
    accountant = await make_user(db, 2)
    payer = await make_user(db, 3, Role.CLIENT)
    company = await make_company(db, accountant)
    await link_client(db, company, payer)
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
        # только запросы к 1С: у тестового клиента приложения свой транспорт
        lambda **options: (
            real(**options | {"transport": options["transport"] or fake.transport})
            if "trust_env" in options
            else real(**options)
        ),
    )
    made = {}
    for rule, key in [
        ("salary_advance", "2026-08"),
        ("salary_payment", "2026-08"),
        ("ndfl_payment", "2026-08"),
        ("ndfl_end_payment", "2026-08"),
        ("ndfl_payment", "2026-09"),
        ("insurance_payment", "2026-08"),
        ("injury_contrib", "2026-08"),
        ("injury_contrib", "2026-07"),
    ]:
        task = Task(
            company_id=company.id,
            source="rule",
            rule_code=rule,
            period_key=key,
            kind="payment",
            title=f"{rule} {key}",
            due_date=date(2026, 9, 28),
            original_due_date=date(2026, 9, 28),
            client_visible=True,
        )
        db.add(task)
        made[rule, key] = task
    await db.commit()
    return locals()


async def preview(client, world, month="2026-08", user="accountant"):
    return await client.post(
        f"{world['base']}/payroll/preview", json={"month": month}, headers=auth(world[user])
    )


async def apply(client, world, shown, user="accountant"):
    confirmed = [
        {"task_id": row["task_id"], "kopecks": row["new_kopecks"]}
        for row in shown["rows"]
        if not row["kept"] and row["new_kopecks"] != row["current_kopecks"]
    ]
    return await client.post(
        f"{world['base']}/payroll/apply",
        json={"month": shown["month"], "amounts": confirmed},
        headers=auth(world[user]),
    )


def by_key(world, body):
    keys = {task.id: key for key, task in world["made"].items()}
    return {keys[row["task_id"]]: row for row in body["rows"]}


async def stored(db) -> dict:
    rows = await db.scalars(select(Task).execution_options(populate_existing=True))
    return {(task.rule_code, task.period_key): task.amount_kopecks for task in rows}


async def test_preview_shows_totals_and_changes_nothing(client, db, world):
    response = await preview(client, world)

    body = response.json()
    assert response.status_code == 200, body
    rows = by_key(world, body)
    assert {key: row["new_kopecks"] for key, row in rows.items()} == {
        # аванс и зарплата — всё к выплате по ведомостям банка и кассы
        ("salary_advance", "2026-08"): 1500010,
        ("salary_payment", "2026-08"): 2400055,
        # выплаты 05.08 и 20.08
        ("ndfl_payment", "2026-08"): 354200,
        # межрасчётная выплата 28.08
        ("ndfl_end_payment", "2026-08"): 45000,
        ("ndfl_payment", "2026-09"): 312000,
        ("insurance_payment", "2026-08"): 1000050,
        ("injury_contrib", "2026-08"): 12030,
    }
    assert "не закончен" in rows["ndfl_payment", "2026-09"]["note"]
    assert rows["ndfl_payment", "2026-08"]["note"] == ""
    assert rows["salary_payment", "2026-08"]["source"] == "ведомости: 2"
    warnings = " ".join(body["warnings"])
    assert "непроведённые ведомости за этот месяц (1)" in warnings
    assert "не аванс и не зарплата" in warnings
    assert set((await stored(db)).values()) == {None}
    document_requests = [url for url in world["fake"].requests if BANK in url]
    assert "Date ge datetime'2026-07-01T00:00:00'" in document_requests[0]
    # персональные данные из ведомостей не запрашиваются
    assert "Состав" not in document_requests[0]
    assert any(
        "StartPeriod=datetime'2026-08-01T00:00:00',EndPeriod=datetime'2026-08-31T23:59:59'" in url
        for url in world["fake"].requests
    )


async def test_confirmed_amounts_are_written_and_seen_by_client(client, db, world):
    shown = (await preview(client, world)).json()

    response = await apply(client, world, shown)

    assert response.json() == {"written": 7}, response.text
    written = await stored(db)
    assert written["salary_payment", "2026-08"] == 2400055
    assert written["injury_contrib", "2026-07"] is None
    task = world["made"]["salary_payment", "2026-08"]
    seen = await client.get(f"/api/tasks/{task.id}", headers=auth(world["payer"]))
    assert seen.json()["amount_kopecks"] == 2400055
    record = await db.scalar(select(AuditLog).where(AuditLog.action == "task.odata_amounts"))
    assert record.payload["month"] == "2026-08"


async def test_paid_and_manual_amounts_stay_but_loaded_ones_follow_1c(client, db, world):
    made = world["made"]
    paid = made["salary_advance", "2026-08"]
    paid.status, paid.amount_kopecks = TaskStatus.PAID, 100
    manual = made["insurance_payment", "2026-08"]
    manual.amount_kopecks, manual.amount_overridden = 200, True
    made["injury_contrib", "2026-08"].amount_kopecks = 300
    await db.commit()
    shown = (await preview(client, world)).json()

    await apply(client, world, shown)

    rows = by_key(world, shown)
    assert rows["salary_advance", "2026-08"]["kept"] == "уже оплачен"
    assert rows["insurance_payment", "2026-08"]["kept"] == "сумма введена вручную"
    assert any("отличаются от 1С" in text for text in shown["warnings"])
    written = await stored(db)
    assert written["salary_advance", "2026-08"] == 100
    assert written["insurance_payment", "2026-08"] == 200
    assert written["injury_contrib", "2026-08"] == 12030


async def test_changed_data_in_1c_needs_a_new_look(client, db, world):
    shown = (await preview(client, world)).json()
    world["fake"].data["turnovers"].append(turnover("a6911", 1))

    response = await apply(client, world, shown)

    assert response.status_code == 409
    assert set((await stored(db)).values()) == {None}


async def test_absent_data_and_absent_task(client, db, world):
    world["fake"].data["turnovers"] = [turnover("a6901", 10)]
    await db.delete(world["made"].pop(("ndfl_end_payment", "2026-08")))
    await db.commit()

    body = (await preview(client, world)).json()

    row = by_key(world, body)["insurance_payment", "2026-08"]
    assert (row["new_kopecks"], row["kept"]) == (None, "в 1С нет суммы")
    warnings = " ".join(body["warnings"])
    assert "на счетах 69.01" in warnings
    assert "НДФЛ с выплат 23.08–31.08.2026: 450,00 ₽ записать некуда" in warnings


async def test_one_document_kind_may_be_unpublished(client, world):
    world["fake"].missing = {CASH}
    body = (await preview(client, world)).json()
    assert by_key(world, body)["salary_payment", "2026-08"]["new_kopecks"] == 2000000
    assert any("не опубликованы" in text for text in body["warnings"])

    world["fake"].missing = {BANK, CASH}
    response = await preview(client, world)
    assert response.status_code == 422
    assert "состав стандартного интерфейса" in response.json()["detail"]


@pytest.mark.parametrize(
    ("change", "text"),
    [
        ({"Catalog_Организации": []}, "нет организации с ИНН"),
        ({BANK: [{"Posted": True}]}, "неожиданном формате"),
        ({"turnovers": "не список"}, "неожиданном формате"),
    ],
)
async def test_unusable_answers_are_explained(client, world, change, text):
    world["fake"].data.update(change)

    response = await preview(client, world)

    assert response.status_code == 422
    assert text in response.json()["detail"]


async def test_december_tail_goes_to_the_december_payment():
    found = payroll.Payroll(date(2026, 12, 1), [], 0, 0, [])
    found.payouts.append(payroll.Payout("advance", date(2026, 12, 1), date(2026, 12, 29), 1, 1))
    targets = {(t.rule_code, t.period_key): t.kopecks for t in amounts._targets(found, TODAY)}

    assert targets["ndfl_december", "2026-12"] == 1


async def test_state_tells_whether_loading_is_possible(client, db, world):
    url = f"{world['base']}/payroll"
    configured = await client.get(url, headers=auth(world["accountant"]))
    other = await make_company(db, world["accountant"], 2)
    empty = f"/api/companies/{other.id}/payroll"
    absent = await client.get(empty, headers=auth(world["accountant"]))
    refused = await client.post(
        f"{empty}/preview", json={"month": "2026-08"}, headers=auth(world["accountant"])
    )

    assert (configured.json(), absent.json()) == ({"configured": True}, {"configured": False})
    assert refused.status_code == 422 and "не настроено" in refused.json()["detail"]
    assert (await preview(client, world, month="2026-13")).status_code == 422


@pytest.mark.parametrize("regime", ["ausn_income", "usn6"])
async def test_injury_goes_to_the_ausn_payment(client, db, world, regime):
    # usn6: на АУСН перешли после этого месяца, его платёж остался прежнего вида
    company = world["company"]
    company.main_regime = regime
    old = world["made"].pop(("injury_contrib", "2026-08"))
    old.rule_code = "ausn_injury" if regime == "ausn_income" else "injury_contrib"
    world["made"]["injury", "2026-08"] = old
    await db.commit()

    shown = (await preview(client, world)).json()
    await apply(client, world, shown)

    assert (await stored(db))[old.rule_code, "2026-08"] == 12030
    assert not any("травматизм" in text for text in shown["warnings"])


async def test_ausn_without_ndfl_tasks_is_not_a_settings_error(client, db, world):
    world["company"].main_regime = "ausn_income"
    world["company"].ausn_ndfl_tasks = False
    for key in [key for key in world["made"] if key[0].startswith("ndfl")]:
        await db.delete(world["made"].pop(key))
    await db.commit()

    body = (await preview(client, world)).json()

    warnings = [text for text in body["warnings"] if "НДФЛ" in text and "записать" in text]
    assert warnings == []
    assert sum("отключены задачи по НДФЛ" in text for text in body["warnings"]) == 1
