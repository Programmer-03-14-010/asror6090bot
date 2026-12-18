from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, Query, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.api.deps import Ctx, rate, require_admin, require_owner, write_limit
from backend.db import get_session
from backend.models.models import (AdminAction, ScanReviewQueue, StudentScan, Test, TestResult, TestResultFile, User)
from backend.services import admins as admins_svc, results as results_svc, scans as scans_svc, tests_svc, users as users_svc
from backend.services.core import ApiError, audit, get_setting, set_setting
from config.settings import get_settings

router = APIRouter(prefix="/api/admin", tags=["admin"], dependencies=[Depends(require_admin), Depends(write_limit)])


def test_dict(t: Test, with_key: bool = False) -> dict:
    d = {"id": t.id, "code": t.code, "name": t.name, "status": t.status, "n_questions": t.n_questions,
         "key_confirmed": t.key_confirmed_at is not None, "allow_resubmit": t.allow_resubmit,
         "max_attempts": t.max_attempts, "created_at": t.created_at.isoformat(),
         "activated_at": t.activated_at.isoformat() if t.activated_at else None,
         "finalized_at": t.finalized_at.isoformat() if t.finalized_at else None,
         "force_finalized": t.force_finalized, "finalize_note": t.finalize_note}
    if with_key:
        d["key"] = tests_svc.key_list(t)
    return d


# ---------------- dashboard ----------------
@router.get("/dashboard")
async def dashboard(session: AsyncSession = Depends(get_session)):
    by_status = dict((await session.execute(select(Test.status, func.count()).group_by(Test.status))).all())
    students = await users_svc.count_students(session)
    pending = (await session.execute(select(func.count()).select_from(ScanReviewQueue)
                                     .where(ScanReviewQueue.status == "OPEN"))).scalar_one()
    since = datetime.now(timezone.utc) - timedelta(hours=24)
    scans24 = (await session.execute(select(func.count()).select_from(StudentScan)
                                     .where(StudentScan.created_at >= since))).scalar_one()
    processing = (await session.execute(select(func.count()).select_from(StudentScan)
                                        .where(StudentScan.status.in_(("QUEUED", "PROCESSING"))))).scalar_one()
    active = (await session.execute(select(Test).where(Test.status == "ACTIVE").order_by(Test.id.desc()).limit(10))).scalars().all()
    return {"tests": by_status, "students": students, "pending_review": pending, "scans_24h": scans24,
            "queue": processing, "active_tests": [test_dict(t) for t in active]}


# ---------------- tests ----------------
class CreateTest(BaseModel):
    code: str = Field(min_length=4, max_length=4)
    name: str = Field(default="", max_length=200)
    answers: Optional[List[Optional[str]]] = None
    n_questions: Literal[60, 90] = 90          # admin tanlaydi: 60 talik yoki 90 talik test


class KeyBody(BaseModel):
    answers: List[Optional[str]]


class PolicyBody(BaseModel):
    allow_resubmit: Optional[bool] = None
    name: Optional[str] = Field(default=None, max_length=200)


class FinalizeBody(BaseModel):
    force: bool = False
    note: str = Field(default="", max_length=500)


@router.get("/tests")
async def list_tests(status: Optional[str] = None, page: int = Query(1, ge=1), size: int = Query(30, ge=1, le=100),
                     session: AsyncSession = Depends(get_session)):
    rows, total = await tests_svc.list_tests(session, status, page, size)
    return {"items": [test_dict(t) for t in rows], "total": total, "page": page, "size": size}


@router.post("/tests", status_code=201)
async def create_test(body: CreateTest, ctx: Ctx = Depends(require_admin), session: AsyncSession = Depends(get_session)):
    t = await tests_svc.create_test(session, ctx.user, body.code, body.name, body.answers, body.n_questions)
    await session.commit()
    return test_dict(t, True)


@router.get("/tests/check-code/{code}")
async def check_code(code: str, session: AsyncSession = Depends(get_session)):
    if not (len(code) == 4 and code.isdigit()):
        return {"valid": False, "available": False}
    return {"valid": True, "available": await tests_svc.get_by_code(session, code) is None}


@router.get("/tests/{tid}")
async def get_test(tid: int, session: AsyncSession = Depends(get_session)):
    t = await tests_svc.get_by_id(session, tid, with_keys=True)
    return {**test_dict(t, True), "summary": await tests_svc.summary(session, t)}


