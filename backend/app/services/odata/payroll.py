"""Чтение из 1С:Бухгалтерии 3.0 сумм по зарплате за месяц.

Берутся только итоги: выплаты и НДФЛ — из ведомостей на выплату зарплаты (в банк и в кассу),
страховые взносы и взносы на травматизм — из оборотов по кредиту счетов 69.09 и 69.11.
Сведения о сотрудниках не сохраняются и не показываются.
"""

import calendar
import logging
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

import httpx

from app.services.odata import client

logger = logging.getLogger(__name__)

PAYOUT_DOCUMENTS = (
    "Document_ВедомостьНаВыплатуЗарплатыВБанк",
    "Document_ВедомостьНаВыплатуЗарплатыВКассу",
)
PAYOUT_FIELDS = (
    "Date,Posted,DeletionMark,ПериодРегистрации,СпособВыплаты_Key,СуммаПоДокументу,ДатаВыплаты,"
    "Зарплата,НДФЛ"
)
# налог по основной ставке и с превышений лежит в разных колонках
NDFL_COLUMNS = (
    "Сумма",
    "СуммаСПревышения",
    "СуммаСПревышенияПоСтавке18",
    "СуммаСПревышенияПоСтавке20",
    "СуммаСПревышенияПоСтавке22",
)
INSURANCE_ACCOUNT = "69.09"
INJURY_ACCOUNT = "69.11"
# взносы ИП за себя начисляются здесь и к платежам за сотрудников не относятся
OWN_CONTRIBUTIONS = "69.06"

ADVANCE, SALARY, OTHER = "advance", "salary", "other"
_KINDS = {"аванс": ADVANCE, "зарплата": SALARY, "окончательныйрасчет": SALARY}

UNEXPECTED = "1С ответила в неожиданном формате: суммы не загружены"
EMPTY_DATE = date(1, 1, 1)


@dataclass(frozen=True)
class Payout:
    """Одна проведённая ведомость."""

    kind: str  # ADVANCE, SALARY или OTHER
    month: date  # первое число месяца, за который платят
    paid_on: date
    kopecks: int
    ndfl_kopecks: int


@dataclass(frozen=True)
class Payroll:
    month: date
    payouts: list[Payout]
    # обороты по кредиту за месяц
    insurance_kopecks: int
    injury_kopecks: int
    warnings: list[str]


def next_month(month: date, count: int = 1) -> date:
    years, index = divmod(month.month - 1 + count, 12)
    return date(month.year + years, index + 1, 1)


