"""Сводная таблица: организации по строкам, сроки по столбцам, в клетке — состояние задачи."""

from datetime import date

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import accessible_company_ids_query, visible_task_condition
from app.models import Company, Task, TaskKind, TaskSource, User
from app.services.task_state import before_start

# платежи по патентам: у каждого патента свой срок и название, отдельные столбцы
# растягивали бы таблицу
PATENT_RULE = "patent_payment"
# порядок столбцов с одним сроком: сначала документы, потом платежи
KIND_ORDER = (TaskKind.NOTICE, TaskKind.REPORT, TaskKind.PAYMENT, TaskKind.OTHER)


def _column_key(task: Task) -> str:
    """Один и тот же срок у разных организаций. Дни выплат у каждой свои — это разные
    столбцы; срок, перенесённый вручную, остаётся в своём."""
    what = f"{task.rule_code}|{task.period_key}|{task.part}" if task.rule_code else task.title
    return f"{task.kind}|{what}|{task.original_due_date.isoformat()}"


async def build(
    db: AsyncSession, user: User, show_notices: bool, date_from: date, date_to: date
) -> tuple[list[dict], list[dict], list[dict]]:
    """(столбцы, организации, клетки) в пределах доступного пользователю."""
    name = func.coalesce(func.nullif(Company.short_name, ""), Company.name)
    accessible = Company.id.in_(accessible_company_ids_query(user))
    active = Company.is_archived.is_(False)
    companies = [
        {"id": company_id, "name": title, "entity_type": entity_type}
        for company_id, title, entity_type in await db.execute(
            select(Company.id, name, Company.entity_type)
            .where(accessible, active)
            .order_by(func.lower(name))
        )
    ]
    rows = await db.execute(
        select(Task, Company)
        .join(Company, Company.id == Task.company_id)
        .where(
            visible_task_condition(user, show_notices),
            active,
            # у подписей свой раздел: каждая дала бы отдельный столбец
            Task.signature_id.is_(None),
            Task.due_date.between(date_from, date_to),
        )
        .order_by(Task.due_date, Task.id)
    )
    columns: dict[str, dict] = {}
    cells = []
    for task, company in rows:
        key = _column_key(task)
        column = columns.get(key)
        demand = task.demand_id is not None
        # задачи требований заведены как свои, но скрывать их вместе с арендой нельзя
        own_payment = (
            task.source == TaskSource.CUSTOM and task.kind == TaskKind.PAYMENT and not demand
        )
        # в какой общий столбец на странице складывается этот; пусто — остаётся отдельным
        if task.kind == TaskKind.PAYMENT and (
            own_payment or demand or task.rule_code == PATENT_RULE
        ):
            group = "payments"
        else:
            group = "demands" if demand else None
        if column is None or column["moved"] and not task.due_overridden:
            columns[key] = {
                "key": key,
                "title": task.title,
                "kind": task.kind,
                # платёж, заведённый людьми (аренда и т. п.), а не по налоговым правилам
                "own_payment": own_payment,
                "group": group,
                # дата в заголовке — обычная, а не перенесённая у одной организации
                "due_date": task.due_date,
                "moved": task.due_overridden,
            }
        cells.append(
            {
                "company_id": company.id,
                "column": key,
                "task_id": task.id,
                "status": task.status,
                "due_date": task.due_date,
                "amount_kopecks": task.amount_kopecks,
                "before_start": before_start(task, company),
                "postponed": task.postponed_from is not None,
            }
        )
    ordered = sorted(
        columns.values(),
        key=lambda item: (item["due_date"], KIND_ORDER.index(item["kind"]), item["title"]),
    )
    return ordered, companies, cells
