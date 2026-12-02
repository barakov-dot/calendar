from datetime import UTC, date, datetime, timedelta

import pytest
from pydantic import ValidationError
from sqlalchemy import select

from app.core.config import get_config
from app.core.settings_store import AppSettings, get_store
from app.core.settings_store import NotificationSettings as NotificationsSection
from app.models import CompanyMember, Notification, NotificationSettings, Role, Task
from app.services.calendar.workdays import load_missing_years
from app.services.notify.messages import (
    action_line,
    bold,
    client_reminder,
    date_phrase,
    marker,
    ndfl_period,
    overview,
    render,
)
from app.services.notify.planner import plan, workdays_until
from app.services.notify.queue import enqueue
from app.services.notify.sender import deliver
from app.services.telegram.factory import create_bot, resolve_proxy
from tests.factories import auth, link_client, make_company, make_user
from tests.fakes import FakeSocks5, FakeTelegram
from tests.rules_helpers import CALENDAR_DIR, work_calendar

# четверг, 10:00 по Москве
NOW = datetime(2026, 11, 26, 7, 0, tzinfo=UTC)
TODAY = date(2026, 11, 26)


def day(offset: int) -> date:
    return TODAY + timedelta(days=offset)


async def add_task(db, company, due: date, **fields) -> Task:
    values = {
        "company_id": company.id if company else None,
        "source": "custom",
        "kind": "payment",
        "title": "Налог",
        "due_date": due,
        "original_due_date": due,
        "client_visible": True,
        "amount_kopecks": 3333334,
    } | fields
    task = Task(**values)
    db.add(task)
    await db.commit()
    return task


@pytest.fixture
async def world(db, secrets):
    await load_missing_years(db, CALENDAR_DIR)
    get_store().update({"telegram": {"mini_app_url": "https://cal.example/"}})
    accountant = await make_user(db, 100, first_name="Борис")
    payer = await make_user(db, 200, Role.CLIENT, first_name="Пётр")
    viewer = await make_user(db, 300, Role.CLIENT)
    company = await make_company(db, accountant, short_name="ООО «Ромашка»")
    await link_client(db, company, payer, can_mark_paid=True)
    await link_client(db, company, viewer)
    return locals()


async def queued(db) -> set[tuple[int, str, int | None]]:
    rows = await db.scalars(select(Notification).execution_options(populate_existing=True))
    return {(row.user_id, row.type, row.task_id) for row in rows}


async def run_plan(db, now=NOW) -> set:
    await plan(db, get_store().get(), now)
    return await queued(db)


@pytest.fixture
async def telegram():
    async with FakeTelegram() as fake:
        yield fake


@pytest.fixture
async def bot(telegram, secrets):
    bot = create_bot(get_config(), None, telegram.api("127.0.0.1"))
    yield bot
    await bot.session.close()


async def send(db, bot, now=NOW) -> int:
    return await deliver(db, bot, get_store().get(), now, pause=0)


async def statuses(db) -> list[str]:
    rows = await db.scalars(
        select(Notification).order_by(Notification.id).execution_options(populate_existing=True)
    )
    return [row.status for row in rows]


def test_workdays_until_counts_working_days_only():
    calendar = work_calendar()

    assert workdays_until(calendar, TODAY, day(0)) == 0
    assert workdays_until(calendar, TODAY, day(4)) == 2  # пт и пн
    assert workdays_until(calendar, date(2026, 12, 30), date(2027, 1, 12)) == 2


async def test_client_reminders_by_offsets(db, world):
    company, payer, viewer = world["company"], world["payer"], world["viewer"]
    due = {offset: await add_task(db, company, day(offset)) for offset in (0, 1, 2, 3, 7, 8)}
    hidden = await add_task(db, company, day(3), client_visible=False)
    report = await add_task(db, company, day(3), kind="report", amount_kopecks=None)
    paid = await add_task(db, company, day(3), status="paid")

    found = await run_plan(db)

    reminded = {task_id for user, kind, task_id in found if (user, kind) == (payer.id, "reminder")}
    assert reminded == {due[0].id, due[1].id, due[3].id, due[7].id}
    assert {t for u, k, t in found if (u, k) == (viewer.id, "reminder")} == reminded
    assert not reminded & {hidden.id, report.id, paid.id}
    assert await run_plan(db) == found  # повторный запуск без дублей


