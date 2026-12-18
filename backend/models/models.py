"""Ma'lumotlar bazasi sxemasi (SQLAlchemy 2.x)."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import (JSON, BigInteger, Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text,
                        UniqueConstraint)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.db import Base


def now() -> datetime:
    return datetime.now(timezone.utc)


def uid() -> str:
    return str(uuid.uuid4())


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)


class User(Base, TimestampMixin):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    telegram_id: Mapped[Optional[int]] = mapped_column(BigInteger, unique=True, index=True, nullable=True)
    tg_username: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    full_name: Mapped[str] = mapped_column(String(160))
    phone: Mapped[Optional[str]] = mapped_column(String(20), nullable=True, index=True)
    # Tituldagi ID (Telegram ID EMAS). Uni FAQAT ADMIN kiritadi. Admin hisoblarida (o'quvchi bo'lmaganlarda) NULL.
    student_code: Mapped[Optional[str]] = mapped_column(String(10), unique=True, index=True, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by_admin: Mapped[bool] = mapped_column(Boolean, default=False)
    # Diqqat: rol bu yerda saqlanmaydi -- admin huquqi `admins` jadvali va ADMIN_TELEGRAM_IDS (egalar) orqali.


class Admin(Base):
    """Bot/Mini App'dan foydalanishga ruxsat berilgan adminlar (egalardan tashqari: ular .env da)."""
    __tablename__ = "admins"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    telegram_id: Mapped[int] = mapped_column(BigInteger, unique=True, index=True)
    added_by_tg: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    removed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    removed_by_tg: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)


class Test(Base, TimestampMixin):
    __tablename__ = "tests"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(4), unique=True, index=True)   # 0000-9999, hech qachon qayta ishlatilmaydi
    name: Mapped[str] = mapped_column(String(200), default="")
    status: Mapped[str] = mapped_column(String(16), default="DRAFT", index=True)  # DRAFT|ACTIVE|FINALIZED|ARCHIVED
    n_questions: Mapped[int] = mapped_column(Integer, default=90)
    key_confirmed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    allow_resubmit: Mapped[bool] = mapped_column(Boolean, default=False)
    max_attempts: Mapped[int] = mapped_column(Integer, default=5)
    created_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"), nullable=True)
    activated_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    finalized_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    archived_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    finalize_note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    force_finalized: Mapped[bool] = mapped_column(Boolean, default=False)
    keys: Mapped[list["TestAnswerKey"]] = relationship(back_populates="test", cascade="all, delete-orphan",
                                                       order_by="TestAnswerKey.question_no")


