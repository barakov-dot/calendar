"""Автоматическая загрузка налога АУСН: раз в день за два прошедших месяца.

Действуют те же ограничения, что и при загрузке по кнопке: оплаченные и введённые вручную
суммы не меняются.
"""

import logging
from datetime import date, datetime
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Company, OdataConnection
from app.services.notify.messages import money
from app.services.odata import amounts, ausn, client, secret
from app.services.odata.payroll import next_month

logger = logging.getLogger(__name__)

# с этого часа по времени компании идёт очередная ежедневная загрузка
HOUR = 7


def _due(found: OdataConnection, now: datetime) -> bool:
    if found.auto_checked_at is None:
        return True
    return now.hour >= HOUR and found.auto_checked_at.astimezone(now.tzinfo).date() < now.date()


async def _load(
    db: AsyncSession,
    company: Company,
    found: OdataConnection,
    current: date,
    transport: httpx.AsyncBaseTransport | None,
) -> str:
    password = secret.decrypt(found.password_encrypted)
    results, check = [], []
    for back in (2, 1):
        month = next_month(current.replace(day=1), -back)
        data = await ausn.read(found.url, found.username, password, company.inn, month, transport)
        plan = await amounts.plan_ausn(db, company, data, lock=True)
        name = f"{month.month:02d}.{month.year}"
        if data.warnings:
            check.append(name)
        written = amounts.changes(plan)
        if written:
            await amounts.apply(db, None, company, plan)
            results.append(f"за {name} записано {money(next(iter(written.values())))}")
        else:
            # снимает блокировку задач
            await db.commit()
            row = plan.rows[0] if plan.rows else None
            if row is None:
                results.append(f"за {name} платежа в календаре нет")
            elif data.kopecks is None:
                results.append(f"за {name} в 1С нет суммы")
            elif row.task.amount_kopecks == data.kopecks:
                results.append(f"за {name} без изменений")
            else:
                results.append(f"за {name} не меняется: {row.kept}")
    message = "; ".join(results).capitalize() + "."
    if check:
        message += f" Есть предупреждения за {', '.join(check)}: проверьте загрузкой по кнопке."
    return message


async def run_due(
    db: AsyncSession,
    now: datetime,
    timezone: str,
    transport: httpx.AsyncBaseTransport | None = None,
) -> int:
    """Загружает всем, кому пора. Возвращает число обработанных организаций."""
    local = now.astimezone(ZoneInfo(timezone))
    query = (
        select(OdataConnection.company_id)
        .join(Company, Company.id == OdataConnection.company_id)
        .where(
            OdataConnection.auto_ausn.is_(True),
            Company.is_archived.is_(False),
            Company.main_regime.in_(amounts.AUSN),
        )
        .order_by(OdataConnection.company_id)
    )
    done = 0
    for company_id in list(await db.scalars(query)):
        found = await db.get(OdataConnection, company_id, populate_existing=True)
        if found is None or not _due(found, local):
            continue
        company = await db.get(Company, company_id, populate_existing=True)
        try:
            message = await _load(db, company, found, local.date(), transport)
        except (client.OdataError, secret.SecretError) as error:
            await db.rollback()
            message = str(error)
        except Exception:
            # сбой по одной организации не останавливает остальные
            logger.exception("Не удалось загрузить налог АУСН, организация %s", company_id)
            await db.rollback()
            message = "Не удалось загрузить: подробности в журнале сервера"
        found = await db.get(OdataConnection, company_id, populate_existing=True)
        found.auto_checked_at, found.auto_message = now, message
        await db.commit()
        done += 1
    return done
