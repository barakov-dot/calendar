"""Шифрование паролей 1С для хранения в базе.

Ключ выводится из JWT_SECRET (.env): в базе и её копиях паролей в открытом виде нет.
"""

import base64

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from app.core.config import get_config


class SecretError(Exception):
    """Текст показывается пользователю."""


def _fernet() -> Fernet:
    secret = get_config().jwt_secret
    if secret is None:
        raise SecretError("Не задан JWT_SECRET: пароль нечем зашифровать")
    derived = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=b"odata-password").derive(
        secret.get_secret_value().encode()
    )
    return Fernet(base64.urlsafe_b64encode(derived))


def encrypt(text: str) -> str:
    return _fernet().encrypt(text.encode()).decode()


def decrypt(token: str) -> str:
    try:
        return _fernet().decrypt(token.encode()).decode()
    except InvalidToken:
        raise SecretError(
            "Сохранённый пароль не читается (изменился JWT_SECRET): введите его заново"
        ) from None
