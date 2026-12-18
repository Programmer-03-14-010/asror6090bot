"""Skanerlash yo'llari (Mini App). BARCHASI faqat adminlar uchun: o'quvchilar tizimdan foydalanmaydi,
ularning titullarini admin skanerlaydi."""
from __future__ import annotations

import asyncio
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, Header, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from backend.api.deps import Ctx, current_ctx, rate, write_limit
from backend.db import get_session
from backend.services import scans as scans_svc, tests_svc
from backend.services.core import ApiError
from backend.worker import wake
from config.settings import get_settings

router = APIRouter(prefix="/api", tags=["scan"], dependencies=[Depends(write_limit)])


@router.get("/me")
async def me(ctx: Ctx = Depends(current_ctx)):
    u = ctx.user
    return {"id": u.id, "full_name": u.full_name, "telegram_id": ctx.tg.get("id"), "is_admin": ctx.is_admin,
            "is_owner": ctx.is_owner, "app_name": get_settings().app_name, "id_digits": get_settings().student_id_digits}


@router.get("/tests/lookup/{code}", dependencies=[Depends(rate("lookup", 60))])
async def lookup(code: str, ctx: Ctx = Depends(current_ctx), session: AsyncSession = Depends(get_session)):
    t = await tests_svc.get_by_code(session, code) if len(code) == 4 and code.isascii() and code.isdigit() else None
    if not t:
        raise ApiError(404, "TEST_NOT_FOUND", "Bunday test ID topilmadi")
    if t.status != "ACTIVE":
        raise ApiError(409, "TEST_NOT_ACTIVE", "Bu test hozir faol emas")
    return {"code": t.code, "name": t.name, "n_questions": t.n_questions}


@router.post("/scan/preview", dependencies=[Depends(rate("preview", 150))])
async def preview(file: UploadFile = File(...), ctx: Ctx = Depends(current_ctx)):
    raw = await file.read(3 * 1024 * 1024 + 1)
    if len(raw) > 3 * 1024 * 1024:
        raise ApiError(413, "TOO_LARGE", "Kadr juda katta")
    return await asyncio.get_running_loop().run_in_executor(None, scans_svc.preview_check, raw)


@router.post("/scans", status_code=202, dependencies=[Depends(rate("scan", 60))])
async def upload_scan(test_code: str = Form(..., max_length=8), file: UploadFile = File(...),
                      idempotency_key: Optional[str] = Header(None, alias="Idempotency-Key", max_length=80),
                      ctx: Ctx = Depends(current_ctx), session: AsyncSession = Depends(get_session)):
    s = get_settings()
    t = await tests_svc.get_by_code(session, test_code) if len(test_code) == 4 and test_code.isascii() and test_code.isdigit() else None
    if not t:
        raise ApiError(404, "TEST_NOT_FOUND", "Bunday test ID topilmadi")
    raw = await file.read(s.max_upload_mb * 1024 * 1024 + 1)
    scan = await scans_svc.create_scan(session, ctx.user, t, raw, idempotency_key)
    await session.commit()
    wake()
    return {"scan_id": scan.id, "status": scan.status}


@router.get("/scans/{scan_id}")
async def get_scan(scan_id: str, ctx: Ctx = Depends(current_ctx), session: AsyncSession = Depends(get_session)):
    sc = await scans_svc.load_scan(session, scan_id)
    d = scans_svc.scan_summary(sc)
    d["result"] = await scans_svc.result_view(session, sc, reveal_key=False)
    return d