async def test_personal_offsets_and_switches(db, world):
    company, payer, viewer = world["company"], world["payer"], world["viewer"]
    two = await add_task(db, company, day(2))
    today = await add_task(db, company, day(0))
    db.add(NotificationSettings(user_id=payer.id, offsets_days=[2], on_due_day=False))
    member = await db.get_one(CompanyMember, (company.id, viewer.id))
    member.receive_reminders = False
    await db.commit()

    found = {(u, t) for u, k, t in await run_plan(db) if k == "reminder"}

    assert found == {(payer.id, two.id)}
    assert (payer.id, today.id) not in found


async def test_nothing_at_night(db, world):
    await add_task(db, world["company"], day(0), amount_kopecks=None, needs_amount=True)

    assert await run_plan(db, datetime(2026, 11, 26, 3, 0, tzinfo=UTC)) == set()


@pytest.mark.parametrize(
    ("moment", "expected"),
    [
        (datetime(2026, 11, 26, 5, 59, tzinfo=UTC), False),  # 08:59
        (datetime(2026, 11, 26, 6, 0, tzinfo=UTC), True),  # 09:00
        (datetime(2026, 11, 28, 7, 0, tzinfo=UTC), False),  # суббота
    ],
)
async def test_digest_time_and_workdays(db, world, moment, expected):
    found = await run_plan(db, moment)

    assert ((world["accountant"].id, "digest", None) in found) is expected


async def test_digest_is_not_duplicated_and_can_be_disabled(db, world):
    await run_plan(db)
    await run_plan(db)
    assert [k for _, k, _ in await queued(db)].count("digest") == 1

    get_store().update({"notifications": {"digest_workdays_only": False}})
    db.add(NotificationSettings(user_id=world["accountant"].id, daily_digest=False))
    await db.commit()
    saturday = datetime(2026, 11, 28, 7, 0, tzinfo=UTC)
    assert [k for _, k, _ in await run_plan(db, saturday)].count("digest") == 1


async def test_fill_amount_and_overdue(db, world):
    company, accountant, payer = world["company"], world["accountant"], world["payer"]
    soon = await add_task(db, company, day(6), amount_kopecks=None, needs_amount=True)
    far = await add_task(db, company, day(14), amount_kopecks=None, needs_amount=True)
    filled = await add_task(db, company, day(5), needs_amount=True)
    late = await add_task(db, company, day(-1))
    old = await add_task(db, company, day(-10))

    found = await run_plan(db)

    assert {t for _, k, t in found if k == "fill_amount"} == {soon.id}
    assert {(u, t) for u, k, t in found if k == "overdue"} == {
        (accountant.id, late.id),
        (payer.id, late.id),  # клиенту — только тому, кто платит сам
    }
    assert not {far.id, filled.id, old.id} & {t for _, k, t in found if k == "overdue"}


async def test_unreachable_users_get_nothing(db, world):
    world["accountant"].bot_blocked = True
    world["payer"].is_active = False
    world["viewer"].telegram_id = -5
    await db.commit()
    await add_task(db, world["company"], day(0))

    assert await run_plan(db) == set()


