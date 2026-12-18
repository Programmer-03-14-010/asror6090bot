"""Skanerlar: yuklash, navbat, OMR natijasini qo'llash, admin review."""
from __future__ import annotations

import asyncio
import hashlib
import io
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional

import cv2
import numpy as np
from PIL import Image
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from backend.models.models import (ScanAnswer, ScanReviewQueue, StudentScan, Test, TestResult, User)
from backend.services import results as results_svc
from backend.services import tests_svc, users as users_svc
from backend.services.core import ApiError, audit, get_omr_config, get_setting
from backend.services.grading import grade
from config.settings import get_settings
from omr.config import OMRConfig
from omr.ocr_name import compare_names, make_engine
from omr.pipeline import ScanOutput, scan_image
from omr.template import SheetTemplate, load_template

Image.MAX_IMAGE_PIXELS = 120_000_000
ALLOWED_FORMATS = {"JPEG", "PNG", "WEBP", "MPO"}
REVIEW_TEXT = {
    "ID_UNREADABLE": "O'quvchi ID aniq o'qilmadi", "ID_CHECKSUM_FAIL": "O'quvchi ID nazorat raqami xato",
    "ID_NOT_FOUND": "Bunday o'quvchi ID bazada yo'q (avval o'quvchini qo'shing)",
    "STUDENT_INACTIVE": "O'quvchi faolsizlantirilgan",
    "TEST_ID_MISMATCH": "Tituldagi test ID tanlangan testga mos emas", "NAME_MISMATCH": "Ism-familiya mos kelmadi",
    "UNCERTAIN_ANSWERS": "Noaniq belgilangan javoblar bor", "MULTIPLE_MARKS": "Bir nechta belgilangan javoblar bor",
    "DUPLICATE_RESULT": "Bu o'quvchining natijasi allaqachon bor -- tasdiqlasangiz eskisi almashtiriladi"}

_templates: Dict[int, SheetTemplate] = {}
_ocr = None
_ocr_ready = False


def template(n_questions: int = 90) -> SheetTemplate:
    """Test o'lchamiga (60 yoki 90) mos titul shabloni. Har o'lcham uchun bir marta yuklanadi."""
    t = _templates.get(n_questions)
    if t is None:
        s = get_settings()
        path = s.template_path_60 if n_questions == 60 else s.template_path
        t = _templates[n_questions] = load_template(path or None, n_questions, s.student_id_digits)
    return t


def ocr_engine():
    global _ocr, _ocr_ready
    if not _ocr_ready:
        _ocr, _ocr_ready = make_engine(get_settings().ocr_engine), True
    return _ocr


def now() -> datetime:
    return datetime.now(timezone.utc)


# ---------------- rasm tayyorlash (CPU, executor'da) ----------------
def prepare_image(raw: bytes, max_bytes: int):
    if len(raw) > max_bytes:
        raise ApiError(413, "TOO_LARGE", f"Rasm hajmi {max_bytes // (1024 * 1024)} MB dan oshmasin")
    try:
        im = Image.open(io.BytesIO(raw))
        fmt, (w, h) = im.format, im.size
    except Exception:
        raise ApiError(415, "BAD_IMAGE", "Rasm formati noto'g'ri")
    if fmt not in ALLOWED_FORMATS:
        raise ApiError(415, "BAD_FORMAT", "Faqat JPEG, PNG yoki WEBP rasm qabul qilinadi")
    if min(w, h) < 300 or max(w, h) > 12000:
        raise ApiError(422, "BAD_SIZE", "Rasm o'lchami mos emas")
    arr = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
    if arr is None:
        raise ApiError(415, "BAD_IMAGE", "Rasmni o'qib bo'lmadi")
    s = min(1.0, 3000.0 / max(arr.shape[:2]))
    if s < 1.0:
        arr = cv2.resize(arr, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".jpg", arr, [cv2.IMWRITE_JPEG_QUALITY, 88])
    if not ok:
        raise ApiError(500, "ENCODE_FAIL", "Rasmni saqlab bo'lmadi")
    return buf.tobytes(), hashlib.sha256(raw).hexdigest()


def preview_check(raw: bytes) -> dict:
    from omr.pipeline import preview_frame
    arr = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
    if arr is None:
        raise ApiError(415, "BAD_IMAGE", "Kadr o'qilmadi")
    return preview_frame(arr, OMRConfig(), template())


