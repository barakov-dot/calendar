"""Тексты и кнопки сообщений. Без разметки: названия из базы не интерпретируются."""

import calendar
from datetime import date

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, MessageEntity, WebAppInfo

from app.core.settings_store import AppSettings, get_store
from app.models import Company, Demand, Task, TaskKind
from app.services.rules.engine import MONTHS_GENITIVE

MESSAGE_LIMIT = 4000
LINES_PER_SECTION = 15


def money(kopecks: int) -> str:
    rubles = f"{kopecks // 100:,}".replace(",", " ")
    return f"{rubles},{kopecks % 100:02d} ₽"


def company_name(company: Company | None) -> str:
    return (company.short_name or company.name) if company else "Личное"


def short(day: date) -> str:
    return f"{day:%d.%m}"


def marker(due: date, current: date, settings: AppSettings | None = None) -> str:
    """Цветной кружок по числу дней до срока. Границы — в настройках уведомлений
    (по умолчанию: 7 и больше — зелёный, 2–6 — жёлтый, остальное и просрочка — красный)."""
    notifications = (settings or get_store().get()).notifications
    left = (due - current).days
    if left >= notifications.marker_green_days:
        return "🟢"
    return "🟡" if left >= notifications.marker_yellow_days else "🔴"


# Текст остаётся без разметки: жирное помечается служебными символами и превращается
# в entities при отправке (render), поэтому названия из базы по-прежнему не разбираются.
BOLD_ON = "\ue000"
BOLD_OFF = "\ue001"


def bold(text: str) -> str:
    return f"{BOLD_ON}{text}{BOLD_OFF}"


def render(text: str) -> tuple[str, list[MessageEntity]]:
    """Убирает пометки жирного и возвращает чистый текст и entities (смещения в UTF-16)."""
    plain: list[str] = []
    entities: list[MessageEntity] = []
    offset = 0  # в единицах UTF-16
    start: int | None = None
    for char in text:
        if char == BOLD_ON:
            start = offset
        elif char == BOLD_OFF:
            if start is not None and offset > start:
                entities.append(MessageEntity(type="bold", offset=start, length=offset - start))
            start = None
        else:
            plain.append(char)
            offset += 2 if ord(char) > 0xFFFF else 1
    return "".join(plain), entities


NDFL_HALVES = {
    "ndfl_notice": 1,
    "ndfl_payment": 1,
    "ndfl_end_notice": 2,
    "ndfl_end_payment": 2,
    "ndfl_december_notice": 3,
    "ndfl_december": 3,
}
WEEKDAYS = "понедельник вторник среда четверг пятница суббота воскресенье".split()


def ndfl_period(task: Task) -> str | None:
    """«23–30 ноября 2026 г.» для задач по НДФЛ с зарплаты; для остальных None."""
    half = NDFL_HALVES.get(task.rule_code or "")
    if half is None or not task.period_key:
        return None
    try:
        year, month = (int(part) for part in task.period_key.split("-"))
    except ValueError:
        return None
    if half == 1:
        days = "1–22"
    elif half == 2:
        days = f"23–{calendar.monthrange(year, month)[1]}"
    else:
        days = "23–31"
    return f"{days} {MONTHS_GENITIVE[month - 1]} {year} г."


def subject(task: Task) -> str:
    """Что за налог или отчёт и за какой период."""
    period = ndfl_period(task)
    return f"НДФЛ за период {period}" if period else task.title


def action_name(task: Task, settings: AppSettings | None = None) -> str:
    """Подпись из настроек: «Оплата» для платежей, «Сдача отчётности» для отчётов."""
    notifications = (settings or get_store().get()).notifications
    if task.kind == TaskKind.PAYMENT:
        return notifications.label_payment
    if task.kind in (TaskKind.REPORT, TaskKind.NOTICE):
        return notifications.label_report
    return ""


