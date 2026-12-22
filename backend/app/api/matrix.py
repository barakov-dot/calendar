"""Сводная таблица сроков. Сотрудникам и клиентам — по доступным им организациям."""

from datetime import date, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel

from app.api.deps import CurrentUser, Database
from app.core.settings_store import get_settings
from app.services import matrix, tasks

router = APIRouter()

MAX_PERIOD = timedelta(days=400)


class Column(BaseModel):
    key: str
    title: str
    kind: str
    due_date: date
    # платёж из своей задачи или напоминания
    own_payment: bool
    group: Literal["payments", "demands"] | None


class Row(BaseModel):
    id: int
    name: str
    # ooo | ip
    entity_type: str


class Cell(BaseModel):
    company_id: int
    column: str
    task_id: int
    status: str
    due_date: date
    amount_kopecks: int | None
    # срок раньше начала ведения календаря: не считается пропущенным
    before_start: bool
    postponed: bool


class Matrix(BaseModel):
    today: date
    columns: list[Column]
    companies: list[Row]
    cells: list[Cell]


@router.get("/matrix")
async def read_matrix(
    user: CurrentUser,
    db: Database,
    date_from: Annotated[date, Query(alias="from")],
    date_to: Annotated[date, Query(alias="to")],
) -> Matrix:
    if not timedelta(0) <= date_to - date_from <= MAX_PERIOD:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Конец периода должен быть не раньше начала, период — не больше года",
        )
    show_notices = get_settings().tasks.show_notices_to_clients
    columns, companies, cells = await matrix.build(db, user, show_notices, date_from, date_to)
    return Matrix(today=tasks.today(), columns=columns, companies=companies, cells=cells)
