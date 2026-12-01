"""Подключение организации к опубликованной базе 1С."""

from datetime import datetime

from sqlalchemy import ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base
from app.models.user import Timestamp


class OdataConnection(Base):
    __tablename__ = "odata_connections"

    company_id: Mapped[int] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"), primary_key=True
    )
    # корень стандартного интерфейса: .../odata/standard.odata
    url: Mapped[str] = mapped_column(String(500))
    username: Mapped[str] = mapped_column(String(200))
    # пароль 1С зашифрован ключом, которого нет в базе
    password_encrypted: Mapped[str] = mapped_column(Text)
    checked_at: Mapped[datetime | None] = mapped_column(Timestamp)
    check_ok: Mapped[bool | None]
    check_message: Mapped[str] = mapped_column(Text, default="", server_default="")
    # сколько объектов каждого вида открыто в интерфейсе
    kinds: Mapped[dict | None] = mapped_column(JSONB)
    # раз в день воркер сам записывает налог АУСН
    auto_ausn: Mapped[bool] = mapped_column(default=False, server_default="false")
    auto_checked_at: Mapped[datetime | None] = mapped_column(Timestamp)
    auto_message: Mapped[str] = mapped_column(Text, default="", server_default="")
    updated_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