async def test_messages_and_buttons(db, world, bot, telegram):
    await add_task(db, world["company"], date(2026, 12, 3), client_note="Реквизиты у бухгалтера")
    await run_plan(db)

    await send(db, bot)

    sent = {
        chat: (text, kb) for (chat, text), kb in zip(telegram.sent, telegram.keyboards, strict=True)
    }
    text, buttons = sent[200]
    assert text.startswith(
        "🟢 Оплата — до 3 декабря (четверг)\nНалог\nООО «Ромашка»\nСумма: 33 333,34 ₽"
    )
    assert "Реквизиты у бухгалтера" in text
    assert [b["text"] for b in buttons] == ["Оплатил", "Открыть календарь"]
    assert buttons[1]["web_app"]["url"] == "https://cal.example/"
    assert [b["text"] for b in sent[300][1]] == ["Открыть календарь"]
    digest, _ = sent[100]
    assert "Четверг, 3 декабря\nОплата: Налог — 33 333,34 ₽\nООО «Ромашка»" in digest
    assert set(await statuses(db)) == {"sent"}
    assert await send(db, bot) == 0


async def test_empty_digest_is_not_sent(db, world, bot, telegram):
    await run_plan(db)

    assert await send(db, bot) == 0
    assert await statuses(db) == ["skipped"]


async def test_paid_task_stops_reminders(db, world, bot, telegram):
    task = await add_task(db, world["company"], day(1))
    await run_plan(db)
    task.status = "paid"
    await db.commit()

    await send(db, bot)

    assert telegram.sent == []
    assert set(await statuses(db)) == {"skipped"}


async def test_accountant_messages_are_grouped(db, world, bot, telegram):
    for number in range(3):
        await add_task(
            db,
            world["company"],
            day(2),
            title=f"П{number}",
            amount_kopecks=None,
            needs_amount=True,
            client_visible=False,
        )
    await run_plan(db)

    await send(db, bot)

    # план на день и «заполните сумму» — одним сообщением
    (text,) = [text for chat, text in telegram.sent if chat == 100]
    assert text.startswith("Доброе утро") and "Заполните сумму: 3" in text
    assert all(f"П{number}" in text.split("Заполните сумму")[1] for number in range(3))


async def test_queue_waits_while_telegram_is_unavailable(db, world, telegram, secrets):
    task = await add_task(db, world["company"], day(1))
    await enqueue(db, world["payer"].id, "reminder", TODAY, task.id)
    await db.commit()
    async with FakeSocks5() as dead:
        port = dead.port
    settings = get_store().update(
        {"telegram": {"proxy": {"enabled": True, "host": "127.0.0.1", "port": port}}}
    )
    broken = create_bot(get_config(), resolve_proxy(settings, None), telegram.api())

    assert await send(db, broken) == 0
    await broken.session.close()
    row = await db.scalar(select(Notification).execution_options(populate_existing=True))
    assert (row.status, row.attempts) == ("pending", 1)
    assert row.next_attempt_at == NOW + timedelta(seconds=30)

    working = create_bot(get_config(), None, telegram.api("127.0.0.1"))
    assert await send(db, working, NOW + timedelta(seconds=10)) == 0  # ещё рано
    assert await send(db, working, NOW + timedelta(hours=2)) == 1
    await working.session.close()
    assert await statuses(db) == ["sent"]


async def test_stale_reminder_is_dropped_after_outage(db, world, bot, telegram):
    task = await add_task(db, world["company"], day(1))
    await enqueue(db, world["payer"].id, "reminder", TODAY, task.id)
    await enqueue(db, world["accountant"].id, "digest", TODAY)
    await db.commit()

    await send(db, bot, NOW + timedelta(days=3))

    assert telegram.sent == []
    assert await statuses(db) == ["skipped", "skipped"]


async def test_blocked_bot(db, world, bot, telegram):
    await add_task(db, world["company"], day(1))
    await run_plan(db)
    telegram.failures[200] = (403, "Forbidden: bot was blocked by the user", {})

    await send(db, bot)

    await db.refresh(world["payer"])
    assert world["payer"].bot_blocked is True
    assert 300 in [chat for chat, _ in telegram.sent]  # остальные получили
    assert "failed" in await statuses(db)