@router.put("/tests/{tid}/key")
async def save_key(tid: int, body: KeyBody, ctx: Ctx = Depends(require_admin), session: AsyncSession = Depends(get_session)):
    t = await tests_svc.get_by_id(session, tid, with_keys=True)
    await tests_svc.set_key(session, ctx.user, t, body.answers)
    await session.commit()
    return test_dict(t, True)


@router.post("/tests/{tid}/confirm-key")
async def confirm_key(tid: int, ctx: Ctx = Depends(require_admin), session: AsyncSession = Depends(get_session)):
    t = await tests_svc.get_by_id(session, tid, with_keys=True)
    await tests_svc.confirm_key(session, ctx.user, t)
    await session.commit()
    return test_dict(t, True)


@router.post("/tests/{tid}/activate")
async def activate(tid: int, ctx: Ctx = Depends(require_admin), session: AsyncSession = Depends(get_session)):
    t = await tests_svc.get_by_id(session, tid, with_keys=True)
    await tests_svc.activate(session, ctx.user, t)
    await session.commit()
    return test_dict(t)


@router.patch("/tests/{tid}")
async def patch_test(tid: int, body: PolicyBody, ctx: Ctx = Depends(require_admin), session: AsyncSession = Depends(get_session)):
    t = await tests_svc.get_by_id(session, tid)
    await tests_svc.update_policy(session, ctx.user, t, body.allow_resubmit, None, body.name)
    await session.commit()
    return test_dict(t)


@router.get("/tests/{tid}/finalize-preview")
async def finalize_preview(tid: int, session: AsyncSession = Depends(get_session)):
    t = await tests_svc.get_by_id(session, tid)
    return {"test": test_dict(t), "summary": await tests_svc.summary(session, t)}


@router.post("/tests/{tid}/finalize")
async def finalize(tid: int, body: FinalizeBody, ctx: Ctx = Depends(require_admin),
                   session: AsyncSession = Depends(get_session)):
    t = await tests_svc.get_by_id(session, tid)
    await tests_svc.finalize(session, ctx.user, t, body.force, body.note)
    files = await results_svc.generate_exports(session, t, ctx.user)
    await session.commit()
    rows = await results_svc.result_rows(session, t)
    return {"test": test_dict(t), "files": [{"id": f.id, "kind": f.kind, "filename": f.filename} for f in files],
            "stats": await results_svc.test_stats(session, t), "count": len(rows)}


@router.post("/tests/{tid}/archive")
async def archive(tid: int, ctx: Ctx = Depends(require_admin), session: AsyncSession = Depends(get_session)):
    t = await tests_svc.get_by_id(session, tid)
    await tests_svc.archive(session, ctx.user, t)
    await session.commit()
    return test_dict(t)


# ---------------- scans / review ----------------
@router.get("/scans")
async def scans(test_id: Optional[int] = None, status: Optional[str] = None, page: int = Query(1, ge=1),
                size: int = Query(30, ge=1, le=100), session: AsyncSession = Depends(get_session)):
    rows, total = await scans_svc.list_scans(session, test_id, status, page, size)
    ids = {r.student_user_id for r in rows if r.student_user_id} | {r.uploader_id for r in rows}
    names = {u.id: u for u in (await session.execute(select(User).where(User.id.in_(ids)))).scalars().all()} if ids else {}
    items = []
    for r in rows:
        d = scans_svc.scan_summary(r)
        st = names.get(r.student_user_id)
        d["student_name"] = st.full_name if st else None
        d["student_code"] = st.student_code if st else r.read_student_code
        d["uploader"] = names[r.uploader_id].full_name if r.uploader_id in names else None
        items.append(d)
    return {"items": items, "total": total, "page": page, "size": size}


@router.get("/scans/{scan_id}")
async def scan_detail(scan_id: str, session: AsyncSession = Depends(get_session)):
    sc = await scans_svc.load_scan(session, scan_id)
    d = scans_svc.scan_summary(sc)
    d["answers"] = [{"q": a.question_no, "status": a.status, "detected": a.detected, "confidence": a.confidence,
                     "fills": a.fills, "final_status": a.final_status, "final_answer": a.final_answer}
                    for a in sc.answers]
    d["metrics"] = sc.metrics
    st = (await session.execute(select(User).where(User.id == sc.student_user_id))).scalar_one_or_none() if sc.student_user_id else None
    d["student"] = {"name": st.full_name, "code": st.student_code} if st else None
    d["result"] = await scans_svc.result_view(session, sc, reveal_key=True)
    return d


def _inside(base: Path, p: Path) -> bool:
    """Yo'l `base` ichida ekanini tekshiradi (path traversal'dan chuqur himoya)."""
    try:
        p.resolve().relative_to(base.resolve())
        return True
    except (ValueError, OSError):
        return False


