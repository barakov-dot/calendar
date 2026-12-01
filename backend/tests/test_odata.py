"""Подключение организации к 1С по OData. Адреса и пароли выдуманы."""

import base64
import json

import httpx
import pytest
from sqlalchemy import select

from app.models import AuditLog, OdataConnection, Role
from app.services.odata import client as odata
from app.services.odata import connection, secret
from tests.factories import auth, make_company, make_user

pytestmark = pytest.mark.usefixtures("secrets")

PASSWORD = "пароль-для-теста"
BODY = {"url": "http://1c.example/base", "username": "Обмен", "password": PASSWORD}
ROOT = "http://1c.example/base/odata/standard.odata"


@pytest.fixture
async def world(db):
    admin = await make_user(db, 1, Role.ADMIN)
    chief = await make_user(db, 2, Role.CHIEF)
    accountant = await make_user(db, 3)
    company = await make_company(db, accountant)
    url = f"/api/companies/{company.id}/odata"
    return locals()


@pytest.mark.parametrize(
    "written",
    [
        "1c.example/base",
        "http://1c.example/base/",
        " http://1c.example/base/odata ",
        "http://1c.example/base/odata/standard.odata/",
        "http://1c.example/base/odata/standard.odata/$metadata?x=1",
        "http:\\\\1c.example\\base",
    ],
)
def test_any_spelling_leads_to_the_interface_root(written):
    assert odata.normalize_url(written) == ROOT


@pytest.mark.parametrize(
    "written", ["ftp://1c.example", "http://", "http://user:pass@1c.example/base", "http://x:port"]
)
def test_bad_address_is_rejected(written):
    with pytest.raises(odata.OdataError):
        odata.normalize_url(written)


async def test_password_is_encrypted_and_never_returned(client, db, world):
    headers = auth(world["admin"])

    saved = await client.put(world["url"], json=BODY, headers=headers)
    shown = await client.get(world["url"], headers=headers)

    assert saved.status_code == 200, saved.text
    assert (saved.json()["url"], saved.json()["has_password"]) == (ROOT, True)
    assert PASSWORD not in saved.text + shown.text
    row = await db.scalar(select(OdataConnection))
    assert PASSWORD not in row.password_encrypted
    assert secret.decrypt(row.password_encrypted) == PASSWORD
    journal = (await db.scalars(select(AuditLog))).all()
    assert PASSWORD not in json.dumps([item.payload for item in journal], ensure_ascii=False)


async def test_empty_password_keeps_saved_only_for_the_same_server(client, db, world):
    headers = auth(world["chief"])
    await client.put(world["url"], json=BODY, headers=headers)

    same = await client.put(
        world["url"], json=BODY | {"url": "1c.example/other", "password": ""}, headers=headers
    )
    foreign = await client.put(
        world["url"],
        json=BODY | {"url": "http://evil.example/base", "password": ""},
        headers=headers,
    )

    assert same.status_code == 200, same.text
    assert foreign.status_code == 422 and "пароль заново" in foreign.json()["detail"]
    row = await db.scalar(select(OdataConnection).execution_options(populate_existing=True))
    assert "evil" not in row.url
    assert secret.decrypt(row.password_encrypted) == PASSWORD


@pytest.mark.parametrize("method", ["get", "put", "delete"])
async def test_accountant_has_no_access(client, world, method):
    options = {"json": BODY} if method == "put" else {}

    response = await getattr(client, method if method != "put" else "put")(
        world["url"], headers=auth(world["accountant"]), **options
    )

    assert response.status_code == 403


def server(status=200, body=None, error=None, seen=None):
    def handle(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        if error:
            raise error
        content = body if isinstance(body, bytes) else json.dumps(body).encode()
        return httpx.Response(status, content=content)

    return httpx.MockTransport(handle)


SERVICE = {
    "odata.metadata": f"{ROOT}/$metadata",
    "value": [
        {"name": "Catalog_Организации", "url": "Catalog_Организации"},
        {"name": "Catalog_Контрагенты", "url": "Catalog_Контрагенты"},
        {"name": "Document_Платеж", "url": "Document_Платеж"},
    ],
}


async def saved_connection(client, db, world) -> OdataConnection:
    await client.put(world["url"], json=BODY, headers=auth(world["admin"]))
    return await db.get(OdataConnection, world["company"].id)


async def test_successful_check_counts_objects(client, db, world):
    found = await saved_connection(client, db, world)
    seen: list[httpx.Request] = []
    # 1С отдаёт UTF-8 с меткой порядка байт
    body = b"\xef\xbb\xbf" + json.dumps(SERVICE, ensure_ascii=False).encode()

    await connection.check(db, found, server(body=body, seen=seen))

    assert (found.check_ok, found.kinds, found.check_message) == (
        True,
        {"Catalog": 2, "Document": 1},
        "",
    )
    (request,) = seen
    assert request.method == "GET" and str(request.url).endswith("/standard.odata/?$format=json")
    scheme, value = request.headers["authorization"].split()
    assert (scheme, base64.b64decode(value).decode()) == ("Basic", f"Обмен:{PASSWORD}")


async def test_empty_list_is_explained(client, db, world):
    found = await saved_connection(client, db, world)

    await connection.check(db, found, server(body={"value": []}))

    assert found.check_ok is True and "состав стандартного интерфейса" in found.check_message


@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        ({"status": 401, "body": b""}, "логин или пароль"),
        ({"status": 403, "body": b""}, "Доступ запрещён"),
        ({"status": 404, "body": b"<html>"}, "OData не найден"),
        ({"status": 302, "body": b""}, "перенаправляет"),
        (
            {"status": 500, "body": {"odata.error": {"message": {"value": "Нет прав"}}}},
            "Ответ 1С: Нет прав",
        ),
        ({"body": b"<html>login</html>"}, "не похож на OData"),
        ({"body": {"other": 1}}, "не похож на OData"),
        ({"error": httpx.ConnectError("refused")}, "Нет связи"),
        ({"error": httpx.ConnectError("CERTIFICATE_VERIFY_FAILED")}, "Сертификат"),
        ({"error": httpx.ReadTimeout("slow")}, "не ответил"),
    ],
)
async def test_failures_are_explained_without_secrets(client, db, world, reply, expected):
    found = await saved_connection(client, db, world)

    await connection.check(db, found, server(**reply))

    assert found.check_ok is False and expected in found.check_message
    assert PASSWORD not in found.check_message


async def test_check_endpoint_and_removal(client, db, world, monkeypatch):
    headers = auth(world["admin"])
    assert (await client.post(f"{world['url']}/check", headers=headers)).status_code == 404
    await client.put(world["url"], json=BODY, headers=headers)

    async def answer(*_args, **_kwargs):
        return {"Catalog": 1}

    monkeypatch.setattr(odata, "check", answer)
    checked = await client.post(f"{world['url']}/check", headers=headers)
    changed = await client.put(world["url"], json=BODY, headers=headers)
    removed = await client.delete(world["url"], headers=headers)

    assert (checked.json()["check_ok"], checked.json()["kinds"]) == (True, {"Catalog": 1})
    # после изменения настроек прежняя проверка не показывается
    assert changed.json()["check_ok"] is None
    assert removed.status_code == 204
    assert (await client.get(world["url"], headers=headers)).json()["configured"] is False
