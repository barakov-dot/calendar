"""Настройка подключения организации и проверка связи."""

from datetime import UTC, datetime

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Company, OdataConnection, User
from app.services import audit
from app.services.odata import client, secret

EMPTY_LIST = (
    "Соединение есть, но список объектов пуст: в 1С не настроен состав стандартного "
    "интерфейса OData"
)


class ConnectionSettingsError(Exception):
    """Текст показывается пользователю."""


async def save(
    db: AsyncSession, actor: User, company: Company, url: str, username: str, password: str
) -> OdataConnection:
    """Пустой пароль — оставить прежний; для нового сервера пароль вводится заново."""
    try:
        url = client.normalize_url(url)
        found = await db.get(OdataConnection, company.id)
        if found is not None and not password and not client.same_server(found.url, url):
            # иначе сохранённый пароль можно было бы отправить на чужой адрес
            raise ConnectionSettingsError("Адрес сервера изменился: введите пароль заново")
        if found is None:
            found = OdataConnection(company_id=company.id, password_encrypted="")
            db.add(found)
        if password or not found.password_encrypted:
            found.password_encrypted = secret.encrypt(password)
    except (client.OdataError, secret.SecretError) as error:
        raise ConnectionSettingsError(str(error)) from None
    found.url, found.username, found.updated_by = url, username, actor.id
    found.checked_at = found.check_ok = found.kinds = None
    found.check_message = ""
    # с новыми настройками автозагрузка выполняется сразу
    found.auto_checked_at, found.auto_message = None, ""
    # адрес и логин в журнал не пишутся
    audit.record(db, actor.id, "odata.save", "company", company.id)
    await db.commit()
    return found


async def set_auto(db: AsyncSession, actor: User, found: OdataConnection, enabled: bool) -> None:
    """Включает ежедневную загрузку налога АУСН; первая — в течение минуты."""
    found.auto_ausn, found.updated_by = enabled, actor.id
    found.auto_checked_at, found.auto_message = None, ""
    audit.record(db, actor.id, "odata.auto", "company", found.company_id, {"auto_ausn": enabled})
    await db.commit()


async def check(
    db: AsyncSession, found: OdataConnection, transport: httpx.AsyncBaseTransport | None = None
) -> None:
    try:
        password = secret.decrypt(found.password_encrypted)
        kinds = await client.check(found.url, found.username, password, transport)
    except (client.OdataError, secret.SecretError) as error:
        found.check_ok, found.check_message, found.kinds = False, str(error), None
    else:
        found.check_ok, found.kinds = True, kinds
        found.check_message = "" if kinds else EMPTY_LIST
    found.checked_at = datetime.now(UTC)
    await db.commit()


async def remove(db: AsyncSession, actor: User, found: OdataConnection) -> None:
    audit.record(db, actor.id, "odata.delete", "company", found.company_id)
    await db.delete(found)
    await db.commit()