# ---------------- yuklash ----------------
async def create_scan(session: AsyncSession, uploader: User, test: Test, raw: bytes,
                      idem_key: Optional[str]) -> StudentScan:
    """Titulni faqat admin yuklaydi (o'quvchi emas)."""
    s = get_settings()
    if test.status != "ACTIVE":
        raise ApiError(409, "TEST_NOT_ACTIVE", "Test faol emas")
    if idem_key:
        idem_key = idem_key[:80]
        ex = (await session.execute(select(StudentScan).where(StudentScan.uploader_id == uploader.id,
                                                              StudentScan.idempotency_key == idem_key))).scalar_one_or_none()
        if ex:
            return ex
    queued = (await session.execute(select(func.count()).select_from(StudentScan)
                                    .where(StudentScan.status == "QUEUED"))).scalar_one()
    if queued >= s.queue_max:
        raise ApiError(503, "QUEUE_FULL", "Server band, birozdan keyin urinib ko'ring")
    loop = asyncio.get_running_loop()
    jpeg, sha = await loop.run_in_executor(None, prepare_image, raw, s.max_upload_mb * 1024 * 1024)

    dup = (await session.execute(select(StudentScan).where(
        StudentScan.test_id == test.id, StudentScan.uploader_id == uploader.id, StudentScan.image_sha256 == sha,
        StudentScan.status.notin_(("REJECTED", "FAILED", "SUPERSEDED"))))).scalar_one_or_none()
    if dup:
        return dup                       # xuddi shu rasm qayta yuborilsa -- ikki marta hisoblanmaydi

    attempts = (await session.execute(select(func.count()).select_from(StudentScan)
                                      .where(StudentScan.test_id == test.id, StudentScan.uploader_id == uploader.id))).scalar_one()
    scan = StudentScan(test_id=test.id, uploader_id=uploader.id, is_admin_scan=True, attempt_no=attempts + 1,
                       status="QUEUED", image_sha256=sha, idempotency_key=idem_key, image_path="")
    rel = Path("scans") / str(test.id) / f"{scan.id}.jpg"
    scan.image_path = str(rel)
    path = Path(s.storage_dir) / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    await loop.run_in_executor(None, path.write_bytes, jpeg)
    session.add(scan)
    await audit(session, uploader, "scan.upload", "scan", scan.id, None,
                {"test": test.code, "attempt": scan.attempt_no})
    await session.flush()
    return scan


# ---------------- navbat (DB-based, SKIP LOCKED) ----------------
async def claim_next(session: AsyncSession) -> Optional[StudentScan]:
    """Navbatdan bitta skanni ATOMIK olish: `UPDATE ... WHERE status='QUEUED'` -- faqat bitta ishchi g'olib chiqadi
    (PostgreSQL'da ham, SQLite'da ham; SKIP LOCKED'ga tayanmaydi)."""
    for _ in range(5):
        cand = (await session.execute(select(StudentScan.id).where(StudentScan.status == "QUEUED")
                                      .order_by(StudentScan.created_at).limit(1))).scalar_one_or_none()
        if cand is None:
            await session.rollback()
            return None
        res = await session.execute(update(StudentScan).where(StudentScan.id == cand, StudentScan.status == "QUEUED")
                                    .values(status="PROCESSING", claimed_at=now()))
        await session.commit()
        if res.rowcount == 1:
            return (await session.execute(select(StudentScan).where(StudentScan.id == cand))).scalar_one()
    return None


async def requeue_stuck(session: AsyncSession, older_than_sec: int = 300) -> int:
    res = await session.execute(update(StudentScan).where(
        StudentScan.status == "PROCESSING", StudentScan.claimed_at < now() - timedelta(seconds=older_than_sec))
        .values(status="QUEUED"))
    await session.commit()
    return res.rowcount or 0


def run_omr(abs_path: str, cfg_dict: dict, n_questions: int = 90):
    """Sinxron, CPU-og'ir. Executor ichida chaqiriladi. n_questions -- test o'lchami (60/90)."""
    img = cv2.imread(abs_path, cv2.IMREAD_COLOR)
    if img is None:
        raise RuntimeError("rasm o'qilmadi")
    out = scan_image(img, OMRConfig.from_dict(cfg_dict), template(n_questions), ocr_engine())
    jpg = None
    if out.warped is not None:
        ok, buf = cv2.imencode(".jpg", out.warped, [cv2.IMWRITE_JPEG_QUALITY, 80])
        jpg = buf.tobytes() if ok else None
    out.warped = None
    return out, jpg


