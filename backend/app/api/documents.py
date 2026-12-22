"""Раздел «Загрузка»: сначала показывается распознанное, затем платёж добавляется.

Файл передаётся телом запроса и нигде не сохраняется. Доступно администратору, главному
бухгалтеру и бухгалтеру по своим организациям.
"""

import asyncio
from datetime import date

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel

from app.api.companies import Staff
from app.api.deps import Database
from app.services import documents
from app.services.demands.recognize import pdf_text
from app.services.documents import apply as invoices

router = APIRouter(prefix="/documents")
MAX_BYTES = 10 * 1024 * 1024


class DocumentOut(BaseModel):
    company_id: int
    company_name: str
    supplier: str
    number: str
    doc_date: date
    advance: bool
    amount_kopecks: int
    # срок по документу и дата платежа в календаре (с запасом)
    deadline: date
    due_date: date
    task_id: int | None
    current_kopecks: int | None
    # почему ничего не меняется; пусто — можно добавить
    kept: str
    past: bool


async def _body(request: Request) -> bytes:
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > MAX_BYTES:
            raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "Файл больше 10 МБ")
    return bytes(data)


async def _plan(request: Request, user: Staff, db: Database, lock: bool = False) -> invoices.Plan:
    data = await _body(request)
    if not data.startswith(b"%PDF-"):
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "Подходят только файлы PDF")
    # разбор PDF занимает процессор и не должен задерживать остальные запросы
    text = await asyncio.to_thread(pdf_text, data)
    try:
        return await invoices.plan(db, user, documents.recognize(text), lock)
    except documents.DocumentError as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from None


def _out(found: invoices.Plan) -> DocumentOut:
    source, company, task = found.invoice, found.company, found.task
    return DocumentOut(
        company_id=company.id,
        company_name=company.short_name or company.name,
        supplier=source.supplier,
        number=source.number,
        doc_date=source.date,
        advance=source.advance,
        amount_kopecks=source.kopecks,
        deadline=source.deadline,
        due_date=found.due,
        task_id=task.id if task else None,
        current_kopecks=task.amount_kopecks if task else None,
        kept=found.kept,
        past=found.past,
    )


@router.post("/preview")
async def preview(request: Request, user: Staff, db: Database) -> DocumentOut:
    return _out(await _plan(request, user, db))


@router.post("/apply")
async def apply(request: Request, user: Staff, db: Database) -> DocumentOut:
    found = await _plan(request, user, db, lock=True)
    before = _out(found)
    try:
        task = await invoices.apply(db, user, found)
    except documents.DocumentError as error:
        raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from None
    return before.model_copy(update={"task_id": task.id})