def action_line(task: Task, settings: AppSettings | None = None) -> str:
    """«Сдача отчётности по НДФЛ за период …», «Оплата НДФЛ за период …»,
    у остальных — «Оплата: НДС за 3 квартал 2026». Подпись жирная."""
    label = action_name(task, settings)
    text = subject(task)
    if not label:
        return text
    if ndfl_period(task):
        by = "по " if task.kind != TaskKind.PAYMENT else ""
        return f"{bold(label)} {by}{text}"
    return f"{bold(label + ':')} {text}"


def date_phrase(due: date, current: date) -> str:
    """«Завтра, 3 декабря»; дальше — «Понедельник, 7 декабря»."""
    left = (due - current).days
    day = f"{due.day} {MONTHS_GENITIVE[due.month - 1]}"
    names = {0: "Сегодня", 1: "Завтра", 2: "Послезавтра"}
    head = names.get(left) or WEEKDAYS[due.weekday()].capitalize()
    return f"{head}, {day}"


def task_entry(task: Task, company: Company | None, overdue: bool = False) -> str:
    first = action_line(task)
    if task.amount_kopecks is not None:
        first += f" — {money(task.amount_kopecks)}"
    second = company_name(company)
    if overdue:
        second += f" — срок был {short(task.due_date)}"
    return f"{first}\n{second}"


def plain_line(task: Task, company: Company) -> str:
    """Без кружка срочности: для сообщений о том, что уже сделано."""
    line = f"{company_name(company)}: {task.title} (до {short(task.due_date)})"
    if task.amount_kopecks is not None:
        line += f" — {money(task.amount_kopecks)}"
    return line


def days_word(count: int) -> str:
    if count % 10 == 1 and count % 100 != 11:
        return "день"
    if count % 10 in (2, 3, 4) and count % 100 not in (12, 13, 14):
        return "дня"
    return "дней"


def signature_reminder(task: Task, company: Company, current: date) -> str:
    left = (task.due_date - current).days
    rest = "истекает сегодня" if left == 0 else f"осталось {left} {days_word(left)}"
    return clip(
        f"{marker(task.due_date, current)} {company_name(company)}: {task.title} — "
        f"действует до {task.due_date:%d.%m.%Y}, {rest}"
    )


def demand_reminder(task: Task, company: Company, current: date, workdays: int) -> str:
    if task.due_date == current:
        rest = "срок сегодня"
    else:
        rest = f"осталось рабочих дней: {workdays}"
    text = (
        f"{marker(task.due_date, current)} 📄 {company_name(company)}\n{task.title}\n"
        f"До {task.due_date:%d.%m.%Y}, {rest}"
    )
    if task.amount_kopecks is not None:
        text += f"\nСумма: {money(task.amount_kopecks)}"
    return clip(text)


def demand_share(
    demand: Demand, name: str, response_label: str, company: Company, comment: str
) -> str:
    number = f" № {demand.number}" if demand.number else ""
    lines = [
        f"📄 {company_name(company)}",
        f"{name}{number} от {demand.doc_date:%d.%m.%Y}",
        f"Квитанция о приёме: {demand.receipt_date:%d.%m.%Y}",
        f"{response_label}: {demand.response_date:%d.%m.%Y}"
        if demand.response_date
        else "Деньги спишут со счёта в день решения или на следующий: платить отдельно не нужно",
    ]
    if demand.amount_kopecks is not None:
        lines.append(f"Сумма: {money(demand.amount_kopecks)}")
    if comment:
        lines.append(f"\n{comment}")
    return "\n".join(lines)


def block(heading: str, rows: list[tuple[Task, Company | None]], overdue: bool = False) -> str:
    entries = [task_entry(task, company, overdue) for task, company in rows[:LINES_PER_SECTION]]
    if len(rows) > LINES_PER_SECTION:
        entries.append(f"…и ещё {len(rows) - LINES_PER_SECTION}")
    return heading + "\n" + "\n\n".join(entries)