async def apply_outcome(session: AsyncSession, scan: StudentScan, out: ScanOutput, warped_jpg: Optional[bytes],
                        cfg: OMRConfig) -> StudentScan:
    s = get_settings()
    test = await tests_svc.get_by_id(session, scan.test_id, with_keys=True)
    uploader = (await session.execute(select(User).where(User.id == scan.uploader_id))).scalar_one()
    scan.metrics, scan.timings, scan.warnings = out.metrics, out.timings, out.warnings
    scan.processed_at = now()
    if warped_jpg:
        rel = Path("scans") / str(scan.test_id) / f"{scan.id}_w.jpg"
        p = Path(s.storage_dir) / rel
        p.write_bytes(warped_jpg)
        scan.warped_path = str(rel)
    if not out.valid:
        scan.status, scan.invalid_reasons = "REJECTED", out.invalid_reasons
        return scan

    scan.read_student_code = out.student_id.value
    scan.read_test_code = out.test_id.value
    scan.id_columns = out.student_id.columns
    for a in out.answers:
        scan.answers.append(ScanAnswer(question_no=a.question, status=a.status, detected=a.answer,
                                       confidence=a.confidence, fills=a.fills, final_status=a.status,
                                       final_answer=a.answer))
    reasons: List[str] = []
    if out.test_id.ok and out.test_id.value != test.code:
        reasons.append("TEST_ID_MISMATCH")
    student: Optional[User] = None
    if not out.student_id.ok:
        reasons.append("ID_UNREADABLE")
    elif not users_svc.checksum_ok(out.student_id.value):
        reasons.append("ID_CHECKSUM_FAIL")
    else:
        student = await users_svc.find_by_student_code(session, out.student_id.value)
        if student is None:
            reasons.append("ID_NOT_FOUND")
    if student is not None:
        scan.student_user_id = student.id
        if not student.is_active:
            reasons.append("STUDENT_INACTIVE")
        if out.name_text:
            st, sc = compare_names(student.full_name, out.name_text, cfg.name_match_threshold, cfg.name_partial_threshold)
            if st == "MISMATCH" and out.name_conf < 0.6:
                st = "UNREADABLE"           # ishonchsiz OCR -- shaxsni rad etish uchun asos emas
            scan.name_ocr, scan.name_status, scan.name_score = out.name_text[:200], st, sc
            if st == "MISMATCH":
                reasons.append("NAME_MISMATCH")
        else:
            scan.name_status = "UNREADABLE"
    statuses = {a.status for a in out.answers}
    if "UNCERTAIN" in statuses:
        reasons.append("UNCERTAIN_ANSWERS")
    if "MULTIPLE_MARK" in statuses:
        reasons.append("MULTIPLE_MARKS")
    if student is not None and not test.allow_resubmit:
        # bir o'quvchi -- bir natija: ikkinchi titul eskisini JIM almashtirmaydi, admin ongli ravishda tasdiqlaydi
        ex = (await session.execute(select(TestResult).where(TestResult.test_id == test.id,
                                                             TestResult.student_user_id == student.id))).scalar_one_or_none()
        if ex and ex.scan_id != scan.id:
            reasons.append("DUPLICATE_RESULT")
    scan.review_reasons = reasons
    if reasons:
        scan.status = "NEEDS_REVIEW"
        session.add(ScanReviewQueue(scan_id=scan.id, test_id=test.id, reasons=reasons))
    else:
        scan.status = "ACCEPTED"
        await session.flush()
        await results_svc.store_result_from_scan(session, scan, test)
    await audit(session, None, "scan.processed", "scan", scan.id, None, {"status": scan.status, "reasons": reasons})
    return scan


async def mark_failed(session: AsyncSession, scan_id: str, err: str) -> None:
    # faqat hali PROCESSING bo'lsa: boshqa ishchi allaqachon muvaffaqiyatli yakunlagan natijani buzmaslik uchun
    await session.execute(update(StudentScan).where(StudentScan.id == scan_id, StudentScan.status == "PROCESSING")
                          .values(status="FAILED", error=err[:500], processed_at=now()))
    await session.commit()


# ---------------- ko'rish ----------------
async def load_scan(session: AsyncSession, scan_id: str) -> StudentScan:
    sc = (await session.execute(select(StudentScan).where(StudentScan.id == scan_id)
                                .options(selectinload(StudentScan.answers)))).scalar_one_or_none()
    if not sc:
        raise ApiError(404, "SCAN_NOT_FOUND", "Skan topilmadi")
    return sc


