"""Запросы к websbor. Идут напрямую (прокси для Telegram не используется).

Сайт подписан Национальным удостоверяющим центром Минцифры. Его корневой сертификат
администратор загружает в настройках; он действует только для этих запросов. Проверка
сертификата не отключается.

Сервер Росстата отдаёт только свой сертификат, без промежуточного, поэтому кроме корневого
нужен выпускающий (Russian Trusted Sub CA): все загруженные сертификаты складываются в один файл.
"""

import re
import ssl
from pathlib import Path
from typing import Any

import httpx

from app.core.config import get_config

BASE_URL = "https://websbor.rosstat.gov.ru/webstat/api/gs"
# коды записей статрегистра: 1 — организация, 4 — ИП; остальные — подразделения
HEAD_TYPES = (1, 4)
CERTIFICATE_MAX_BYTES = 100 * 1024
PEM_BLOCK = re.compile(r"-----BEGIN CERTIFICATE-----.+?-----END CERTIFICATE-----", re.DOTALL)


class RosstatError(Exception):
    """Текст показывается пользователю."""


class Unavailable(RosstatError):
    """Нет связи с сервисом: остальные организации проверять сейчас бессмысленно."""


class Throttled(Unavailable):
    """Росстат ограничил число запросов (429): нужно подождать."""

    def __init__(self, retry_after: str = "") -> None:
        super().__init__("Росстат ограничил число запросов: повторите через несколько минут")
        # сколько секунд просит подождать сам сайт; 0 — не сказал
        self.retry_after = int(retry_after) if retry_after.isdecimal() else 0


def certificate_path() -> Path:
    return Path(get_config().settings_path).parent / "rosstat-ca.cer"


def _blocks(data: bytes) -> list[str]:
    """Сертификаты из файла в виде PEM. PEM — текстом, DER (обычный .cer) — байтами."""
    if b"-----BEGIN" not in data:
        return [ssl.DER_cert_to_PEM_cert(data).strip()]
    return [block.strip() for block in PEM_BLOCK.findall(data.decode("ascii", errors="ignore"))]


def _context(certificate: bytes | None) -> ssl.SSLContext:
    context = ssl.create_default_context()
    if certificate:
        context.load_verify_locations(cadata="\n".join(_blocks(certificate)))
    return context


def save_certificate(data: bytes) -> None:
    """Добавляет сертификаты к уже загруженным: нужны и корневой, и выпускающий."""
    if not data or len(data) > CERTIFICATE_MAX_BYTES:
        raise RosstatError("Это не похоже на файл сертификата")
    try:
        added = _blocks(data)
        _context_only("\n".join(added))
    except (ssl.SSLError, ValueError):
        raise RosstatError("Файл не читается как сертификат (.cer, .crt или .pem)") from None
    try:
        loaded = _blocks(_certificate() or b"-----BEGIN")
        _context_only("\n".join(loaded or added))
    except (ssl.SSLError, ValueError):
        # прежний файл повреждён: заменяется новым
        loaded = []
    path = certificate_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(dict.fromkeys(loaded + added)) + "\n", encoding="ascii")


def _context_only(pem: str) -> ssl.SSLContext:
    """Пустой контекст только с этими сертификатами: проверка, что они читаются."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_verify_locations(cadata=pem)
    return context


def certificate_names() -> list[str]:
    """Названия загруженных сертификатов удостоверяющих центров."""
    try:
        data = _certificate()
        found = _context_only("\n".join(_blocks(data))).get_ca_certs() if data else []
    except (OSError, ssl.SSLError, ValueError):
        return []
    return [
        dict(part[0] for part in item["subject"]).get("commonName", "без названия")
        for item in found
    ]


def _certificate() -> bytes | None:
    path = certificate_path()
    return path.read_bytes() if path.is_file() else None


def _is_certificate_error(error: BaseException | None) -> bool:
    while error is not None:
        if isinstance(error, ssl.SSLCertVerificationError):
            return True
        error = error.__cause__ or error.__context__
    return False


class Client:
    def __init__(self, timeout: int, transport: httpx.AsyncBaseTransport | None = None) -> None:
        try:
            context = _context(_certificate())
        except (OSError, ssl.SSLError, ValueError):
            raise Unavailable("Файл сертификата повреждён: загрузите его заново") from None
        self._http = httpx.AsyncClient(
            base_url=BASE_URL,
            timeout=timeout,
            transport=transport,
            verify=context,
            trust_env=False,
            headers={"Accept": "application/json"},
        )

    async def __aenter__(self) -> "Client":
        return self

    async def __aexit__(self, *_) -> None:
        await self._http.aclose()

    async def _request(self, method: str, url: str, **kwargs) -> Any:
        try:
            response = await self._http.request(method, url, **kwargs)
        except httpx.TimeoutException:
            raise Unavailable("Росстат не ответил вовремя") from None
        except httpx.HTTPError as error:
            if _is_certificate_error(error):
                raise Unavailable(
                    "Не проверен сертификат сайта Росстата: в настройках нужны оба "
                    "сертификата Минцифры — корневой и выпускающий"
                ) from None
            raise Unavailable("Нет соединения с сайтом Росстата") from None
        if response.status_code == 429:
            raise Throttled(response.headers.get("retry-after", ""))
        if response.status_code >= 500:
            raise Unavailable(f"Росстат временно не отвечает (ошибка {response.status_code})")
        if response.is_error:
            raise RosstatError(f"Росстат вернул ошибку {response.status_code}")
        try:
            return response.json()
        except ValueError:
            raise RosstatError("Росстат вернул непонятный ответ") from None

    async def organization(self, inn: str) -> dict[str, Any] | None:
        """Головная запись статрегистра по ИНН."""
        found = await self._request(
            "POST", "/organizations", json={"okpo": "", "inn": inn, "ogrn": ""}
        )
        if not isinstance(found, list):
            raise RosstatError("Росстат вернул непонятный ответ")
        same = [
            item
            for item in found
            if isinstance(item, dict) and str(item.get("inn", "")).strip() == inn and item.get("id")
        ]
        heads = [item for item in same if item.get("type") in HEAD_TYPES]
        return next(iter(heads or same), None)

    async def forms(self, organization_id: object) -> list[dict[str, Any]]:
        found = await self._request("GET", f"/organizations/{organization_id}/forms")
        if not isinstance(found, list) or not all(isinstance(item, dict) for item in found):
            raise RosstatError("Росстат вернул непонятный ответ")
        return found
