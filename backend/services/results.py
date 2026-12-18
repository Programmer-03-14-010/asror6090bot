"""Natijalar: hisoblash, reyting, statistika, tuzatish (correction), eksport fayllari."""
from __future__ import annotations

import asyncio
import hashlib
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from backend.models.models import (ScanAnswer, StudentScan, Test, TestResult, TestResultFile, User)
from backend.services import tests_svc
from backend.services.core import ApiError, audit
from backend.services.export_builders import ResultRow, build_csv, build_pdf, build_xlsx
from backend.services.grading import grade
from backend.services.ranking import competition_ranks, stats
from config.settings import get_settings


def _now():
    return datetime.now(timezone.utc)


async def store_result_from_scan(session: AsyncSession, scan: StudentScan, test: Test) -> TestResult:
    """Tasdiqlangan/ACCEPTED skandan yakuniy natijani yozadi (bir o'quvchi -- bir test -- bitta natija)."""
    if test.status == "FINALIZED" or test.status == "ARCHIVED":
        raise ApiError(409, "LOCKED", "Test yakunlangan: natijani faqat admin correction orqali o'zgartirish mumkin")
    if scan.student_user_id is None:
        raise ApiError(422, "NO_STUDENT", "O'quvchi aniqlanmagan")
    if test.keys is None or len(test.keys) != test.n_questions:
        raise ApiError(500, "NO_KEY", "Javob kaliti topilmadi")
    key = tests_svc.key_list(test)
    answers = sorted(scan.answers, key=lambda a: a.question_no)
    g = grade(key, [a.final_status for a in answers], [a.final_answer for a in answers])
    if g.uncertain:
        raise ApiError(422, "UNRESOLVED", "Noaniq javoblar hal qilinmagan")
    student = (await session.execute(select(User).where(User.id == scan.student_user_id))).scalar_one()
    res = (await session.execute(select(TestResult).where(TestResult.test_id == test.id,
                                                          TestResult.student_user_id == student.id))).scalar_one_or_none()
    if res and res.scan_id != scan.id:
        old = (await session.execute(select(StudentScan).where(StudentScan.id == res.scan_id))).scalar_one_or_none()
        if old and old.status in ("ACCEPTED", "CONFIRMED"):
            old.status = "SUPERSEDED"
    vals = dict(scan_id=scan.id, student_code=student.student_code, student_name=student.full_name, correct=g.correct,
                incorrect=g.incorrect, blank=g.blank, multiple=g.multiple, uncertain=g.uncertain, total=g.total,
                percent=g.percent, scanned_at=scan.created_at)
    if res:
        for k, v in vals.items():
            setattr(res, k, v)
        await session.flush()
        return res
    res = TestResult(test_id=test.id, student_user_id=student.id, **vals)
    try:
        async with session.begin_nested():            # ikki ishchi bir vaqtda yozsa -- ikkinchisi yangilaydi, xato bermaydi
            session.add(res)
            await session.flush()
    except IntegrityError:
        res = (await session.execute(select(TestResult).where(TestResult.test_id == test.id,
                                                              TestResult.student_user_id == student.id))).scalar_one()
        for k, v in vals.items():
            setattr(res, k, v)
        await session.flush()
    return res


async def result_rows(session: AsyncSession, test: Test) -> List[TestResult]:
    rows = (await session.execute(select(TestResult).where(TestResult.test_id == test.id)
                                  .order_by(TestResult.correct.desc(), TestResult.student_name))).scalars().all()
    if test.status not in ("FINALIZED", "ARCHIVED"):
        ranks = competition_ranks([r.correct for r in rows])      # vaqtinchalik reyting (saqlanmaydi)
        for r, rk in zip(rows, ranks):
            r.rank = rk
    return list(rows)


def result_dict(r: TestResult) -> dict:
    return {"id": r.id, "rank": r.rank, "student_code": r.student_code, "student_name": r.student_name,
            "correct": r.correct, "incorrect": r.incorrect, "blank": r.blank, "multiple": r.multiple,
            "uncertain": r.uncertain, "percent": r.percent, "scan_id": r.scan_id, "is_final": r.is_final,
            "scanned_at": r.scanned_at.isoformat() if r.scanned_at else None}


async def test_stats(session: AsyncSession, test: Test) -> dict:
    rows = await result_rows(session, test)
    return stats([r.correct for r in rows], test.n_questions)