def scan_summary(sc: StudentScan) -> dict:
    return {"id": sc.id, "test_id": sc.test_id, "status": sc.status, "attempt": sc.attempt_no,
            "review_reasons": sc.review_reasons or [], "review_texts": [REVIEW_TEXT.get(r, r) for r in (sc.review_reasons or [])],
            "invalid_reasons": sc.invalid_reasons or [], "warnings": sc.warnings or [],
            "read_student_code": sc.read_student_code, "read_test_code": sc.read_test_code,
            "student_user_id": sc.student_user_id, "name_ocr": sc.name_ocr, "name_status": sc.name_status,
            "is_admin_scan": sc.is_admin_scan, "created_at": sc.created_at.isoformat() if sc.created_at else None,
            "processed_at": sc.processed_at.isoformat() if sc.processed_at else None}


async def result_view(session: AsyncSession, sc: StudentScan, reveal_key: bool) -> Optional[dict]:
    """Natija jadvali. To'g'ri javoblar faqat test yakunlangach ko'rsatiladi (kalit tarqalmasligi uchun)."""
    if sc.status not in ("ACCEPTED", "CONFIRMED"):
        return None
    test = await tests_svc.get_by_id(session, sc.test_id, with_keys=True)
    key = tests_svc.key_list(test)
    answers = sorted(sc.answers, key=lambda a: a.question_no)
    g = grade(key, [a.final_status for a in answers], [a.final_answer for a in answers])
    student = (await session.execute(select(User).where(User.id == sc.student_user_id))).scalar_one()
    res = (await session.execute(select(TestResult).where(TestResult.scan_id == sc.id))).scalar_one_or_none()
    show_key = reveal_key or test.status in ("FINALIZED", "ARCHIVED")
    table = []
    for row in g.per_question:
        r = {"q": row["q"], "answer": row["answer"], "status": row["status"], "result": row["result"]}
        if show_key:
            r["correct"] = key[row["q"] - 1]
        table.append(r)
    return {"student_name": student.full_name, "student_code": student.student_code, "test_code": test.code,
            "test_name": test.name, "total": g.total, "correct": g.correct, "incorrect": g.incorrect,
            "blank": g.blank, "multiple": g.multiple, "uncertain": g.uncertain, "percent": g.percent,
            "rank": res.rank if res and res.is_final else None, "table": table, "key_visible": show_key}


# ---------------- admin review ----------------
VALID_OVERRIDE = {"A", "B", "C", "D", "BLANK", "KEEP_MULTIPLE"}


async def resolve_scan(session: AsyncSession, admin: User, sc: StudentScan, overrides: Dict[int, str],
                       student_code: Optional[str], note: str = "") -> StudentScan:
    if sc.status != "NEEDS_REVIEW":
        raise ApiError(409, "NOT_IN_REVIEW", "Skan tekshiruv holatida emas")
    test = await tests_svc.get_by_id(session, sc.test_id)
    if test.status != "ACTIVE":
        raise ApiError(409, "TEST_NOT_ACTIVE", "Test faol emas")
    by_q = {a.question_no: a for a in sc.answers}
    changes = {}
    for q, v in overrides.items():
        q = int(q)
        v = str(v).upper()
        if q not in by_q or v not in VALID_OVERRIDE:
            raise ApiError(400, "BAD_OVERRIDE", f"Noto'g'ri tuzatish: {q}={v}")
        a = by_q[q]
        before = (a.final_status, a.final_answer)
        if v == "KEEP_MULTIPLE":
            if a.status != "MULTIPLE_MARK":
                raise ApiError(400, "BAD_OVERRIDE", "KEEP_MULTIPLE faqat ko'p belgilangan javob uchun")
            a.final_status, a.final_answer = "MULTIPLE_MARK", None
        elif v == "BLANK":
            a.final_status, a.final_answer = "BLANK", None
        else:
            a.final_status, a.final_answer = "ANSWERED", v
        a.resolved_by, a.resolved_at = admin.id, now()
        changes[q] = {"from": before, "to": (a.final_status, a.final_answer)}
    if student_code:
        u = await users_svc.find_by_student_code(session, student_code.strip())
        if not u:
            raise ApiError(404, "STUDENT_NOT_FOUND", "Bunday o'quvchi ID topilmadi yoki nazorat raqami xato")
        if not u.is_active:
            raise ApiError(409, "STUDENT_INACTIVE", "Bu o'quvchi faolsizlantirilgan")
        sc.student_user_id = u.id
        changes["student"] = u.student_code
    await audit(session, admin, "scan.resolve", "scan", sc.id, None, changes, note)
    return sc


