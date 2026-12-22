"""Документы из раздела «Загрузка». Новый вид документа — новый разборщик в recognize()."""

from app.services.documents.invoice import DocumentError, Invoice, parse_invoice

__all__ = ["DocumentError", "Invoice", "recognize"]


def recognize(text: str) -> Invoice:
    """Распознаёт документ по тексту PDF. DocumentError — текст показывается пользователю."""
    if not text:
        raise DocumentError("Не удалось прочитать текст: нужен PDF, а не скан или фотография")
    for parse in (parse_invoice,):
        if found := parse(text):
            return found
    raise DocumentError("Документ не распознан. Пока загружаются только счета на оплату")