@pytest.mark.parametrize(
    ("failure", "status"),
    [
        ((429, "Too Many Requests: retry after 7", {"retry_after": 7}), "pending"),
        ((400, "Bad Request: chat not found", {}), "failed"),
    ],
)
async def test_telegram_errors(db, world, bot, telegram, failure, status):
    task = await add_task(db, world["company"], day(1))
    await enqueue(db, world["payer"].id, "reminder", TODAY, task.id)
    await db.commit()
    telegram.failures[200] = failure

    await send(db, bot)

    assert await statuses(db) == [status]
    if status == "pending":
        row = await db.scalar(select(Notification).execution_options(populate_existing=True))
        assert row.next_attempt_at == NOW + timedelta(seconds=7)


async def test_unlinked_client_gets_nothing(db, world, bot, telegram):
    task = await add_task(db, world["company"], day(1))
    outsider = await make_user(db, 400, Role.CLIENT)
    await enqueue(db, outsider.id, "reminder", TODAY, task.id)
    await db.commit()

    await send(db, bot)

    assert telegram.sent == []
    assert await statuses(db) == ["skipped"]


@pytest.mark.parametrize(
    ("left", "circle"),
    [(30, "🟢"), (7, "🟢"), (6, "🟡"), (2, "🟡"), (1, "🔴"), (0, "🔴"), (-1, "🔴")],
)
def test_colour_of_circle(left, circle):
    assert marker(day(left), TODAY) == circle


@pytest.mark.parametrize(
    ("left", "circle"),
    [(30, "🟢"), (14, "🟢"), (13, "🟡"), (5, "🟡"), (4, "🔴"), (0, "🔴"), (-3, "🔴")],
)
def test_colour_of_circle_follows_settings(left, circle):
    custom = AppSettings(notifications={"marker_green_days": 14, "marker_yellow_days": 5})
    assert marker(day(left), TODAY, custom) == circle


@pytest.mark.parametrize(("green", "yellow"), [(5, 5), (3, 7), (7, 0), (1, 1)])
def test_marker_days_must_be_ordered(green, yellow):
    with pytest.raises(ValidationError):
        NotificationsSection(marker_green_days=green, marker_yellow_days=yellow)


async def test_circles_in_every_list(db, world, bot, telegram):
    for offset in (-1, 3, 7):
        await add_task(db, world["company"], day(offset), title=f"Через {offset}")
    await run_plan(db)

    await send(db, bot)

    digest = next(text for chat, text in telegram.sent if text.startswith("Доброе утро"))
    lines = {line.split(" ")[0] for line in digest.splitlines() if line[:1] and line[0] in "🔴🟡🟢"}
    assert lines == {"🔴", "🟡", "🟢"}
    (reminder,) = [text for chat, text in telegram.sent if chat == 200]
    assert {part[0] for part in reminder.split("\n\n")[1:]} == {"🔴", "🟡", "🟢"}


@pytest.mark.parametrize("rule", ["salary_advance", "salary_payment"])
async def test_salary_reminder_only_on_payday(db, world, rule):
    company, payer = world["company"], world["payer"]
    tasks_ = {
        offset: await add_task(
            db, company, day(offset), source="rule", rule_code=rule, period_key=str(offset)
        )
        for offset in (-1, 0, 1, 3, 7)
    }
    # и тому, кто отключил напоминание в день срока для налогов
    db.add(NotificationSettings(user_id=payer.id, on_due_day=False))
    await db.commit()

    found = await run_plan(db)

    mine = {(kind, task_id) for user, kind, task_id in found if user == payer.id}
    assert mine == {("reminder", tasks_[0].id)}


