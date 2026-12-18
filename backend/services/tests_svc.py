"""Testlar: yaratish, javob kaliti, faollashtirish, yakunlash, arxivlash."""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Dict, List, Optional, Sequence

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from backend.models.models import StudentScan, Test, TestAnswerKey, TestResult, User
from backend.services.core import ApiError, audit
from backend.services.ranking import competition_ranks

N_Q = 90                  # standart (eski kod uchun)
SIZES = (60, 90)          # ruxsat etilgan test o'lchamlari
OPTS = "ABCD"
CODE_RE = re.compile(r"^\d{4}$")
PENDING = ("QUEUED", "PROCESSING", "NEEDS_REVIEW")


def _now():
    return datetime.now(timezone.utc)


async def get_by_code(session: AsyncSession, code: str, with_keys: bool = False) -> Optional[Test]:
    stmt = select(Test).where(Test.code == code)
    if with_keys:
        stmt = stmt.options(selectinload(Test.keys))
    return (await session.execute(stmt)).scalar_one_or_none()


async def get_by_id(session: AsyncSession, tid: int, with_keys: bool = False) -> Test:
    stmt = select(Test).where(Test.id == tid)
    if with_keys:
        stmt = stmt.options(selectinload(Test.keys))
    t = (await session.execute(stmt)).scalar_one_or_none()
    if not t:
        raise ApiError(404, "TEST_NOT_FOUND", "Test topilmadi")
    return t


def check_size(n: int) -> int:
    if n not in SIZES:
        raise ApiError(400, "BAD_SIZE", "Test 60 talik yoki 90 talik bo'lishi kerak")
    return n


def _check_answers(answers: Sequence[Optional[str]], n: int = N_Q) -> List[Optional[str]]:
    if len(answers) != n:
        raise ApiError(400, "BAD_KEY", f"Javoblar soni {n} bo'lishi kerak")
    out = []
    for a in answers:
        a = (a or None)
        if a is not None:
            a = str(a).upper()
            if a not in OPTS:
                raise ApiError(400, "BAD_KEY", "Javoblar faqat A, B, C, D bo'lishi mumkin")
        out.append(a)
    return out


async def create_test(session: AsyncSession, actor: User, code: str, name: str = "",
                      answers: Optional[Sequence[Optional[str]]] = None, n_questions: int = N_Q) -> Test:
    n_questions = check_size(n_questions)
    if not CODE_RE.match(code or ""):
        raise ApiError(400, "BAD_CODE", "Test ID 4 xonali raqam bo'lishi kerak (0000-9999)")
    if await get_by_code(session, code):
        raise ApiError(409, "CODE_TAKEN", "Bu test ID band (arxivlangan testlarniki ham qayta ishlatilmaydi)")
    answers = _check_answers(answers, n_questions) if answers is not None else [None] * n_questions
    t = Test(code=code, name=(name or "").strip()[:200], created_by=actor.id, n_questions=n_questions)
    t.keys = [TestAnswerKey(question_no=i + 1, answer=answers[i]) for i in range(n_questions)]
    try:
        async with session.begin_nested():
            session.add(t)
            await session.flush()
    except IntegrityError:
        raise ApiError(409, "CODE_TAKEN", "Bu test ID band")
    await audit(session, actor, "test.create", "test", t.id, None, {"code": code, "name": t.name, "n_questions": n_questions})
    return t


async def set_key(session: AsyncSession, actor: User, t: Test, answers: Sequence[Optional[str]]) -> Test:
    if t.status != "DRAFT":
        raise ApiError(409, "NOT_DRAFT", "Javob kalitini faqat qoralama (DRAFT) testda o'zgartirish mumkin")
    answers = _check_answers(answers, t.n_questions)
    before = [k.answer for k in t.keys]
    for k in t.keys:
        k.answer = answers[k.question_no - 1]
    t.key_confirmed_at = None
    await audit(session, actor, "test.key.save", "test", t.id, {"filled": sum(1 for a in before if a)},
                {"filled": sum(1 for a in answers if a)})
    return t


def key_list(t: Test) -> List[Optional[str]]:
    return [k.answer for k in sorted(t.keys, key=lambda k: k.question_no)]


async def confirm_key(session: AsyncSession, actor: User, t: Test) -> Test:
    if t.status != "DRAFT":
        raise ApiError(409, "NOT_DRAFT", "Test qoralama holatda emas")
    missing = [i + 1 for i, a in enumerate(key_list(t)) if a is None]
    if missing:
        raise ApiError(422, "KEY_INCOMPLETE", f"{len(missing)} ta savolga javob belgilanmagan", {"missing": missing})
    t.key_confirmed_at = _now()
    await audit(session, actor, "test.key.confirm", "test", t.id)
    return t