async def correct_result(session: AsyncSession, admin: User, test: Test, scan: StudentScan,
                         question_no: int, new_answer: Optional[str], note: str) -> TestResult:
    """Yakunlangan testda natijani audit bilan tuzatish."""
    if test.status != "FINALIZED":
        raise ApiError(409, "NOT_FINALIZED", "Correction faqat yakunlangan test uchun")
    if len((note or "").strip()) < 5:
        raise ApiError(400, "NOTE_REQUIRED", "Tuzatish sababini yozing")
    if new_answer is not None and new_answer not in ("A", "B", "C", "D", "BLANK"):
        raise ApiError(400, "BAD_ANSWER", "Javob A/B/C/D yoki BLANK")
    ans = next((a for a in scan.answers if a.question_no == question_no), None)
    if not ans:
        raise ApiError(404, "NO_QUESTION", "Savol topilmadi")
    before = {"q": question_no, "status": ans.final_status, "answer": ans.final_answer}
    if new_answer == "BLANK" or new_answer is None:
        ans.final_status, ans.final_answer = "BLANK", None
    else:
        ans.final_status, ans.final_answer = "ANSWERED", new_answer
    ans.resolved_by, ans.resolved_at = admin.id, _now()
    key = tests_svc.key_list(test)
    answers = sorted(scan.answers, key=lambda a: a.question_no)
    g = grade(key, [a.final_status for a in answers], [a.final_answer for a in answers])
    res = (await session.execute(select(TestResult).where(TestResult.scan_id == scan.id))).scalar_one()
    old = result_dict(res)
    res.correct, res.incorrect, res.blank, res.multiple, res.uncertain, res.percent = (
        g.correct, g.incorrect, g.blank, g.multiple, g.uncertain, g.percent)
    allr = (await session.execute(select(TestResult).where(TestResult.test_id == test.id))).scalars().all()
    for r, rk in zip(allr, competition_ranks([r.correct for r in allr])):
        r.rank = rk
    await audit(session, admin, "result.correct", "test_result", res.id, {**before, "result": old},
                {"q": question_no, "answer": new_answer, "result": result_dict(res)}, note)
    return res


# ---------------- eksport ----------------
def _safe(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]", "_", s)[:60]


def _rows_for_export(results: List[TestResult], test: Test) -> List[ResultRow]:
    return [ResultRow(rank=r.rank or 0, student_code=r.student_code, full_name=r.student_name, correct=r.correct,
                      incorrect=r.incorrect, blank=r.blank, uncertain=r.uncertain + r.multiple, percent=r.percent,
                      test_code=test.code, scanned_at=r.scanned_at or _now()) for r in results]


async def generate_exports(session: AsyncSession, test: Test, admin: Optional[User],
                           kinds=("xlsx", "csv", "pdf")) -> List[TestResultFile]:
    s = get_settings()
    results = await result_rows(session, test)
    rows = _rows_for_export(results, test)
    st = stats([r.correct for r in results], test.n_questions)
    stamp = _now().strftime("%Y%m%d_%H%M%S")
    out_dir = Path(s.export_dir) / f"test_{test.code}"
    out_dir.mkdir(parents=True, exist_ok=True)
    loop = asyncio.get_running_loop()
    builders = {
        "xlsx": lambda: build_xlsx(rows, test.name),
        "csv": lambda: build_csv(rows),
        "pdf": lambda: build_pdf(rows, test.code, test.name, st, s.app_name, test.finalized_at),
    }
    files: List[TestResultFile] = []
    for kind in kinds:
        data = await loop.run_in_executor(None, builders[kind])
        name = f"natijalar_{_safe(test.code)}_{stamp}.{kind}"
        path = out_dir / name
        path.write_bytes(data)
        f = TestResultFile(test_id=test.id, kind=kind, filename=name, path=str(path), size=len(data),
                           sha256=hashlib.sha256(data).hexdigest(), created_by=admin.id if admin else None)
        session.add(f)
        files.append(f)
    await session.flush()
    await audit(session, admin, "export.generate", "test", test.id, None, {"kinds": list(kinds)})
    return files


async def list_files(session: AsyncSession, test_id: Optional[int] = None, page: int = 1, size: int = 30):
    stmt = select(TestResultFile)
    if test_id:
        stmt = stmt.where(TestResultFile.test_id == test_id)
    total = (await session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    rows = (await session.execute(stmt.order_by(TestResultFile.id.desc()).offset((page - 1) * size).limit(size))).scalars().all()
    return rows, total