@pytest.mark.parametrize(
    ("own", "utc_hour", "expected"),
    [
        # по умолчанию 09:00 по Москве
        ({}, 5, False),
        ({}, 6, True),
        ({"digest_time": "07:00"}, 4, True),
        ({"digest_time": "12:00"}, 8, False),
        # 09:00 в Екатеринбурге — это 07:00 по Москве, в Калининграде — 10:00
        ({"timezone": "Asia/Yekaterinburg"}, 4, True),
        ({"timezone": "Europe/Kaliningrad"}, 6, False),
        ({"timezone": "Europe/Kaliningrad"}, 7, True),
        # поздний час западного пояса не уезжает на следующий день
        ({"digest_time": "23:30", "timezone": "Europe/Kaliningrad"}, 20, True),
    ],
)
async def test_everyone_gets_reminders_at_own_time(db, world, own, utc_hour, expected):
    for name in ("payer", "accountant"):
        db.add(NotificationSettings(user_id=world[name].id, **own))
    await add_task(db, world["company"], day(0))
    moment = NOW.replace(hour=utc_hour, minute=50 if utc_hour == 20 else 0)

    await run_plan(db, moment)

    rows = (await db.scalars(select(Notification))).all()
    kinds = {(row.user_id, row.type) for row in rows}
    assert ((world["accountant"].id, "digest") in kinds) == expected
    assert any(user_id == world["payer"].id for user_id, _ in kinds) == expected


async def test_time_zone_is_saved_and_checked(client, world):
    url, headers = "/api/me/notification-settings", auth(world["payer"])

    saved = await client.put(url, json={"timezone": "Asia/Omsk"}, headers=headers)
    wrong = await client.put(url, json={"timezone": "Mars/Base"}, headers=headers)

    assert saved.json()["timezone"] == "Asia/Omsk", saved.text
    assert saved.json()["defaults"]["timezone"] == "Europe/Moscow"
    assert wrong.status_code == 422


async def test_client_gets_one_message_with_all_payments(db, world, bot, telegram):
    first = await add_task(db, world["company"], day(1), title="НДС")
    second = await add_task(db, world["company"], day(1), title="Взносы")
    await run_plan(db)

    await send(db, bot)

    sent = [
        (text, keyboard)
        for (chat, text), keyboard in zip(telegram.sent, telegram.keyboards, strict=True)
        if chat == 200
    ]
    assert len(sent) == 1
    text, buttons = sent[0]
    assert text.startswith("Напоминания на 26.11") and "НДС" in text and "Взносы" in text
    assert [(button["text"], button.get("callback_data")) for button in buttons] == [
        ("Оплатил: НДС", f"paid:{first.id}"),
        ("Оплатил: Взносы", f"paid:{second.id}"),
        ("Открыть календарь", None),
    ]
    assert set(await statuses(db)) == {"sent"}


# суббота 28.11 и воскресенье 29.11; пятница — 27.11
FRIDAY = datetime(2026, 11, 27, 7, 0, tzinfo=UTC)
SATURDAY = datetime(2026, 11, 28, 7, 0, tzinfo=UTC)


@pytest.mark.parametrize("moment", [SATURDAY, SATURDAY + timedelta(days=1)])
async def test_nothing_on_days_off_unless_chosen(db, world, moment):
    task = await add_task(db, world["company"], date(2026, 11, 30), amount_kopecks=None)
    await add_task(db, world["company"], date(2026, 11, 27))

    assert await run_plan(db, moment) == set()

    db.add(NotificationSettings(user_id=world["payer"].id, weekends=True, offsets_days=[2, 1]))
    await db.commit()
    found = await run_plan(db, moment)

    assert {user for user, _, _ in found} == {world["payer"].id}
    assert (world["payer"].id, "reminder", task.id) in found


async def test_friday_covers_the_weekend(db, world):
    # за 2 и за 1 день до срока приходятся на субботу и воскресенье
    monday = await add_task(db, world["company"], date(2026, 11, 30))
    sunday = await add_task(db, world["company"], date(2026, 11, 29))
    later = await add_task(db, world["company"], date(2026, 12, 2))
    db.add(NotificationSettings(user_id=world["payer"].id, offsets_days=[1], on_due_day=True))
    await db.commit()

    found = await run_plan(db, FRIDAY)

    mine = {task for user, kind, task in found if (user, kind) == (world["payer"].id, "reminder")}
    assert mine == {monday.id, sunday.id}
    assert later.id not in mine


