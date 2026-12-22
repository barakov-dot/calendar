"""Счёт на оплату или аванс: реквизиты из текста PDF. Текст не сохраняется и не логируется."""

import re
from dataclasses import dataclass
from datetime import date

from app.services.rules.engine import MONTHS_GENITIVE


class DocumentError(Exception):
    """Текст показывается пользователю."""


@dataclass(frozen=True)
class Invoice:
    number: str
    date: date
    supplier: str
    supplier_inn: str
    buyer: str
    buyer_inn: str
    buyer_kpp: str
    kopecks: int
    # «срок оплаты до» по документу
    deadline: date
    advance: bool
    purpose: str


HEADER = re.compile(
    r"СЧ[ЕЁ]Т(?:\s+на\s+оплату)?\s*(?:№|N)\s*(\S{1,40})\s+от\s+"
    r"(\d{1,2}\.\d{2}\.\d{4}|\d{1,2}\s+[а-я]+\s+\d{4})",
    re.IGNORECASE,
)
# 1 234,56 или 7 800.00: разряды отделяются пробелами
MONEY = re.compile(r"(?<![\d,.])(\d{1,3}(?: \d{3})+|\d+)[,.](\d\d)(?![\d%])")
DEADLINE = re.compile(
    r"(?:срок\s+оплаты|оплатить\s+не\s+позднее|оплатить\s+до)\s*:?\s*(?:до\s*)?"
    r"(\d{1,2}\.\d{2}\.\d{4})",
    re.IGNORECASE,
)
FORMS = (
    ("Публичное акционерное общество", "ПАО"),
    ("Непубличное акционерное общество", "АО"),
    ("Акционерное общество", "АО"),
    ("Общество с ограниченной ответственностью", "ООО"),
    ("Индивидуальный предприниматель", "ИП"),
)


def _date(text: str) -> date:
    parts = text.split() if " " in text else text.split(".")
    month = parts[1].lower()
    number = MONTHS_GENITIVE.index(month) + 1 if month.isalpha() else int(month)
    return date(int(parts[2]), number, int(parts[0]))


def _first(pattern: str, text: str) -> str:
    match = re.search(pattern, text)
    return match[1].strip(" ,;") if match else ""


def _short(name: str) -> str:
    for long, short in FORMS:
        name = re.sub(long, short, name, flags=re.IGNORECASE)
    return name[:150]


def _total(text: str) -> int | None:
    """Сумма из строки «ИТОГО к оплате»; в табличной строке итог с налогом — наибольший."""
    match = re.search(r"(?:ИТОГО|Всего)\s+к\s+оплате", text, re.IGNORECASE)
    if not match:
        return None
    rest = text[match.end() : match.end() + 200]
    rest = re.split(
        r"срок\s+оплаты|в\s+т\.\s?ч|при\s+оплате|всего\s+наименований", rest, flags=re.IGNORECASE
    )[0]
    sums = [int(whole.replace(" ", "")) * 100 + int(part) for whole, part in MONEY.findall(rest)]
    return max(sums, default=None)


def parse_invoice(text: str) -> Invoice | None:
    """None — это не счёт. DocumentError — счёт, но прочитан не полностью."""
    header = HEADER.search(text)
    if header is None:
        return None
    text = " ".join(text.replace("\xa0", " ").split())
    header = HEADER.search(text)

    buyer = re.search(
        r"ИНН\s*/?\s*(?:КПП)?\s*покупателя\s*:?\s*(\d{12}|\d{10})(?:\s*/\s*(\d{9}))?", text
    ) or re.search(
        r"(?:Покупатель|Плательщик|Заказчик)\b.{0,300}?ИНН\s*:?\s*(\d{12}|\d{10})"
        r"(?:\s*,?\s*(?:/|КПП)\s*:?\s*(\d{9}))?",
        text,
    )
    deadline = DEADLINE.search(text)
    kopecks = _total(text)
    missing = [
        name
        for name, found in (
            ("ИНН покупателя", buyer),
            ("сумма «ИТОГО к оплате»", kopecks),
            ("срок оплаты", deadline),
        )
        if not found
    ]
    if missing:
        raise DocumentError(f"Это счёт, но в нём не найдены: {', '.join(missing)}")
    try:
        issued, due = _date(header[2]), _date(deadline[1])
    except (ValueError, IndexError):
        raise DocumentError("Это счёт, но дата в нём не читается") from None

    supplier = _first(
        r"(?:Получатель|Поставщик(?:\s*\(Исполнитель\))?|Исполнитель)\s*:\s*"
        r"(.{2,200}?)\s*(?:Адрес|ИНН|,\s*ИНН)",
        text,
    )
    supplier_inn = _first(r"ИНН\s*/?\s*(?:КПП)?\s*получателя\s*:?\s*(\d{10,12})", text) or _first(
        r"(?:Получатель|Поставщик|Исполнитель)\b.{0,300}?ИНН\s*:?\s*(\d{10,12})", text
    )
    purpose = _first(
        r"НАЗНАЧЕНИЕ ПЛАТЕЖА\s*:\s*(.{5,400}?по счету\s*№\s*[0-9A-Za-zА-Яа-я/\-]+)", text
    )
    return Invoice(
        number=header[1].rstrip(".,"),
        date=issued,
        supplier=_short(supplier) or "Поставщик",
        supplier_inn=supplier_inn,
        buyer=_short(_first(r"Покупатель\s*:\s*(.{2,200}?)\s*(?:Договор|Адрес|ИНН|,)", text)),
        buyer_inn=buyer[1],
        buyer_kpp=buyer[2] or "",
        kopecks=kopecks,
        deadline=due,
        advance="предварительный платеж" in text.lower()
        or "предварительный платёж" in text.lower(),
        purpose=purpose,
    )