def _kopecks(value: object) -> int:
    rubles = Decimal(str(value or 0))
    return int((rubles * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def _date(value: object) -> date:
    return date.fromisoformat(str(value)[:10])


def _moment(day: date, time: str = "00:00:00") -> str:
    return f"datetime'{day.isoformat()}T{time}'"


class _Base:
    def __init__(
        self,
        url: str,
        username: str,
        password: str,
        transport: httpx.AsyncBaseTransport | None,
    ):
        self.url, self.username, self.password = url, username, password
        self.transport = transport

    async def rows(self, path: str, params: dict[str, str] | None = None) -> list[dict]:
        data = await client.get_json(
            f"{self.url}/{path}", self.username, self.password, self.transport, params
        )
        rows = data.get("value")
        if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
            raise client.OdataError(UNEXPECTED)
        return rows


async def _organisations(base: _Base, inn: str) -> list[str]:
    rows = await base.rows(
        "Catalog_Организации",
        {"$filter": f"ИНН eq '{inn}'", "$select": "Ref_Key,ИНН,DeletionMark"},
    )
    keys = [row["Ref_Key"] for row in rows if row.get("ИНН") == inn and not row.get("DeletionMark")]
    if not keys:
        raise client.OdataError(f"В этой базе 1С нет организации с ИНН {inn}")
    return keys


async def _kinds(base: _Base) -> dict[str, str]:
    """Способ выплаты → аванс, зарплата или прочее."""
    rows = await base.rows(
        "Catalog_СпособыВыплатыЗарплаты",
        {"$select": "Ref_Key,ХарактерВыплаты,СпособПолучения"},
    )
    kinds = {}
    for row in rows:
        name = row.get("ХарактерВыплаты") or row.get("СпособПолучения") or ""
        kinds[row["Ref_Key"]] = _KINDS.get(str(name).lower(), OTHER)
    return kinds


def _payout(row: dict, kinds: dict[str, str]) -> Payout:
    lines = row.get("Зарплата") or []
    total = sum(_kopecks(line.get("КВыплате")) for line in lines)
    if not lines:
        total = _kopecks(row.get("СуммаПоДокументу"))
    ndfl = sum(
        _kopecks(line.get(column)) for line in row.get("НДФЛ") or [] for column in NDFL_COLUMNS
    )
    paid_on = _date(row.get("ДатаВыплаты") or row["Date"])
    if paid_on == EMPTY_DATE:
        paid_on = _date(row["Date"])
    return Payout(
        kind=kinds.get(row.get("СпособВыплаты_Key"), OTHER),
        month=_date(row["ПериодРегистрации"]).replace(day=1),
        paid_on=paid_on,
        kopecks=total,
        ndfl_kopecks=ndfl,
    )


async def _payouts(
    base: _Base, organisations: list[str], month: date, warnings: list[str]
) -> list[Payout]:
    kinds = await _kinds(base)
    # с запасом: НДФЛ месяца включает выплаты за прошлый, а зарплату платят позже
    first, after = next_month(month, -1), next_month(month, 4)
    found, missing, unposted = [], [], 0
    for document in PAYOUT_DOCUMENTS:
        for organisation in organisations:
            query = {
                "$filter": (
                    f"Организация_Key eq guid'{organisation}' and Date ge {_moment(first)} "
                    f"and Date lt {_moment(after)}"
                ),
                "$select": PAYOUT_FIELDS,
            }
            try:
                rows = await base.rows(document, query)
            except client.OdataError as error:
                if error.status != 404:
                    raise
                missing.append(document)
                break
            for row in rows:
                if row.get("DeletionMark"):
                    continue
                if not row.get("Posted"):
                    unposted += _date(row["ПериодРегистрации"]).replace(day=1) == month
                    continue
                found.append(_payout(row, kinds))
    if len(missing) == len(PAYOUT_DOCUMENTS):
        raise client.OdataError(
            "Ведомости на выплату зарплаты недоступны: добавьте их в состав стандартного "
            "интерфейса OData в 1С"
        )
    for document in missing:
        warnings.append(f"Документы {document} не опубликованы в OData: они не учтены.")
    if unposted:
        warnings.append(f"Есть непроведённые ведомости за этот месяц ({unposted}): не учтены.")
    return found


async def _contributions(
    base: _Base, organisations: list[str], month: date, warnings: list[str]
) -> dict[str, int]:
    """Обороты по кредиту субсчетов счёта 69 за месяц: код счёта → копейки."""
    accounts = await base.rows("ChartOfAccounts_Хозрасчетный", {"$select": "Ref_Key,Code"})
    codes = {
        row["Ref_Key"]: str(row.get("Code", "")).strip()
        for row in accounts
        if str(row.get("Code", "")).startswith("69")
    }
    absent = {INSURANCE_ACCOUNT, INJURY_ACCOUNT} - set(codes.values())
    if absent:
        warnings.append(f"В плане счетов нет счёта {', '.join(sorted(absent))}.")
    last = month.replace(day=calendar.monthrange(month.year, month.month)[1])
    rows = await base.rows(
        "AccountingRegister_Хозрасчетный/Turnovers("
        f"StartPeriod={_moment(month)},EndPeriod={_moment(last, '23:59:59')})"
    )
    totals: dict[str, int] = {}
    for row in rows:
        code = codes.get(row.get("Account_Key"))
        if code and row.get("Организация_Key") in organisations:
            totals[code] = totals.get(code, 0) + _kopecks(row.get("СуммаTurnoverCr"))
    others = sorted(
        code
        for code, total in totals.items()
        if total
        and code not in (INSURANCE_ACCOUNT, INJURY_ACCOUNT)
        and not code.startswith(OWN_CONTRIBUTIONS)
    )
    if others:
        warnings.append(
            f"За месяц есть начисления на счетах {', '.join(others)}: в платежи они не входят."
        )
    return totals


async def read(
    url: str,
    username: str,
    password: str,
    inn: str,
    month: date,
    transport: httpx.AsyncBaseTransport | None = None,
) -> Payroll:
    """Всё нужное за месяц. Ошибки — client.OdataError."""
    base = _Base(url, username, password, transport)
    warnings: list[str] = []
    try:
        organisations = await _organisations(base, inn)
        payouts = await _payouts(base, organisations, month, warnings)
        totals = await _contributions(base, organisations, month, warnings)
    except (KeyError, TypeError, ValueError, AttributeError, InvalidOperation) as error:
        # в журнал — только вид ошибки: в ответе базы персональные данные
        logger.warning("Неожиданный ответ 1С: %s", type(error).__name__)
        raise client.OdataError(UNEXPECTED) from None
    return Payroll(
        month=month,
        payouts=payouts,
        insurance_kopecks=totals.get(INSURANCE_ACCOUNT, 0),
        injury_kopecks=totals.get(INJURY_ACCOUNT, 0),
        warnings=warnings,
    )
