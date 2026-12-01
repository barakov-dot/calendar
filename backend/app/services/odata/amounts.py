"""В какие платежи попадают суммы из 1С и запись их туда."""

import calendar
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date

from sqlalchemy import select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Company, Task, User
from app.models.company import Regime
from app.services import audit
from app.services.notify.messages import money
from app.services.odata.ausn import AusnTax
from app.services.odata.payroll import ADVANCE, OTHER, SALARY, Payroll, next_month
from app.services.task_state import amount_kept

NO_DATA = "в 1С нет суммы"
AUSN = (Regime.AUSN_INCOME, Regime.AUSN_INCOME_EXPENSE)
# НДФЛ, удержанный по 22-е число, и после него платят отдельно (п. 6 ст. 226 НК РФ)
NDFL_BORDER = 22


@dataclass(frozen=True)
class Target:
    """Что нашлось в 1С для одного платежа."""

    rule_code: str
    period_key: str
    label: str
    kopecks: int
    source: str
    note: str = ""
    # другое правило того же платежа: берётся, если по основному задачи нет
    other_code: str = ""

    def keys(self) -> list[tuple[str, str]]:
        return [(code, self.period_key) for code in (self.rule_code, self.other_code) if code]


@dataclass(frozen=True)
class Row:
    task: Task
    # None — в 1С суммы нет, платёж не меняется
    new_kopecks: int | None
    # почему сумма не изменится; пусто — будет записана
    kept: str
    source: str
    note: str


@dataclass(frozen=True)
class Plan:
    month: date
    rows: list[Row]
    warnings: list[str]


def _key(month: date) -> str:
    return f"{month.year}-{month.month:02d}"


def _ndfl_period(day: date) -> tuple[date, bool]:
    """Месяц и «вторая ли это часть» (с 23-го)."""
    return day.replace(day=1), day.day > NDFL_BORDER


def _ndfl_target(found: Payroll, month: date, tail: bool, today: date) -> Target:
    last = calendar.monthrange(month.year, month.month)[1]
    start, end = (NDFL_BORDER + 1, last) if tail else (1, NDFL_BORDER)
    payouts = [p for p in found.payouts if _ndfl_period(p.paid_on) == (month, tail)]
    code = "ndfl_payment"
    if tail:
        code = "ndfl_december" if month.month == 12 else "ndfl_end_payment"
    span = f"{start:02d}.{month.month:02d}–{end:02d}.{month.month:02d}.{month.year}"
    return Target(
        code,
        _key(month),
        f"НДФЛ с выплат {span}",
        sum(p.ndfl_kopecks for p in payouts),
        f"ведомости: {len(payouts)}",
        "период ещё не закончен: сумма может вырасти" if today <= month.replace(day=end) else "",
    )


def _targets(found: Payroll, today: date, ausn: bool = False) -> Iterator[Target]:
    month = found.month
    own = [p for p in found.payouts if p.month == month]
    name = f"{month.month:02d}.{month.year}"
    for code, kind, label in (
        ("salary_advance", ADVANCE, "Аванс"),
        ("salary_payment", SALARY, "Зарплата"),
    ):
        payouts = [p for p in own if p.kind == kind]
        yield Target(
            code,
            _key(month),
            f"{label} за {name}",
            sum(p.kopecks for p in payouts),
            f"ведомости: {len(payouts)}",
        )
    # обе части самого месяца и те, куда попали выплаты за него (зарплата — в следующем)
    periods = {(month, False), (month, True)} | {_ndfl_period(p.paid_on) for p in own}
    for period, tail in sorted(periods):
        if month <= period <= next_month(month, 3):
            yield _ndfl_target(found, period, tail, today)
    yield Target(
        "insurance_payment",
        _key(month),
        f"Страховые взносы за {name}",
        found.insurance_kopecks,
        "кредит счёта 69.09",
    )
    # на АУСН травматизм — отдельный платёж; режим мог смениться, поэтому ищутся оба
    codes = ("ausn_injury", "injury_contrib") if ausn else ("injury_contrib", "ausn_injury")
    yield Target(
        codes[0],
        _key(month),
        f"Взносы на травматизм за {name}",
        found.injury_kopecks,
        "кредит счёта 69.11",
        other_code=codes[1],
    )


