"""Запросы к опубликованной базе 1С. Только чтение (GET).

Адрес и пароль вводит руководитель. Перенаправления не выполняются, чтобы пароль не ушёл
на другой сервер; тело чужих ответов пользователю не пересказывается — только разбор
стандартного формата ошибки OData.
"""

import json
import ssl
from collections import Counter
from urllib.parse import quote, urlsplit, urlunsplit

import httpx

ROOT = "/odata/standard.odata"
TIMEOUT_SECONDS = 30
# список объектов крупной конфигурации — сотни килобайт; больше читать незачем
MAX_BYTES = 20 * 1024 * 1024
# знаки языка запросов OData, которые не кодируются
_SAFE = "$',():_-"


class OdataError(Exception):
    """Текст показывается пользователю и не содержит пароля."""

    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        # код ответа сервера, если ответ был
        self.status = status


def normalize_url(text: str) -> str:
    """Любой вариант адреса базы → корень стандартного интерфейса OData."""
    text = text.strip().replace("\\", "/")
    if "://" not in text:
        text = f"http://{text}"
    try:
        parts = urlsplit(text)
        _ = parts.port  # неверный порт обнаруживается только при обращении
    except ValueError:
        raise OdataError("Адрес записан неверно") from None
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise OdataError("Адрес должен начинаться с http:// или https://")
    if parts.username or parts.password:
        raise OdataError("Логин и пароль впишите в отдельные поля, а не в адрес")
    path = parts.path.rstrip("/")
    found = path.lower().find(ROOT)
    if found >= 0:
        path = path[: found + len(ROOT)]
    elif path.lower().endswith("/odata"):
        path += "/standard.odata"
    else:
        path += ROOT
    return urlunsplit((parts.scheme, parts.netloc, path, "", ""))


def same_server(first: str, second: str) -> bool:
    one, two = urlsplit(first), urlsplit(second)
    return (one.scheme, one.netloc.lower()) == (two.scheme, two.netloc.lower())


def _certificate_problem(error: BaseException | None) -> bool:
    while error is not None:
        if isinstance(error, ssl.SSLError) or "CERTIFICATE_VERIFY_FAILED" in str(error):
            return True
        error = error.__cause__ or error.__context__
    return False


def _odata_message(body: bytes) -> str:
    """Текст ошибки из ответа 1С: {"odata.error": {"message": {"value": …}}}."""
    try:
        message = json.loads(body.decode("utf-8-sig"))["odata.error"]["message"]
        value = message["value"] if isinstance(message, dict) else message
        return " ".join(str(value).split())[:300]
    except (ValueError, KeyError, TypeError):
        return ""


def _explain(status: int, body: bytes) -> str:
    known = {
        401: "Сервер не принял логин или пароль",
        403: "Доступ запрещён: проверьте права пользователя в 1С и настройки IIS",
        404: (
            "По этому адресу OData не найден: проверьте имя базы и то, что при публикации "
            "отмечен стандартный интерфейс OData"
        ),
    }
    text = known.get(status)
    if text is None:
        text = (
            "Сервер перенаправляет на другой адрес: укажите конечный адрес базы"
            if 300 <= status < 400
            else f"Сервер ответил ошибкой {status}"
        )
    detail = _odata_message(body)
    return f"{text}. Ответ 1С: {detail}" if detail else text


async def get_json(
    url: str,
    username: str,
    password: str,
    transport: httpx.AsyncBaseTransport | None = None,
    params: dict[str, str] | None = None,
) -> dict:
    """Один запрос к базе. Ошибки — OdataError с понятным текстом.

    params — параметры запроса OData: $filter, $select.
    """
    # «$» оставляем как есть: так параметры описаны в документации 1С
    query = "&".join(
        f"{name}={quote(value, safe=_SAFE)}"
        for name, value in {"$format": "json", **(params or {})}.items()
    )
    try:
        async with (
            httpx.AsyncClient(
                timeout=TIMEOUT_SECONDS,
                follow_redirects=False,
                trust_env=False,
                transport=transport,
            ) as client,
            client.stream(
                "GET",
                f"{url}?{query}",
                auth=(username, password),
                headers={"Accept": "application/json"},
            ) as response,
        ):
            body = bytearray()
            async for chunk in response.aiter_bytes():
                body += chunk
                if len(body) > MAX_BYTES:
                    raise OdataError("Ответ сервера слишком большой")
            status = response.status_code
    except httpx.TimeoutException:
        raise OdataError(
            f"Сервер не ответил за {TIMEOUT_SECONDS} секунд: проверьте адрес и доступ к нему"
        ) from None
    except httpx.InvalidURL:
        raise OdataError("Адрес записан неверно") from None
    except httpx.HTTPError as error:
        if _certificate_problem(error):
            raise OdataError("Сертификат сервера не прошёл проверку (HTTPS)") from None
        raise OdataError(
            "Нет связи с сервером: проверьте адрес, порт и то, что сервер доступен "
            "из сети, где работает календарь"
        ) from None
    if status != 200:
        raise OdataError(_explain(status, bytes(body)), status)
    try:
        data = json.loads(bytes(body).decode("utf-8-sig"))
    except ValueError:
        data = None
    if not isinstance(data, dict):
        raise OdataError("Ответ не похож на OData 1С: проверьте адрес базы")
    return data


async def check(
    url: str,
    username: str,
    password: str,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, int]:
    """Проверяет связь: читает список объектов. Возвращает «вид → сколько объектов»."""
    data = await get_json(f"{url}/", username, password, transport)
    objects = data.get("value")
    if not isinstance(objects, list):
        raise OdataError("Ответ не похож на OData 1С: проверьте адрес базы")
    names = (item.get("name") or item.get("url") for item in objects if isinstance(item, dict))
    return dict(Counter(str(name).split("_", 1)[0] for name in names if name))