def section(title: str, rows: list[tuple[Task, Company | None]], current: date) -> str:
    """Простой список без деления по датам: «Просрочено», «Заполните сумму»."""
    late = title == "Просрочено"
    return block(f"{title}: {len(rows)}", rows, overdue=late)


def clip(text: str) -> str:
    return text if len(text) <= MESSAGE_LIMIT else text[: MESSAGE_LIMIT - 1] + "…"


def overview(
    header: str, rows: list[tuple[Task, Company | None]], current: date, days: int = 7
) -> str | None:
    """Просроченное и ближайшие дни, по датам, с количеством. None — сообщать нечего."""
    parts = []
    late = [row for row in rows if row[0].due_date < current]
    if late:
        parts.append(block(f"🔴 {bold(f'Просрочено: {len(late)}')}", late, overdue=True))
    coming = [row for row in rows if row[0].due_date >= current]
    if coming:
        title = "Сегодня" if days == 0 else f"Ближайшие {days} {days_word(days)}"
        parts.append(bold(f"{title}: {len(coming)}"))
    for due in sorted({row[0].due_date for row in coming}):
        heading = f"{marker(due, current)} {bold(date_phrase(due, current))}"
        parts.append(block(heading, [row for row in coming if row[0].due_date == due]))
    return clip("\n\n".join([header, *parts])) if parts else None


def client_reminder(task: Task, company: Company, current: date) -> str:
    label = action_name(task)
    left = (task.due_date - current).days
    if left < 0:
        when = f"срок прошёл {task.due_date.day} {MONTHS_GENITIVE[task.due_date.month - 1]}"
    elif left <= 2:
        when = date_phrase(task.due_date, current).lower()
    else:
        day = f"{task.due_date.day} {MONTHS_GENITIVE[task.due_date.month - 1]}"
        when = f"до {day} ({WEEKDAYS[task.due_date.weekday()]})"
    heading = f"{label} — {when}" if label else when.capitalize()
    lines = [
        f"{marker(task.due_date, current)} {bold(heading)}",
        subject(task),
        company_name(company),
    ]
    if task.amount_kopecks is not None:
        lines.append(f"Сумма: {money(task.amount_kopecks)}")
    if task.postponed_from:
        lines.append(f"Срок перенесён с {short(task.postponed_from)}")
    text = "\n".join(lines)
    if task.client_note:
        text += f"\n\n{task.client_note}"
    return clip(text)


def calendar_button(
    settings: AppSettings, text: str = "Открыть календарь", path: str = ""
) -> list[InlineKeyboardButton]:
    """Кнопка Mini App. Telegram открывает только https-адреса."""
    url = settings.telegram.mini_app_url
    if not url.startswith("https://"):
        return []
    return [InlineKeyboardButton(text=text, web_app=WebAppInfo(url=url.rstrip("/") + "/" + path))]


def keyboard(*rows: list[InlineKeyboardButton]) -> InlineKeyboardMarkup | None:
    found = [row for row in rows if row]
    return InlineKeyboardMarkup(inline_keyboard=found) if found else None


def paid_button(task_id: int) -> list[InlineKeyboardButton]:
    return [InlineKeyboardButton(text="Оплатил", callback_data=f"paid:{task_id}")]


def paid_choice(data: str, task: Task, company: Company | None) -> list[InlineKeyboardButton]:
    """Кнопка «Оплатил» в общем сообщении: подписано, за что именно."""
    what = f"{company_name(company)}: {task.title}" if company else task.title
    text = f"Оплатил: {what}"
    text = text if len(text) <= 60 else text[:59] + "…"
    return [InlineKeyboardButton(text=text, callback_data=data)]


def unpaid_button(task_id: int) -> list[InlineKeyboardButton]:
    return [InlineKeyboardButton(text="Отменить отметку", callback_data=f"unpaid:{task_id}")]
