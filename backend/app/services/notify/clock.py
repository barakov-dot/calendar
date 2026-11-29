"""Когда пользователю пора присылать напоминания: в выбранное им время и в его поясе."""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Literal, get_args
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.settings_store import AppSettings
from app.models import NotificationSettings
from app.services.calendar.workdays import WorkCalendar
from app.services.notify.queue import enqueue

# часовые пояса России, от Калининграда до Камчатки
TimeZone = Literal[
    "Europe/Kaliningrad",
    "Europe/Moscow",
    "Europe/Samara",
    "Asia/Yekaterinburg",
    "Asia/Omsk",
    "Asia/Krasnoyarsk",
    "Asia/Irkutsk",
    "Asia/Yakutsk",
    "Asia/Vladivostok",
    "Asia/Magadan",
    "Asia/Kamchatka",
]
TIME_ZONES = get_args(TimeZone)
# позже этого времени по Москве напоминания дня уже не откладываются
LAST_MOMENT = time(23, 45)


@dataclass(frozen=True)
class Own:
    """Личный выбор пользователя; пусто — как в настройках сервиса."""

    time: str | None = None
    zone: str | None = None
    weekends: bool | None = None


class Clock:
    """Один проход планировщика: день — по времени компании, час и выходные — у каждого свои."""

    def __init__(
        self,
        settings: AppSettings,
        calendar: WorkCalendar,
        now: datetime,
        current: date,
        own: dict[int, Own],
    ) -> None:
        self.settings = settings
        self.now = now
        self.current = current
        self.own = own
        self.workday = calendar.is_workday(current)
        # сколько нерабочих дней идёт сразу после сегодняшнего
        self.days_off = 0
        while not calendar.is_workday(current + timedelta(days=self.days_off + 1)):
            self.days_off += 1

    @classmethod
    async def load(
        cls,
        db: AsyncSession,
        settings: AppSettings,
        calendar: WorkCalendar,
        now: datetime,
        current: date,
    ) -> "Clock":
        rows = await db.execute(
            select(
                NotificationSettings.user_id,
                NotificationSettings.digest_time,
                NotificationSettings.timezone,
                NotificationSettings.weekends,
            )
        )
        own = {user_id: Own(*values) for user_id, *values in rows}
        return cls(settings, calendar, now, current, own)

    def weekends(self, user_id: int) -> bool:
        chosen = self.own.get(user_id, Own()).weekends
        return not self.settings.notifications.digest_workdays_only if chosen is None else chosen

    def ahead(self, user_id: int) -> int:
        """На сколько дней вперёд напомнить сегодня: то, что пришлось бы на выходные,
        получающий только по рабочим дням узнаёт заранее."""
        return 0 if self.weekends(user_id) else self.days_off

    def ready(self, user_id: int) -> bool:
        if not self.workday and not self.weekends(user_id):
            return False
        own = self.own.get(user_id, Own())
        business = ZoneInfo(self.settings.company.timezone)
        wanted = datetime.combine(
            self.current,
            time.fromisoformat(own.time or self.settings.notifications.digest_time),
            ZoneInfo(own.zone) if own.zone else business,
        )
        # иначе поздний час западного пояса наступал бы уже в следующий день и пропадал
        latest = datetime.combine(self.current, LAST_MOMENT, business)
        return self.now >= min(wanted, latest)

    async def put(
        self,
        db: AsyncSession,
        user_id: int,
        kind: str,
        scheduled_for: date,
        task_id: int | None = None,
    ) -> None:
        """Ставит в очередь, если у получателя уже наступило его время."""
        if self.ready(user_id):
            await enqueue(db, user_id, kind, scheduled_for, task_id)
