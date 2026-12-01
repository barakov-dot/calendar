"""Подключение организации к 1С. Только администратору и главному бухгалтеру:
по этим адресам сервер сам обращается в сеть и хранит пароли баз."""

from datetime import datetime

from fastapi import APIRouter, HTTPException, Response, status
from pydantic import BaseModel, ConfigDict, Field

from app.api.companies import NOT_FOUND
from app.api.deps import Database, ManagerUser
from app.models import Company, OdataConnection
from app.services.odata import connection

router = APIRouter(prefix="/companies/{company_id}/odata")

NOT_CONFIGURED = "Подключение к 1С не настроено"


class OdataIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)

    url: str = Field(min_length=1, max_length=500)
    username: str = Field(min_length=1, max_length=200)
    # пусто — не менять сохранённый
    password: str = Field("", max_length=200)


class AutoIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    auto_ausn: bool


class OdataOut(BaseModel):
    configured: bool
    url: str = ""
    username: str = ""
    # сам пароль не отдаётся никогда
    has_password: bool = False
    checked_at: datetime | None = None
    check_ok: bool | None = None
    check_message: str = ""
    kinds: dict[str, int] | None = None
    auto_ausn: bool = False
    auto_checked_at: datetime | None = None
    auto_message: str = ""


def _out(found: OdataConnection | None) -> OdataOut:
    if found is None:
        return OdataOut(configured=False)
    return OdataOut(
        configured=True,
        url=found.url,
        username=found.username,
        has_password=bool(found.password_encrypted),
        checked_at=found.checked_at,
        check_ok=found.check_ok,
        check_message=found.check_message,
        kinds=found.kinds,
        auto_ausn=found.auto_ausn,
        auto_checked_at=found.auto_checked_at,
        auto_message=found.auto_message,
    )


async def _company(db: Database, company_id: int) -> Company:
    company = await db.get(Company, company_id)
    if company is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, NOT_FOUND)
    return company


async def _existing(db: Database, company_id: int) -> OdataConnection:
    await _company(db, company_id)
    found = await db.get(OdataConnection, company_id)
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, NOT_CONFIGURED)
    return found


@router.get("")
async def read(company_id: int, _: ManagerUser, db: Database) -> OdataOut:
    await _company(db, company_id)
    return _out(await db.get(OdataConnection, company_id))


@router.put("")
async def save(company_id: int, body: OdataIn, user: ManagerUser, db: Database) -> OdataOut:
    company = await _company(db, company_id)
    try:
        found = await connection.save(
            db, user, company, body.url, body.username.strip(), body.password
        )
    except connection.ConnectionSettingsError as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from None
    return _out(found)


@router.patch("")
async def set_auto(company_id: int, body: AutoIn, user: ManagerUser, db: Database) -> OdataOut:
    found = await _existing(db, company_id)
    await connection.set_auto(db, user, found, body.auto_ausn)
    return _out(found)


@router.post("/check")
async def check(company_id: int, _: ManagerUser, db: Database) -> OdataOut:
    found = await _existing(db, company_id)
    await connection.check(db, found)
    return _out(found)


@router.delete("", status_code=status.HTTP_204_NO_CONTENT)
async def delete(company_id: int, user: ManagerUser, db: Database) -> Response:
    await connection.remove(db, user, await _existing(db, company_id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)