async def plan(
    db: AsyncSession, company: Company, found: Payroll, today: date, lock: bool = False
) -> Plan:
    ausn = company.main_regime in AUSN
    targets = list(_targets(found, today, ausn))
    query = select(Task).where(
        Task.company_id == company.id,
        tuple_(Task.rule_code, Task.period_key).in_(
            [key for target in targets for key in target.keys()]
        ),
    )
    tasks = {
        (task.rule_code, task.period_key): task
        for task in await db.scalars(query.with_for_update() if lock else query)
    }
    rows, warnings = [], list(found.warnings)
    # на АУСН задачи по НДФЛ могут быть отключены в карточке: это не ошибка настроек
    ndfl_off = ausn and not company.ausn_ndfl_tasks
    ndfl_skipped = False
    for target in targets:
        task = next((tasks[key] for key in target.keys() if key in tasks), None)
        amount = target.kopecks if target.kopecks > 0 else None
        if task is None:
            if amount and ndfl_off and target.rule_code.startswith("ndfl"):
                ndfl_skipped = True
            elif amount:
                warnings.append(
                    f"{target.label}: {money(amount)} записать некуда, такого платежа нет. "
                    "Проверьте настройки организации."
                )
            continue
        kept = amount_kept(task) if amount else NO_DATA
        rows.append(Row(task, amount, kept, target.source, target.note))
    if ndfl_skipped:
        warnings.append(
            "НДФЛ не записывается: в карточке организации отключены задачи по НДФЛ на АУСН."
        )
    for payout in found.payouts:
        if payout.month == found.month and payout.kind == OTHER and payout.kopecks:
            warnings.append(
                f"Выплата {payout.paid_on:%d.%m.%Y} на {money(payout.kopecks)} — не аванс и "
                "не зарплата: отдельного платежа для неё нет, НДФЛ с неё учтён."
            )
    if any(
        row.kept and row.new_kopecks and row.task.amount_kopecks != row.new_kopecks for row in rows
    ):
        warnings.append("Часть платежей не меняется, и их суммы отличаются от 1С.")
    rows.sort(key=lambda row: (row.task.due_date, row.task.id))
    return Plan(found.month, rows, warnings)


async def plan_ausn(db: AsyncSession, company: Company, found: AusnTax, lock: bool = False) -> Plan:
    query = select(Task).where(
        Task.company_id == company.id,
        Task.rule_code == "ausn_tax",
        Task.period_key == _key(found.month),
    )
    task = await db.scalar(query.with_for_update() if lock else query)
    name = f"{found.month.month:02d}.{found.month.year}"
    warnings = list(found.warnings)
    if task is None:
        if found.kopecks:
            warnings.append(
                f"Налог АУСН за {name}: {money(found.kopecks)} записать некуда, такого платежа "
                "нет. Проверьте настройки организации."
            )
        return Plan(found.month, [], warnings)
    kept = amount_kept(task) if found.kopecks else NO_DATA
    if kept and found.kopecks and task.amount_kopecks != found.kopecks:
        warnings.append("Платёж не меняется, и его сумма отличается от 1С.")
    return Plan(found.month, [Row(task, found.kopecks, kept, found.source, "")], warnings)


def changes(found: Plan) -> dict[int, int]:
    """Что будет записано: задача → копейки."""
    return {
        row.task.id: row.new_kopecks
        for row in found.rows
        if not row.kept and row.new_kopecks and row.new_kopecks != row.task.amount_kopecks
    }


async def apply(db: AsyncSession, actor: User | None, company: Company, found: Plan) -> int:
    """Записывает суммы по плану, составленному с блокировкой задач.

    actor — None при автоматической загрузке.
    """
    written = changes(found)
    for row in found.rows:
        if row.task.id in written:
            row.task.amount_kopecks = written[row.task.id]
    audit.record(
        db,
        actor.id if actor else None,
        "task.odata_amounts",
        "company",
        company.id,
        {
            "month": _key(found.month),
            "tasks": [{"task_id": key, "kopecks": value} for key, value in written.items()],
        },
    )
    await db.commit()
    return len(written)
