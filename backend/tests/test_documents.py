"""Раздел «Загрузка»: счета на оплату. Все реквизиты и суммы выдуманы."""

from datetime import date

import pytest
from sqlalchemy import select

from app.api import documents as api
from app.models import AuditLog, Role, Task, TaskStatus
from app.services import documents
from app.services.calendar.workdays import WorkCalendar
from app.services.documents.apply import pay_by
from tests.factories import auth, make_company, make_user

PDF = b"%PDF-1.4 test"

pytestmark = pytest.mark.usefixtures("secrets")


def advance(inn="5000000000", number="11000000000001", total="1 200,00", deadline="11.02.2027"):
    return (
        f'СЧЕТ N {number} от 11.01.2027 Получатель: Акционерное общество "Свет" '
        "Адрес: г. Примерск ИНН / КПП получателя: 7700000000 / 770001001 "
        'Покупатель: ООО "ПРИМЕР" Договор 1 от 01.01.2027 Адрес: г. Примерск '
        f"ИНН / КПП покупателя: {inn} / 500001001 Предварительный платеж за электроэнергию "
        f"ИТОГО к оплате (с НДС): 983,61 22% 216,39 {total} СРОК ОПЛАТЫ: до {deadline} "
        "ПРИ ОПЛАТЕ НЕОБХОДИМО УКАЗЫВАТЬ НАЗНАЧЕНИЕ ПЛАТЕЖА: Предварительный платеж по "
        f"договору № 1, по счету № {number} Руководитель"
    )


FINAL = (
    'СЧЕТ N 55/1 от 11.01.2027 Получатель: Акционерное общество "Свет" Адрес: г. Примерск '
    "ИНН / КПП получателя: 7700000000 / 770001001 Покупатель: ИП Образцова Договор 2 "
    "ИНН / КПП покупателя: 500000000000 / Всего начислено с НДС (руб.): 9 000,00 "
    "Учет оплаты (руб.): 2 000,00 ИТОГО к оплате с НДС (руб.): 7 000,05 "
    "в т.ч. НДС, (руб): 1 262,30 СРОК ОПЛАТЫ: до 18.01.2027"
)
ORDINARY = (
    "Счет на оплату № 7 от 3 марта 2027 г. Поставщик: Общество с ограниченной "
    'ответственностью "Склад", ИНН 7700000001, КПП 770001001, г. Примерск Покупатель: ООО '
    '"Пример", ИНН 5000000000, КПП 500001001 Всего к оплате: 15 300,00 руб. '
    "Оплатить не позднее 15.03.2027"
)


def test_parses_advance_invoice():
    found = documents.recognize(advance())

    assert (found.number, found.date, found.supplier) == (
        "11000000000001",
        date(2027, 1, 11),
        'АО "Свет"',
    )
    assert (found.buyer_inn, found.buyer_kpp, found.supplier_inn) == (
        "5000000000",
        "500001001",
        "7700000000",
    )
    assert (found.kopecks, found.deadline, found.advance) == (120000, date(2027, 2, 11), True)
    assert found.purpose.endswith("по счету № 11000000000001")


def test_parses_final_and_ordinary_invoices():
    final, ordinary = documents.recognize(FINAL), documents.recognize(ORDINARY)

    assert (final.kopecks, final.buyer_inn, final.advance) == (700005, "500000000000", False)
    assert (ordinary.kopecks, ordinary.buyer_inn, ordinary.date, ordinary.deadline) == (
        1530000,
        "5000000000",
        date(2027, 3, 3),
        date(2027, 3, 15),
    )
    assert ordinary.supplier == 'ООО "Склад"'


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("", "не скан"),
        ("Акт сверки за 2027 год", "не распознан"),
        ("СЧЕТ № 1 от 11.01.2027 Покупатель: ООО, ИНН 5000000000", "срок оплаты"),
    ],
)
def test_explains_what_is_wrong(text, message):
    with pytest.raises(documents.DocumentError, match=message):
        documents.recognize(text)


def test_pay_by_keeps_a_margin_and_skips_days_off():
    calendar = WorkCalendar({})

    assert pay_by(date(2027, 2, 11), calendar) == date(2027, 2, 8)
    # 14.02 — воскресенье, переносится на пятницу раньше
    assert pay_by(date(2027, 2, 17), calendar) == date(2027, 2, 12)


@pytest.fixture
async def world(db, monkeypatch):
    admin = await make_user(db, 1, Role.ADMIN)
    accountant = await make_user(db, 2)
    stranger = await make_user(db, 3)
    helper = await make_user(db, 4, Role.ASSISTANT)
    company = await make_company(db, accountant, inn="5000000000")
    source = {"text": advance()}
    monkeypatch.setattr(api, "pdf_text", lambda data: source["text"])
    return locals()


async def send(client, world, action, user="accountant", data=PDF):
    return await client.post(f"/api/documents/{action}", content=data, headers=auth(world[user]))


async def invoices(db) -> list[Task]:
    rows = await db.scalars(
        select(Task).where(Task.rule_code == "invoice").execution_options(populate_existing=True)
    )
    return list(rows)


async def test_preview_then_apply(client, db, world):
    shown = await send(client, world, "preview")

    body = shown.json()
    assert shown.status_code == 200, body
    assert (body["company_id"], body["amount_kopecks"], body["kept"]) == (
        world["company"].id,
        120000,
        "",
    )
    assert (body["deadline"], body["due_date"], body["task_id"]) == (
        "2027-02-11",
        "2027-02-08",
        None,
    )
    assert await invoices(db) == []

    written = await send(client, world, "apply")

    [task] = await invoices(db)
    assert written.json()["task_id"] == task.id
    assert (task.kind, task.client_visible, task.amount_kopecks) == ("payment", True, 120000)
    assert task.due_date == date(2027, 2, 8)
    assert task.title == 'АО "Свет": аванс, счёт № 11000000000001 от 11.01.2027'
    assert task.client_note.startswith("Срок по счёту: 11.02.2027. Назначение платежа:")
    assert await db.scalar(select(AuditLog).where(AuditLog.action == "document.invoice"))


async def test_same_invoice_is_not_doubled_and_paid_is_kept(client, db, world):
    await send(client, world, "apply")

    again = await send(client, world, "apply")
    assert again.status_code == 409 and "уже загружен" in again.json()["detail"]

    world["source"]["text"] = advance(total="1 500,00")
    assert (await send(client, world, "apply")).status_code == 200
    [task] = await invoices(db)
    assert task.amount_kopecks == 150000

    task.status = TaskStatus.PAID
    await db.commit()
    world["source"]["text"] = advance(total="1 700,00")
    body = (await send(client, world, "preview")).json()
    assert (body["kept"], body["current_kopecks"]) == ("уже оплачен", 150000)


async def test_only_own_companies_and_editors(client, db, world):
    foreign = await send(client, world, "preview", "stranger")
    assert foreign.status_code == 422 and "нет среди ваших" in foreign.json()["detail"]
    assert (await send(client, world, "preview", "helper")).status_code == 403
    assert (await send(client, world, "preview", "admin")).status_code == 200


async def test_only_pdf(client, world):
    assert (await send(client, world, "preview", data=b"<xml/>")).status_code == 415