class TestAnswerKey(Base):
    __tablename__ = "test_answer_keys"
    __table_args__ = (UniqueConstraint("test_id", "question_no", name="uq_key_q"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    test_id: Mapped[int] = mapped_column(ForeignKey("tests.id", ondelete="RESTRICT"), index=True)
    question_no: Mapped[int] = mapped_column(Integer)
    answer: Mapped[Optional[str]] = mapped_column(String(1), nullable=True)
    test: Mapped[Test] = relationship(back_populates="keys")


class StudentScan(Base):
    __tablename__ = "student_scans"
    __table_args__ = (
        Index("ix_scan_test_status", "test_id", "status"),
        Index("ix_scan_student_test", "student_user_id", "test_id"),
        Index("ix_scan_hash", "test_id", "image_sha256"),
        UniqueConstraint("uploader_id", "idempotency_key", name="uq_scan_idem"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    test_id: Mapped[int] = mapped_column(ForeignKey("tests.id", ondelete="RESTRICT"))
    uploader_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    student_user_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"), nullable=True)
    is_admin_scan: Mapped[bool] = mapped_column(Boolean, default=False)
    attempt_no: Mapped[int] = mapped_column(Integer, default=1)
    # QUEUED|PROCESSING|REJECTED|NEEDS_REVIEW|ACCEPTED|CONFIRMED|SUPERSEDED|FAILED
    status: Mapped[str] = mapped_column(String(16), default="QUEUED", index=True)
    review_reasons: Mapped[list] = mapped_column(JSON, default=list)
    invalid_reasons: Mapped[list] = mapped_column(JSON, default=list)
    warnings: Mapped[list] = mapped_column(JSON, default=list)
    read_student_code: Mapped[Optional[str]] = mapped_column(String(12), nullable=True)
    read_test_code: Mapped[Optional[str]] = mapped_column(String(8), nullable=True)
    id_columns: Mapped[Optional[list]] = mapped_column(JSON, nullable=True)
    name_ocr: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    name_status: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    name_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    name_confirmed_by_user: Mapped[bool] = mapped_column(Boolean, default=False)
    metrics: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    timings: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    image_path: Mapped[str] = mapped_column(String(300))
    warped_path: Mapped[Optional[str]] = mapped_column(String(300), nullable=True)
    image_sha256: Mapped[str] = mapped_column(String(64))
    idempotency_key: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    claimed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    processed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    reviewed_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"), nullable=True)
    reviewed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    answers: Mapped[list["ScanAnswer"]] = relationship(back_populates="scan", cascade="all, delete-orphan",
                                                       order_by="ScanAnswer.question_no")


class ScanAnswer(Base):
    __tablename__ = "scan_answers"
    __table_args__ = (UniqueConstraint("scan_id", "question_no", name="uq_scan_q"),)
    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    scan_id: Mapped[str] = mapped_column(ForeignKey("student_scans.id", ondelete="CASCADE"), index=True)
    question_no: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16))            # OMR qarori
    detected: Mapped[Optional[str]] = mapped_column(String(1), nullable=True)
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    fills: Mapped[Optional[list]] = mapped_column(JSON, nullable=True)
    final_status: Mapped[str] = mapped_column(String(16))      # admin ko'rib chiqqandan keyingi (boshida = status)
    final_answer: Mapped[Optional[str]] = mapped_column(String(1), nullable=True)
    resolved_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"), nullable=True)
    resolved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    scan: Mapped[StudentScan] = relationship(back_populates="answers")


class TestResult(Base, TimestampMixin):
    __tablename__ = "test_results"
    __table_args__ = (UniqueConstraint("test_id", "student_user_id", name="uq_result_student"),
                      Index("ix_result_rank", "test_id", "correct"))
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    test_id: Mapped[int] = mapped_column(ForeignKey("tests.id", ondelete="RESTRICT"), index=True)
    student_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    scan_id: Mapped[str] = mapped_column(ForeignKey("student_scans.id"))
    student_code: Mapped[str] = mapped_column(String(10))       # tarixiy nusxa
    student_name: Mapped[str] = mapped_column(String(160))
    correct: Mapped[int] = mapped_column(Integer)
    incorrect: Mapped[int] = mapped_column(Integer)
    blank: Mapped[int] = mapped_column(Integer)
    multiple: Mapped[int] = mapped_column(Integer, default=0)
    uncertain: Mapped[int] = mapped_column(Integer, default=0)
    total: Mapped[int] = mapped_column(Integer, default=90)
    percent: Mapped[float] = mapped_column(Float)
    rank: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    is_final: Mapped[bool] = mapped_column(Boolean, default=False)
    scanned_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class TestResultFile(Base):
    __tablename__ = "test_result_files"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    test_id: Mapped[int] = mapped_column(ForeignKey("tests.id", ondelete="RESTRICT"), index=True)
    kind: Mapped[str] = mapped_column(String(8))                # xlsx|csv|pdf
    filename: Mapped[str] = mapped_column(String(200))
    path: Mapped[str] = mapped_column(String(400))
    size: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))
    created_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class AdminAction(Base):
    __tablename__ = "admin_actions"
    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    actor_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)
    actor_telegram_id: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    action: Mapped[str] = mapped_column(String(48), index=True)
    entity_type: Mapped[str] = mapped_column(String(32))
    entity_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    before: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    after: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)


class ScanReviewQueue(Base):
    __tablename__ = "scan_review_queue"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    scan_id: Mapped[str] = mapped_column(ForeignKey("student_scans.id", ondelete="CASCADE"), unique=True)
    test_id: Mapped[int] = mapped_column(ForeignKey("tests.id"), index=True)
    reasons: Mapped[list] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(10), default="OPEN", index=True)   # OPEN|RESOLVED
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    resolved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    resolved_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"), nullable=True)


class AppSetting(Base):
    __tablename__ = "app_settings"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[dict] = mapped_column(JSON)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)
    updated_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"), nullable=True)