@router.get("/scans/{scan_id}/image")
async def scan_image(scan_id: str, warped: bool = False, session: AsyncSession = Depends(get_session)):
    sc = await scans_svc.load_scan(session, scan_id)
    rel = sc.warped_path if warped and sc.warped_path else sc.image_path
    base = Path(get_settings().storage_dir)
    p = base / rel
    if not _inside(base, p) or not p.exists():
        raise ApiError(404, "NO_IMAGE", "Rasm topilmadi")
    return FileResponse(p, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=300"})


@router.get("/scans/{scan_id}/crop/{q}")
async def scan_crop(scan_id: str, q: int, session: AsyncSession = Depends(get_session)):
    sc = await scans_svc.load_scan(session, scan_id)
    test = await tests_svc.get_by_id(session, sc.test_id)
    if not sc.warped_path or not (1 <= q <= test.n_questions):
        raise ApiError(404, "NO_IMAGE", "Rasm topilmadi")
    base = Path(get_settings().storage_dir)
    if not _inside(base, base / sc.warped_path):
        raise ApiError(404, "NO_IMAGE", "Rasm topilmadi")
    p = str(base / sc.warped_path)
    data = await asyncio.get_running_loop().run_in_executor(None, scans_svc.crop_row_jpeg, p, q, test.n_questions)
    return Response(data, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=300"})


class ResolveBody(BaseModel):
    overrides: Dict[int, str] = {}
    student_code: Optional[str] = Field(default=None, max_length=12)
    note: str = Field(default="", max_length=500)

    @field_validator("overrides")
    @classmethod
    def _limit(cls, v):
        if len(v) > 90:
            raise ValueError("too many overrides")
        return v


@router.post("/scans/{scan_id}/resolve")
async def resolve(scan_id: str, body: ResolveBody, ctx: Ctx = Depends(require_admin),
                  session: AsyncSession = Depends(get_session)):
    sc = await scans_svc.load_scan(session, scan_id)
    await scans_svc.resolve_scan(session, ctx.user, sc, body.overrides, body.student_code, body.note)
    await session.commit()
    return {"ok": True}


@router.post("/scans/{scan_id}/confirm")
async def confirm(scan_id: str, body: ResolveBody, ctx: Ctx = Depends(require_admin),
                  session: AsyncSession = Depends(get_session)):
    sc = await scans_svc.load_scan(session, scan_id)
    if body.overrides or body.student_code:
        await scans_svc.resolve_scan(session, ctx.user, sc, body.overrides, body.student_code, body.note)
    res = await scans_svc.confirm_scan(session, ctx.user, sc, body.note)
    await session.commit()
    return {"ok": True, "result": res}


class NoteBody(BaseModel):
    note: str = Field(min_length=3, max_length=500)


@router.post("/scans/{scan_id}/reject")
async def reject(scan_id: str, body: NoteBody, ctx: Ctx = Depends(require_admin), session: AsyncSession = Depends(get_session)):
    sc = await scans_svc.load_scan(session, scan_id)
    await scans_svc.reject_scan(session, ctx.user, sc, body.note)
    await session.commit()
    return {"ok": True}


class CorrectBody(BaseModel):
    question: int = Field(ge=1, le=90)
    answer: str
    note: str = Field(min_length=5, max_length=500)


@router.post("/results/{result_id}/correct")
async def correct(result_id: int, body: CorrectBody, ctx: Ctx = Depends(require_admin),
                  session: AsyncSession = Depends(get_session)):
    res = (await session.execute(select(TestResult).where(TestResult.id == result_id))).scalar_one_or_none()
    if not res:
        raise ApiError(404, "RESULT_NOT_FOUND", "Natija topilmadi")
    t = await tests_svc.get_by_id(session, res.test_id, with_keys=True)
    sc = await scans_svc.load_scan(session, res.scan_id)
    out = await results_svc.correct_result(session, ctx.user, t, sc, body.question, body.answer, body.note)
    await results_svc.generate_exports(session, t, ctx.user)       # yangilangan fayllar
    await session.commit()
    return results_svc.result_dict(out)


# ---------------- students (ID ni FAQAT admin kiritadi) ----------------
class NewStudent(BaseModel):
    full_name: str = Field(max_length=120)
    student_code: str = Field(min_length=1, max_length=12)
    phone: Optional[str] = Field(default=None, max_length=24)


class PatchStudent(BaseModel):
    full_name: Optional[str] = Field(default=None, max_length=120)
    student_code: Optional[str] = Field(default=None, max_length=12)
    phone: Optional[str] = Field(default=None, max_length=24)
    clear_phone: bool = False
    is_active: Optional[bool] = None


class BulkRow(BaseModel):
    student_code: str = Field(max_length=12)
    full_name: str = Field(max_length=120)
    phone: Optional[str] = Field(default=None, max_length=24)


class BulkStudents(BaseModel):
    rows: List[BulkRow] = Field(max_length=users_svc.MAX_BULK)


@router.get("/students")
async def students(q: str = Query("", max_length=60), page: int = Query(1, ge=1, le=10000),
                   size: int = Query(30, ge=1, le=100), session: AsyncSession = Depends(get_session)):
    rows, total = await users_svc.search_students(session, q, page, size)
    return {"items": [users_svc.student_dict(u) for u in rows], "total": total}


@router.get("/students/check-code/{code}")
async def check_student_code(code: str, session: AsyncSession = Depends(get_session)):
    try:
        c = users_svc.validate_student_code(code)
    except ApiError as e:
        return {"valid": False, "available": False, "message": e.message}
    holder = (await session.execute(select(User).where(User.student_code == c))).scalar_one_or_none()
    return {"valid": True, "available": holder is None, "holder": holder.full_name if holder else None}


@router.post("/students", status_code=201, dependencies=[Depends(rate("newstudent", 120))])
async def new_student(body: NewStudent, ctx: Ctx = Depends(require_admin), session: AsyncSession = Depends(get_session)):
    u = await users_svc.create_student(session, ctx.user, body.full_name, body.student_code, body.phone)
    await session.commit()
    return users_svc.student_dict(u)


@router.post("/students/bulk", dependencies=[Depends(rate("bulkstudent", 10))])
async def bulk_students(body: BulkStudents, ctx: Ctx = Depends(require_admin), session: AsyncSession = Depends(get_session)):
    rows = [(i, r.student_code, r.full_name, r.phone) for i, r in enumerate(body.rows, 1)]
    res = await users_svc.bulk_create(session, ctx.user, rows)
    await session.commit()
    return res


@router.patch("/students/{uid}")
async def patch_student(uid: int, body: PatchStudent, ctx: Ctx = Depends(require_admin),
                        session: AsyncSession = Depends(get_session)):
    u = await users_svc.get_student(session, uid)
    kw = {}
    if body.full_name is not None:
        kw["full_name"] = body.full_name
    if body.student_code is not None:
        kw["student_code"] = body.student_code
    if body.clear_phone:
        kw["phone"] = None
    elif body.phone is not None:
        kw["phone"] = body.phone
    if body.is_active is not None:
        kw["is_active"] = body.is_active
    await users_svc.update_student(session, ctx.user, u, **kw)
    await session.commit()
    return users_svc.student_dict(u)


# ---------------- adminlar ----------------
class NewAdmin(BaseModel):
    telegram_id: int = Field(gt=0)


@router.get("/admins")
async def list_admins(ctx: Ctx = Depends(require_admin), session: AsyncSession = Depends(get_session)):
    return {"items": await admins_svc.list_admins(session), "can_remove": ctx.is_owner}


@router.post("/admins", status_code=201, dependencies=[Depends(rate("addadmin", 20))])
async def add_admin(body: NewAdmin, ctx: Ctx = Depends(require_admin), session: AsyncSession = Depends(get_session)):
    row = await admins_svc.add_admin(session, ctx.user, body.telegram_id)
    await session.commit()
    return {"telegram_id": row.telegram_id}


@router.delete("/admins/{tg_id}", dependencies=[Depends(rate("rmadmin", 20))])
async def remove_admin(tg_id: int, ctx: Ctx = Depends(require_owner), session: AsyncSession = Depends(get_session)):
    await admins_svc.remove_admin(session, ctx.user, tg_id)
    await session.commit()
    return {"ok": True}


# ---------------- results & files ----------------
@router.get("/tests/{tid}/results")
async def test_results(tid: int, session: AsyncSession = Depends(get_session)):
    t = await tests_svc.get_by_id(session, tid)
    rows = await results_svc.result_rows(session, t)
    return {"test": test_dict(t), "items": [results_svc.result_dict(r) for r in rows],
            "stats": await results_svc.test_stats(session, t), "summary": await tests_svc.summary(session, t)}


@router.post("/tests/{tid}/export", dependencies=[Depends(rate("export", 10))])
async def export(tid: int, ctx: Ctx = Depends(require_admin), session: AsyncSession = Depends(get_session)):
    t = await tests_svc.get_by_id(session, tid)
    files = await results_svc.generate_exports(session, t, ctx.user)
    await session.commit()
    return {"files": [{"id": f.id, "kind": f.kind, "filename": f.filename, "size": f.size} for f in files]}


@router.get("/files")
async def files(test_id: Optional[int] = None, page: int = Query(1, ge=1), size: int = Query(30, ge=1, le=100),
                session: AsyncSession = Depends(get_session)):
    rows, total = await results_svc.list_files(session, test_id, page, size)
    codes = {t.id: t.code for t in (await session.execute(select(Test).where(Test.id.in_({r.test_id for r in rows})))).scalars().all()} if rows else {}
    return {"items": [{"id": f.id, "test_id": f.test_id, "test_code": codes.get(f.test_id), "kind": f.kind,
                       "filename": f.filename, "size": f.size, "created_at": f.created_at.isoformat()} for f in rows],
            "total": total}


@router.get("/files/{fid}/download")
async def download(fid: int, session: AsyncSession = Depends(get_session)):
    f = (await session.execute(select(TestResultFile).where(TestResultFile.id == fid))).scalar_one_or_none()
    if not f or not _inside(Path(get_settings().export_dir), Path(f.path)) or not Path(f.path).exists():
        raise ApiError(404, "FILE_NOT_FOUND", "Fayl topilmadi")
    return FileResponse(f.path, filename=f.filename)


@router.post("/tests/{tid}/send-telegram", dependencies=[Depends(rate("send", 6))])
async def send_telegram(tid: int, ctx: Ctx = Depends(require_admin), session: AsyncSession = Depends(get_session)):
    from backend.services.notify import send_files
    t = await tests_svc.get_by_id(session, tid)
    latest: Dict[str, TestResultFile] = {}
    for f in (await session.execute(select(TestResultFile).where(TestResultFile.test_id == tid)
                                    .order_by(TestResultFile.id))).scalars().all():
        latest[f.kind] = f
    chosen = [latest[k] for k in ("xlsx", "pdf") if k in latest]
    if not chosen:
        chosen = await results_svc.generate_exports(session, t, ctx.user, ("xlsx", "pdf"))
        await session.commit()
    try:
        n = await send_files(ctx.user.telegram_id, [f.path for f in chosen], f"Test #{t.code} natijalari")
    except Exception as e:  # noqa
        raise ApiError(502, "TELEGRAM_FAILED", f"Telegramga yuborib bo'lmadi: {type(e).__name__}")
    await audit(session, ctx.user, "export.send_telegram", "test", t.id)
    await session.commit()
    return {"sent": n}


# ---------------- settings / audit / template ----------------
@router.get("/settings")
async def get_settings_api(session: AsyncSession = Depends(get_session)):
    return {"omr": await get_setting(session, "omr")}


class SettingsBody(BaseModel):
    omr: Optional[dict] = None


@router.put("/settings")
async def put_settings(body: SettingsBody, ctx: Ctx = Depends(require_admin), session: AsyncSession = Depends(get_session)):
    if body.omr is not None:
        await set_setting(session, "omr", body.omr, ctx.user)
    await session.commit()
    return {"omr": await get_setting(session, "omr")}


@router.get("/audit")
async def audit_log(page: int = Query(1, ge=1), size: int = Query(50, ge=1, le=200), action: Optional[str] = None,
                    session: AsyncSession = Depends(get_session)):
    stmt = select(AdminAction)
    if action:
        stmt = stmt.where(AdminAction.action.startswith(action))
    total = (await session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    rows = (await session.execute(stmt.order_by(AdminAction.id.desc()).offset((page - 1) * size).limit(size))).scalars().all()
    return {"items": [{"id": a.id, "actor_id": a.actor_id, "action": a.action, "entity": f"{a.entity_type}:{a.entity_id}",
                       "note": a.note, "created_at": a.created_at.isoformat()} for a in rows], "total": total}


@router.get("/template.pdf")
async def template_pdf(questions: int = Query(90)):
    from omr.sheet_pdf import build_sheet_pdf
    tests_svc.check_size(questions)               # 60 yoki 90, aks holda 400
    s = get_settings()
    name = f"titul_varagi_{questions}.pdf"
    out = Path(s.export_dir) / name
    await asyncio.get_running_loop().run_in_executor(None, build_sheet_pdf, out, scans_svc.template(questions), s.app_name)
    return FileResponse(out, filename=name, media_type="application/pdf")