async def confirm_scan(session: AsyncSession, admin: User, sc: StudentScan, note: str = "") -> dict:
    if sc.status != "NEEDS_REVIEW":
        raise ApiError(409, "NOT_IN_REVIEW", "Skan tekshiruv holatida emas")
    if sc.student_user_id is None:
        raise ApiError(422, "NO_STUDENT", "Avval o'quvchi ID ni belgilang")
    unresolved = [a.question_no for a in sc.answers if a.final_status == "UNCERTAIN"]
    if unresolved:
        raise ApiError(422, "UNRESOLVED", f"{len(unresolved)} ta noaniq javob hal qilinmagan", {"questions": unresolved})
    test = await tests_svc.get_by_id(session, sc.test_id, with_keys=True)
    if test.status != "ACTIVE":
        raise ApiError(409, "TEST_NOT_ACTIVE", "Test faol emas")
    sc.status, sc.reviewed_by, sc.reviewed_at = "CONFIRMED", admin.id, now()
    await session.flush()
    res = await results_svc.store_result_from_scan(session, sc, test)
    q = (await session.execute(select(ScanReviewQueue).where(ScanReviewQueue.scan_id == sc.id))).scalar_one_or_none()
    if q:
        q.status, q.resolved_at, q.resolved_by = "RESOLVED", now(), admin.id
    await audit(session, admin, "scan.confirm", "scan", sc.id, None, {"result_id": res.id, "correct": res.correct}, note)
    return results_svc.result_dict(res)


async def reject_scan(session: AsyncSession, admin: User, sc: StudentScan, note: str) -> StudentScan:
    if sc.status not in ("NEEDS_REVIEW", "ACCEPTED"):
        raise ApiError(409, "BAD_STATE", "Bu skanni rad etib bo'lmaydi")
    if len((note or "").strip()) < 3:
        raise ApiError(400, "NOTE_REQUIRED", "Sababni yozing")
    test = await tests_svc.get_by_id(session, sc.test_id)
    if test.status != "ACTIVE":
        raise ApiError(409, "TEST_NOT_ACTIVE", "Test faol emas")
    if sc.status == "ACCEPTED":
        res = (await session.execute(select(TestResult).where(TestResult.scan_id == sc.id))).scalar_one_or_none()
        if res:
            await session.delete(res)
    sc.status, sc.invalid_reasons = "REJECTED", ["ADMIN_REJECTED"]
    sc.reviewed_by, sc.reviewed_at = admin.id, now()
    q = (await session.execute(select(ScanReviewQueue).where(ScanReviewQueue.scan_id == sc.id))).scalar_one_or_none()
    if q:
        q.status, q.resolved_at, q.resolved_by = "RESOLVED", now(), admin.id
    await audit(session, admin, "scan.reject", "scan", sc.id, None, None, note)
    return sc


def crop_row_jpeg(abs_warped: str, q: int, n_questions: int = 90) -> bytes:
    img = cv2.imread(abs_warped, cv2.IMREAD_COLOR)
    if img is None:
        raise ApiError(404, "NO_IMAGE", "Rasm topilmadi")
    x0, y0, x1, y1 = template(n_questions).row_box_px(q - 1)
    crop = img[max(0, y0):y1, max(0, x0):x1]
    crop = cv2.resize(crop, None, fx=2.0, fy=2.0, interpolation=cv2.INTER_CUBIC)
    ok, buf = cv2.imencode(".jpg", crop, [cv2.IMWRITE_JPEG_QUALITY, 90])
    return buf.tobytes()


async def list_scans(session: AsyncSession, test_id: Optional[int], status: Optional[str], page: int, size: int):
    stmt = select(StudentScan)
    if test_id:
        stmt = stmt.where(StudentScan.test_id == test_id)
    if status:
        stmt = stmt.where(StudentScan.status == status)
    total = (await session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    rows = (await session.execute(stmt.order_by(StudentScan.created_at.desc()).offset((page - 1) * size).limit(size))).scalars().all()
    return rows, total