async def test_overdue_survives_new_year_holidays(db, world):
    task = await add_task(db, world["company"], date(2026, 12, 30))

    found = await run_plan(db, datetime(2027, 1, 11, 7, 0, tzinfo=UTC))

    assert (world["accountant"].id, "overdue", task.id) in found


def test_render_turns_marks_into_bold_entities():
    text, entities = render(f"🔴 {bold('Оплата:')} ООО: налог")

    assert text == "🔴 Оплата: ООО: налог"
    # эмодзи занимает два знака UTF-16
    assert [(e.type, e.offset, e.length) for e in entities] == [("bold", 3, 7)]


def test_render_ignores_broken_marks():
    cut = bold("Оплата:")[:-1]  # конец пометки обрезан
    assert render(f"{cut} х") == ("Оплата: х", [])


def bold_parts(text: str, entities) -> set[str]:
    raw = text.encode("utf-16-le")
    return {
        raw[e["offset"] * 2 : (e["offset"] + e["length"]) * 2].decode("utf-16-le") for e in entities
    }


@pytest.mark.parametrize(
    ("kind", "rule", "key", "title", "expected"),
    [
        ("payment", None, None, "НДС за III квартал", "Оплата: НДС за III квартал"),
        (
            "payment",
            "ndfl_end_payment",
            "2026-11",
            "x",
            "Оплата НДФЛ за период 23–30 ноября 2026 г.",
        ),
        ("payment", "ndfl_payment", "2026-11", "x", "Оплата НДФЛ за период 1–22 ноября 2026 г."),
        ("payment", "ndfl_december", "2026-12", "x", "Оплата НДФЛ за период 23–31 декабря 2026 г."),
        (
            "notice",
            "ndfl_end_notice",
            "2026-11",
            "x",
            "Сдача отчётности по НДФЛ за период 23–30 ноября 2026 г.",
        ),
        (
            "notice",
            "ndfl_end_notice",
            "2027-02",
            "x",
            "Сдача отчётности по НДФЛ за период 23–28 февраля 2027 г.",
        ),
        (
            "notice",
            None,
            None,
            "Транспортный налог: уведомление за 2026 год",
            "Сдача отчётности: Транспортный налог: уведомление за 2026 год",
        ),
        ("report", None, None, "6-НДФЛ за год", "Сдача отчётности: 6-НДФЛ за год"),
        ("other", None, None, "Позвонить клиенту", "Позвонить клиенту"),
    ],
)
async def test_action_line(db, world, kind, rule, key, title, expected):
    task = await add_task(
        db, world["company"], day(3), kind=kind, rule_code=rule, period_key=key, title=title
    )

    text, entities = render(action_line(task))

    assert text == expected
    assert len(entities) == (0 if kind == "other" else 1)


def test_ndfl_period_only_for_salary_ndfl():
    assert ndfl_period(Task(rule_code="usn_advance", period_key="2026-Q3")) is None
    assert ndfl_period(Task(rule_code="ndfl_payment", period_key="bad")) is None


@pytest.mark.parametrize(
    ("offset", "text"),
    [
        (0, "Сегодня, 26 ноября"),
        (1, "Завтра, 27 ноября"),
        (2, "Послезавтра, 28 ноября"),
        (4, "Понедельник, 30 ноября"),
    ],
)
def test_date_phrase(offset, text):
    assert date_phrase(day(offset), TODAY) == text


