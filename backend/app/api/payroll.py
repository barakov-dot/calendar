"""Загрузка сумм по зарплате из 1С. Бухгалтер загружает только по своим организациям;
адрес и пароль базы задаёт руководитель (api/odata.py)."""

from datetime import date

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field

from app.api.companies import Staff, StaffCompany
from app.api.deps import Database
from app.models import Company, OdataConnection, TaskStatus
from app.services import tasks
from app.services.odata import amounts, client, payroll, secret

router = APIRouter(prefix="/companies/{company_id}/payroll")

NOT_CONFIGURED = "Подключение к 1С не настроено"
CHANGED = "Пока вы смотрели, суммы или платежи изменились. Загрузите ещё раз и проверьте."


class MonthIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    month: str = Field(pattern=r"^20\d\d-(0[1-9]|1[0-2])$")


class Amount(BaseModel):
    model_config = ConfigDict(extra="forbid")

    task_id: int
    kopecks: int


class ApplyIn(MonthIn):
    # то, что пользователь видел в предпросмотре и подтвердил
    amounts: list[Amount] = Field(min_length=1, max_length=50)


class StateOut(BaseModel):
    configured: bool


class RowOut(BaseModel):
    task_id: int
    title: str
    due_date: date
    status: TaskStatus
    current_kopecks: int | None
    new_kopecks: int | None
    kept: str
    source: str
    note: str


class PlanOut(BaseModel):
    month: str
    rows: list[RowOut]
    warnings: list[str]


class AppliedOut(BaseModel):
    written: int


def _out(month: str, found: amounts.Plan) -> PlanOut:
    return PlanOut(
        month=month,
        warnings=found.warnings,
        rows=[
            RowOut(
                task_id=row.task.id,
                title=row.task.title,
                due_date=row.task.due_date,
                status=row.task.status,
                current_kopecks=row.task.amount_kopecks,
                new_kopecks=row.new_kopecks,
                kept=row.kept,
                source=row.source,
                note=row.note,
            )
            for row in found.rows
        ],
    )


async def _read(db: Database, company: Company, month: str) -> payroll.Payroll:
    if company.is_archived:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Организация в архиве")
    found = await db.get(OdataConnection, company.id)
    if found is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, NOT_CONFIGURED)
    try:
        password = secret.decrypt(found.password_encrypted)
        return await payroll.read(
            found.url,
            found.username,
            password,
            company.inn,
            date.fromisoformat(f"{month}-01"),
        )
    except (client.OdataError, secret.SecretError) as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from None


@router.get("")
async def state(company: StaffCompany, db: Database) -> StateOut:
    return StateOut(configured=await db.get(OdataConnection, company.id) is not None)


@router.post("/preview")
async def preview(body: MonthIn, company: StaffCompany, db: Database) -> PlanOut:
    data = await _read(db, company, body.month)
    return _out(body.month, await amounts.plan(db, company, data, tasks.today()))


@router.post("/apply")
async def apply(body: ApplyIn, company: StaffCompany, user: Staff, db: Database) -> AppliedOut:
    # база читается заново: записываются только суммы, совпавшие с показанными
    data = await _read(db, company, body.month)
    found = await amounts.plan(db, company, data, tasks.today(), lock=True)
    if amounts.changes(found) != {item.task_id: item.kopecks for item in body.amounts}:
        raise HTTPException(status.HTTP_409_CONFLICT, CHANGED)
    return AppliedOut(written=await amounts.apply(db, user, company, found))
