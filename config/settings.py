"""Sozlamalar: faqat muhit o'zgaruvchilari (.env). Maxfiy qiymatlar kodda yo'q."""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import FrozenSet

ROOT = Path(__file__).resolve().parents[1]


def _load_dotenv(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


if os.getenv("EXAM_SCANNER_NO_DOTENV") != "1":        # testlar haqiqiy .env ni o'qimasligi uchun
    _load_dotenv(ROOT / ".env")

log = logging.getLogger("settings")
MAX_TG_ID = 1 << 52                                   # Telegram foydalanuvchi ID si 52 bitga sig'adi


def _ids(raw: str) -> FrozenSet[int]:
    out = set()
    for x in raw.replace(";", ",").split(","):
        x = x.strip()
        if not x:
            continue
        if x.isdigit() and 0 < int(x) < MAX_TG_ID:
            out.add(int(x))
        else:
            log.warning("ADMIN_TELEGRAM_IDS ichida noto'g'ri qiymat o'tkazib yuborildi: %r", x)
    return frozenset(out)


@dataclass(frozen=True)
class Settings:
    app_name: str = field(default_factory=lambda: os.getenv("APP_NAME", "EXAM SCANNER"))
    bot_token: str = field(default_factory=lambda: os.getenv("BOT_TOKEN", ""))
    admin_ids: FrozenSet[int] = field(default_factory=lambda: _ids(os.getenv("ADMIN_TELEGRAM_IDS", "")))
    database_url: str = field(default_factory=lambda: os.getenv(
        "DATABASE_URL", "postgresql+asyncpg://exam:exam@localhost:5432/exam"))
    redis_url: str = field(default_factory=lambda: os.getenv("REDIS_URL", ""))
    webapp_url: str = field(default_factory=lambda: os.getenv("WEBAPP_URL", "https://example.com"))
    storage_dir: Path = field(default_factory=lambda: Path(os.getenv("STORAGE_DIR", str(ROOT / "storage"))))
    export_dir: Path = field(default_factory=lambda: Path(os.getenv("EXPORT_DIR", str(ROOT / "exports"))))
    template_path: str = field(default_factory=lambda: os.getenv("TEMPLATE_PATH", ""))          # 90 talik titul JSON
    template_path_60: str = field(default_factory=lambda: os.getenv("TEMPLATE_PATH_60", ""))    # 60 talik titul JSON
    init_data_max_age: int = field(default_factory=lambda: int(os.getenv("INIT_DATA_MAX_AGE", "86400")))
    max_upload_mb: int = field(default_factory=lambda: int(os.getenv("MAX_UPLOAD_MB", "12")))
    worker_concurrency: int = field(default_factory=lambda: int(os.getenv("WORKER_CONCURRENCY", "2")))
    queue_max: int = field(default_factory=lambda: int(os.getenv("QUEUE_MAX", "5000")))
    ocr_engine: str = field(default_factory=lambda: os.getenv("OCR_ENGINE", "tesseract"))
    student_id_digits: int = field(default_factory=lambda: int(os.getenv("STUDENT_ID_DIGITS", "4")))
    # 1 bo'lsa oxirgi raqam Luhn nazorat raqami (4 xonada faqat 999 o'quvchi sig'adi). Standart: o'chiq.
    student_id_checksum: bool = field(default_factory=lambda: os.getenv("STUDENT_ID_CHECKSUM", "0") == "1")
    run_workers_in_api: bool = field(default_factory=lambda: os.getenv("RUN_WORKERS_IN_API", "1") == "1")
    log_json: bool = field(default_factory=lambda: os.getenv("LOG_JSON", "1") == "1")
    metrics_token: str = field(default_factory=lambda: os.getenv("METRICS_TOKEN", ""))

    def is_owner(self, telegram_id: int | None) -> bool:
        """Egalar (super-adminlar): faqat .env dagi ADMIN_TELEGRAM_IDS. Ularni bot orqali o'chirib bo'lmaydi.
        Oddiy adminlar bazadagi `admins` jadvalida (backend/services/admins.py)."""
        return telegram_id is not None and telegram_id in self.admin_ids


_settings: Settings | None = None


def get_settings() -> Settings:
    global _settings
    if _settings is None:
        _settings = Settings()
    return _settings
