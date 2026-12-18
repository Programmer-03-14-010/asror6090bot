"""Testlar uchun umumiy muhit: haqiqiy .env va haqiqiy bot tokeni HECH QACHON ishlatilmaydi."""
import os
import tempfile

TMP = tempfile.mkdtemp()
os.environ.update({"EXAM_SCANNER_NO_DOTENV": "1", "BOT_TOKEN": "123456:TEST-TOKEN", "ADMIN_TELEGRAM_IDS": "1001",
                   "DATABASE_URL": f"sqlite+aiosqlite:///{TMP}/t.db", "AUTO_CREATE_TABLES": "1",
                   "STORAGE_DIR": f"{TMP}/storage", "EXPORT_DIR": f"{TMP}/exports", "OCR_ENGINE": "none",
                   "RUN_WORKERS_IN_API": "1", "LOG_JSON": "0", "REDIS_URL": "", "METRICS_TOKEN": "mt-secret",
                   "WEBAPP_URL": "https://example.com"})
