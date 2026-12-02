"""Пример уведомлений с текущими настройками: на выдуманных данных, без базы."""

import logging
from datetime import date, timedelta

from app.core.config import get_config
from app.core.settings_store import get_store
from app.models import Company, Task, TaskKind
from app.services.notify import messages
from app.services.telegram.client import TelegramClient
from app.services.telegram.connect import REQUEST_TIMEOUT

logger = logging.getLogger(__name__)

SAMPLE_COMPANIES = ('ООО "Образец"', 'ООО "Пример"')


def _task(due: date, kind: str, rule: str, key: str, title: str, amount: int | None = None) -> Task:
    return Task(
        kind=kind,
        rule_code=rule,
        period_key=key,
        title=title,
        due_date=due,
        amount_kopecks=amount,
    )


def sample_texts(current: date) -> list[str]:
    """[план бухгалтеру, напоминание клиенту]: тексты с пометками жирного."""
    first, second = (Company(name=name, short_name=name) for name in SAMPLE_COMPANIES)
    month = f"{(current.replace(day=1) - timedelta(days=1)):%Y-%m}"
    tomorrow = current + timedelta(days=1)
    notice = _task(tomorrow, TaskKind.NOTICE, "ndfl_end_notice", month, "НДФЛ: уведомление")
    payment = _task(
        current + timedelta(days=5), TaskKind.PAYMENT, "ndfl_end_payment", month, "НДФЛ", 11887900
    )
    late = _task(
        current - timedelta(days=1), TaskKind.PAYMENT, "", "", "Страховые взносы за месяц", 5220000
    )
    rows = [
        (late, second),
        (notice, first),
        (_task(tomorrow, TaskKind.NOTICE, "ndfl_end_notice", month, "НДФЛ: уведомление"), second),
        (payment, first),
    ]
    digest = messages.overview(f"Пример: план на {messages.short(current)}", rows, current)
    reminder = messages.client_reminder(
        _task(tomorrow, TaskKind.PAYMENT, "ndfl_end_payment", month, "НДФЛ", 11887900),
        first,
        current,
    )
    return [digest or "", "Пример напоминания клиенту:\n\n" + reminder]


async def send_preview(chat_id: int, current: date) -> str | None:
    """None — отправлено; иначе причина ошибки."""
    config = get_config()
    if config.bot_token is None:
        return "BOT_TOKEN не задан"
    client = TelegramClient(get_store(), config)
    try:
        bot = await client.get_bot()
        for text in sample_texts(current):
            plain, entities = messages.render(text)
            await bot.send_message(
                chat_id, plain, entities=entities or None, request_timeout=REQUEST_TIMEOUT
            )
    except Exception as error:
        logger.warning("Пример уведомлений не отправлен: %s", type(error).__name__)
        return f"Не удалось отправить: {type(error).__name__}"
    finally:
        await client.close()
    return None