async def activate(session: AsyncSession, actor: User, t: Test) -> Test:
    if t.status != "DRAFT":
        raise ApiError(409, "NOT_DRAFT", "Faqat qoralama testni faollashtirish mumkin")
    missing = [i + 1 for i, a in enumerate(key_list(t)) if a is None]
    if missing:
        raise ApiError(422, "KEY_INCOMPLETE", f"{len(missing)} ta savolga javob belgilanmagan", {"missing": missing})
    if not t.key_confirmed_at:
        raise ApiError(422, "KEY_NOT_CONFIRMED", "Avval javob kalitini tasdiqlang")
    t.status, t.activated_at = "ACTIVE", _now()
    await audit(session, actor, "test.activate", "test", t.id)
    return t


async def update_policy(session: AsyncSession, actor: User, t: Test, allow_resubmit: Optional[bool],
                        max_attempts: Optional[int], name: Optional[str]) -> Test:
    before = {"allow_resubmit": t.allow_resubmit, "max_attempts": t.max_attempts, "name": t.name}
    if t.status in ("FINALIZED", "ARCHIVED"):
        raise ApiError(409, "LOCKED", "Yakunlangan testni o'zgartirib bo'lmaydi")
    if allow_resubmit is not None:
        t.allow_resubmit = allow_resubmit
    if max_attempts is not None:
        if not 1 <= max_attempts <= 20:
            raise ApiError(400, "BAD_VALUE", "Urinishlar soni 1..20")
        t.max_attempts = max_attempts
    if name is not None:
        t.name = name.strip()[:200]
    await audit(session, actor, "test.policy", "test", t.id, before,
                {"allow_resubmit": t.allow_resubmit, "max_attempts": t.max_attempts, "name": t.name})
    return t


async def summary(session: AsyncSession, t: Test) -> Dict[str, int]:
    rows = (await session.execute(select(StudentScan.status, func.count()).where(StudentScan.test_id == t.id)
                                  .group_by(StudentScan.status))).all()
    by = {r[0]: r[1] for r in rows}
    n_res = (await session.execute(select(func.count()).select_from(TestResult).where(TestResult.test_id == t.id))).scalar_one()
    return {"results": n_res, "scans_total": sum(by.values()), "pending_review": by.get("NEEDS_REVIEW", 0),
            "processing": by.get("QUEUED", 0) + by.get("PROCESSING", 0), "rejected": by.get("REJECTED", 0),
            "failed": by.get("FAILED", 0), "confirmed": by.get("CONFIRMED", 0), "accepted": by.get("ACCEPTED", 0)}


async def finalize(session: AsyncSession, actor: User, t: Test, force: bool = False, note: str = "") -> Test:
    if t.status != "ACTIVE":
        raise ApiError(409, "NOT_ACTIVE", "Faqat faol testni yakunlash mumkin")
    s = await summary(session, t)
    unresolved = s["pending_review"] + s["processing"]
    if unresolved and not (force and len((note or "").strip()) >= 5):
        raise ApiError(409, "UNRESOLVED_SCANS",
                       f"{unresolved} ta skan hali tekshirilmagan. Tekshiring yoki sababni yozib majburan yakunlang.",
                       {"summary": s})
    results = (await session.execute(select(TestResult).where(TestResult.test_id == t.id))).scalars().all()
    ranks = competition_ranks([r.correct for r in results])
    for r, rk in zip(results, ranks):
        r.rank, r.is_final = rk, True
    t.status, t.finalized_at = "FINALIZED", _now()
    t.force_finalized, t.finalize_note = bool(unresolved), (note or "").strip() or None
    await audit(session, actor, "test.finalize", "test", t.id, None,
                {"summary": s, "forced": bool(unresolved)}, note)
    return t


async def archive(session: AsyncSession, actor: User, t: Test) -> Test:
    if t.status not in ("DRAFT", "FINALIZED"):
        raise ApiError(409, "BAD_STATE", "Faqat qoralama yoki yakunlangan testni arxivlash mumkin")
    t.status, t.archived_at = "ARCHIVED", _now()      # qator o'chirilmaydi: ID band qoladi, natijalar saqlanadi
    await audit(session, actor, "test.archive", "test", t.id)
    return t


async def list_tests(session: AsyncSession, status: Optional[str], page: int, size: int):
    stmt = select(Test)
    if status:
        stmt = stmt.where(Test.status == status)
    total = (await session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    rows = (await session.execute(stmt.order_by(Test.id.desc()).offset((page - 1) * size).limit(size))).scalars().all()
    return rows, total