async def test_overview_groups_by_date(db, world):
    company = world["company"]
    rows = [
        (await add_task(db, company, day(-1), title="Старое"), company),
        (
            await add_task(
                db,
                company,
                day(1),
                kind="notice",
                rule_code="ndfl_end_notice",
                period_key="2026-11",
                title="x",
                amount_kopecks=None,
            ),
            company,
        ),
        (await add_task(db, company, day(1), title="Налог", amount_kopecks=None), company),
        (await add_task(db, company, day(5), title="Позже"), company),
    ]

    text = overview("Доброе утро", rows, TODAY)
    name = company.short_name or company.name

    assert text == "\n\n".join(
        [
            "Доброе утро",
            f"🔴 \ue000Просрочено: 1\ue001\n\ue000Оплата:\ue001 Старое — 33 333,34 ₽\n{name}"
            " — срок был 25.11",
            "\ue000Ближайшие 7 дней: 3\ue001",
            f"🔴 \ue000Завтра, 27 ноября\ue001\n\ue000Сдача отчётности\ue001 "
            f"по НДФЛ за период 23–30 ноября 2026 г.\n{name}"
            f"\n\n\ue000Оплата:\ue001 Налог\n{name}",
            f"🟡 \ue000Вторник, 1 декабря\ue001\n\ue000Оплата:\ue001 Позже — 33 333,34 ₽\n{name}",
        ]
    )


async def test_overview_limits_lines_per_date(db, world):
    company = world["company"]
    rows = [(await add_task(db, company, day(1), title=f"Д{n}"), company) for n in range(17)]

    text = overview("Заголовок", rows, TODAY)

    assert text.count("Оплата:") == 15 and text.endswith("…и ещё 2")


async def test_client_reminder_wording(db, world):
    company = world["company"]
    task = await add_task(
        db, company, day(1), rule_code="ndfl_end_payment", period_key="2026-11", title="x"
    )

    text, entities = render(client_reminder(task, company, TODAY))

    name = company.short_name or company.name
    assert (
        text == f"🔴 Оплата — завтра, 27 ноября\nНДФЛ за период 23–30 ноября 2026 г.\n{name}"
        "\nСумма: 33 333,34 ₽"
    )
    assert bold_parts(text, [e.model_dump() for e in entities]) == {"Оплата — завтра, 27 ноября"}
    assert client_reminder(task, company, day(2)).startswith(
        "🔴 \ue000Оплата — срок прошёл 27 ноября"
    )
    assert "сегодня, 27 ноября" in client_reminder(task, company, day(1))


async def test_digest_sends_bold_action(db, world, bot, telegram):
    await add_task(db, world["company"], day(3), kind="notice", title="НДФЛ: уведомление")
    await add_task(db, world["company"], day(4), title="Налог")
    await run_plan(db)

    await send(db, bot)

    index = next(i for i, (_, text) in enumerate(telegram.sent) if text.startswith("Доброе утро"))
    text = telegram.sent[index][1]
    assert "Сдача отчётности: " in text and "Оплата: " in text and "\ue000" not in text
    assert {"Сдача отчётности:", "Оплата:"} <= bold_parts(text, telegram.entities[index])


async def test_labels_follow_settings(db, world):
    custom = AppSettings(notifications={"label_payment": " К оплате: ", "label_report": ""})
    pay = await add_task(db, world["company"], day(3))
    report = await add_task(db, world["company"], day(3), kind="report", title="Отчёт")

    assert render(action_line(pay, custom))[0] == "К оплате: Налог"
    assert action_line(report, custom) == "Отчёт"


def test_preview_texts_use_settings_and_invented_data():
    from app.services.notify.preview import sample_texts

    digest, client_text = sample_texts(TODAY)
    plain, entities = render(digest)

    assert "Сдача отчётности по НДФЛ за период 1–31 октября" not in plain
    assert 'по НДФЛ за период 23–31 октября 2026 г.\nООО "Образец"' in plain
    assert "Просрочено" in plain and "Завтра, 27 ноября" in plain
    assert len(entities) >= 5 and "\ue000" not in plain
    assert "Оплата — завтра, 27 ноября" in client_text


async def test_overview_counts_for_today_command(db, world):
    company = world["company"]
    rows = [(await add_task(db, company, TODAY, title="Сегодняшнее"), company)]

    text = overview("Сегодня", rows, TODAY, days=0)

    assert "\ue000Сегодня: 1\ue001" in text and "Просрочено" not in text
