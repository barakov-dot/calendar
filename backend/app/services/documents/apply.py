"""Счёт из раздела «Загрузка» становится платежом организации-покупателя."""

import hashlib
from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import accessible_company_ids_query
from app.models import Company, Task, TaskKind, TaskSource, TaskStatus, User
from app.services import audit, tasks
from app.services.calendar.workdays import WorkCalendar, load_calendar
from app.services.documents.invoice import DocumentError, Invoice
from app.services.task_state import amount_kept

RULE = "invoice"
# запас на прохождение денег до поставщика, календарные дни
LEAD_DAYS = 3


@dataclass(frozen=True)
class Plan:
    invoice: Invoice
    company: Company
    due: date
    # уже загруженный ранее платёж по этому счёту
    task: Task | None
    # почему ничего не меняется; пусто — платёж будет добавлен или обновлён
    kept: str
    past: bool


def pay_by(deadline: date, calendar: WorkCalendar) -> date:
    """Срок по счёту минус запас; выходной — предыдущий рабочий день."""
    day = deadline - timedelta(days=LEAD_DAYS)
    while not calendar.is_workday(day):
        day -= timedelta(days=1)
    return day


def _key(invoice: Invoice) -> str:
    """Один счёт — один платёж: поставщик, номер и год."""
    value = f"{invoice.supplier_inn or invoice.supplier}|{invoice.number}|{invoice.date.year}"
    return hashlib.sha256(value.encode()).hexdigest()[:32]


async def _company(db: AsyncSession, user: User, invoice: Invoice) -> Company:
    found = list(
        await db.scalars(
            select(Company)
            .where(
                Company.id.in_(accessible_company_ids_query(user)),
                Company.inn == invoice.buyer_inn,
                Company.is_archived.is_(False),
            )
            .order_by(Company.id)
        )
    )
    if not found:
        raise DocumentError(
            f"Организации с ИНН {invoice.buyer_inn} ({invoice.buyer or 'покупатель'}) "
            "нет среди ваших. Добавьте её и загрузите файл ещё раз"
        )
    return next((item for item in found if item.kpp == invoice.buyer_kpp), found[0])


def _fields(invoice: Invoice, due: date) -> dict:
    kind = "аванс, " if invoice.advance else ""
    note = f"Срок по счёту: {invoice.deadline:%d.%m.%Y}."
    if invoice.purpose:
        note += f" Назначение платежа: {invoice.purpose}"
    return {
        "title": (f"{invoice.supplier}: {kind}счёт № {invoice.number} от {invoice.date:%d.%m.%Y}")[
            :500
        ],
        "due_date": due,
        "original_due_date": due,
        "amount_kopecks": invoice.kopecks,
        "client_note": note,
    }


async def plan(db: AsyncSession, user: User, invoice: Invoice, lock: bool = False) -> Plan:
    company = await _company(db, user, invoice)
    query = select(Task).where(
        Task.company_id == company.id, Task.rule_code == RULE, Task.period_key == _key(invoice)
    )
    task = await db.scalar(query.with_for_update() if lock else query)
    due = pay_by(invoice.deadline, await load_calendar(db))
    kept = ""
    if task is not None:
        kept = amount_kept(task)
        if not kept and task.status == TaskStatus.PAID:
            kept = "уже оплачен"
        if task.due_overridden:
            due = task.due_date
        if not kept and (task.amount_kopecks, task.due_date) == (invoice.kopecks, due):
            kept = "уже загружен"
    return Plan(invoice, company, due, task, kept, past=due < tasks.today())


async def apply(db: AsyncSession, user: User, found: Plan) -> Task:
    """Добавляет или обновляет платёж и фиксирует транзакцию."""
    if found.kept:
        raise DocumentError(f"Платёж не меняется: {found.kept}")
    values = _fields(found.invoice, found.due)
    task = found.task
    if task is None:
        task = Task(
            company_id=found.company.id,
            source=TaskSource.CUSTOM,
            rule_code=RULE,
            period_key=_key(found.invoice),
            kind=TaskKind.PAYMENT,
            client_visible=True,
            status=TaskStatus.PLANNED,
            source_ref="Счёт поставщика",
            **values,
        )
        db.add(task)
    else:
        for name, value in values.items():
            # примечание, исправленное человеком, не затирается
            if name != "client_note" or not task.client_note:
                setattr(task, name, value)
    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        raise DocumentError("Этот счёт только что загрузил кто-то другой") from None
    audit.record(db, user.id, "document.invoice", "task", task.id, {"company_id": found.company.id})
    await db.commit()
    return task
