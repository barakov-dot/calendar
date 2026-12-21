"""Налог при АУСН за месяц из 1С:Бухгалтерии 3.0.

Сумму считает налоговая; 1С получает её из сервиса АУСН и хранит в регистре сведений
«Налоговые начисления АУСН». Расчёт («Расчет налога АУСН») нужен для сверки.
"""

import logging
from dataclasses import dataclass
from datetime import date
from decimal import InvalidOperation

import httpx

from app.services.notify.messages import money
from app.services.odata import client
from app.services.odata.payroll import (
    EMPTY_DATE,
    UNEXPECTED,
    _Base,
    _date,
    _kopecks,
    _moment,
    _organisations,
    next_month,
)

logger = logging.getLogger(__name__)

ACCRUALS = "InformationRegister_НалоговыеНачисленияАУСН"
CALCULATION = "InformationRegister_РасчетНалогаАУСН"
# вид начисления → знак
SIGNS = {"Налог": 1, "КорректировкаНаУвеличение": 1, "КорректировкаНаУменьшение": -1}
NOT_PUBLISHED = (
    "Регистр «Налоговые начисления АУСН» недоступен: включите АУСН в 1С и добавьте регистр "
    "в состав стандартного интерфейса OData"
)


@dataclass(frozen=True)
class AusnTax:
    month: date
    # None — записывать нечего: начисления или суммы в нём нет
    kopecks: int | None
    source: str
    warnings: list[str]


def _period(organisation: str, month: date) -> dict[str, str]:
    return {
        "$filter": (
            f"Организация_Key eq guid'{organisation}' and НалоговыйПериод ge {_moment(month)} "
            f"and НалоговыйПериод lt {_moment(next_month(month))}"
        )
    }


def _asked(rows: list[dict]) -> date | None:
    """Когда 1С последний раз получала эти сведения."""
    days = [_date(row["ДатаЗапроса"]) for row in rows if row.get("ДатаЗапроса")]
    return max((day for day in days if day != EMPTY_DATE), default=None)


def _row_kopecks(row: dict) -> int:
    sign = SIGNS[row["ТипНачисления"]]
    accrued, reduced = _kopecks(row.get("Начислено")), _kopecks(row.get("Уменьшено"))
    if sign < 0:
        # сумма уменьшения лежит в одной из двух колонок
        return -abs(accrued or reduced)
    return accrued - reduced


def _compose(month: date, rows: list[dict], calculations: list[dict]) -> AusnTax:
    warnings: list[str] = []
    asked = _asked(rows)
    source = "начисления ФНС" + (f", получены {asked:%d.%m.%Y}" if asked else "")
    unknown = sorted({str(row.get("ТипНачисления")) for row in rows} - set(SIGNS))
    total = None
    if unknown:
        warnings.append(
            f"Неизвестный вид начисления в 1С ({', '.join(unknown)}): сумма не загружается."
        )
    elif rows:
        total = sum(_row_kopecks(row) for row in rows)
        # Признак «в обработке» сам по себе не мешает: помощник АУСН в 1С показывает
        # такую сумму как данные ФНС. Предупреждаем, если расчёт её не подтверждает.
        busy = any(row.get("ВОбработке") for row in rows)
        if len(rows) > 1 or any(_kopecks(row.get("Уменьшено")) for row in rows):
            accrued = sum(_row_kopecks(row | {"Уменьшено": 0}) for row in rows)
            warnings.append(
                f"Есть корректировки или уменьшения: начислено с корректировками {money(accrued)}, "
                f"к уплате {money(total)}. Сверьте с помощником АУСН в 1С."
            )
        if total <= 0:
            warnings.append(
                "Начисление в 1С ещё обрабатывается, суммы в нём нет."
                if busy
                else "Налог к уплате за этот месяц равен нулю: платёж не меняется."
            )
            total = None
        elif busy and not any(_kopecks(item.get("Сумма")) == total for item in calculations[:1]):
            warnings.append(
                "В 1С начисление помечено «в обработке». Сверьте сумму с помощником АУСН."
            )

    for found in calculations[:1]:
        calculated = _kopecks(found.get("Сумма"))
        if found.get("ПредварительныйРасчет"):
            warnings.append("Расчёт налога в 1С предварительный.")
        if not rows and calculated:
            warnings.append(
                f"Начисления ещё нет, есть только расчёт на {money(calculated)}: он не загружается."
            )
        elif total is not None and calculated and calculated != total:
            warnings.append(
                f"Расчёт налога в 1С ({money(calculated)}) отличается от начисления. Проверьте."
            )
        if rate := found.get("СтавкаНалога"):
            source += f", ставка {rate}%"
    return AusnTax(month, total, source, warnings)


async def read(
    url: str,
    username: str,
    password: str,
    inn: str,
    month: date,
    transport: httpx.AsyncBaseTransport | None = None,
) -> AusnTax:
    """Налог за месяц. Ошибки — client.OdataError."""
    base = _Base(url, username, password, transport)
    try:
        rows: list[dict] = []
        calculations: list[dict] = []
        for organisation in await _organisations(base, inn):
            try:
                rows += await base.rows(ACCRUALS, _period(organisation, month))
            except client.OdataError as error:
                if error.status == 404:
                    raise client.OdataError(NOT_PUBLISHED) from None
                raise
            try:
                calculations += await base.rows(CALCULATION, _period(organisation, month))
            except client.OdataError as error:
                # расчёт нужен только для сверки
                if error.status != 404:
                    raise
        return _compose(month, rows, calculations)
    except (KeyError, TypeError, ValueError, AttributeError, InvalidOperation) as error:
        logger.warning("Неожиданный ответ 1С: %s", type(error).__name__)
        raise client.OdataError(UNEXPECTED) from None
