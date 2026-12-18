"""FastAPI ilovasi: API + Mini App statik fayllari."""
from __future__ import annotations

import hmac
import logging
import os
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select, text

from backend.api import admin, student
from backend.db import Base, engine, init_engine, session_factory
from backend.logging_setup import setup_logging
from backend.models import models  # noqa: F401  (jadvallarni ro'yxatga olish)
from backend.services.core import ApiError
from config.settings import get_settings

log = logging.getLogger("api")
FRONT = Path(__file__).resolve().parents[1] / "frontend" / "static"


@asynccontextmanager
async def lifespan(app: FastAPI):
    setup_logging()
    s = get_settings()
    if not s.bot_token:
        log.warning("BOT_TOKEN sozlanmagan -- autentifikatsiya ishlamaydi")
    init_engine()
    if os.getenv("AUTO_CREATE_TABLES", "0") == "1":      # faqat dev; productionda alembic upgrade head
        async with engine().begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
    Path(s.storage_dir).mkdir(parents=True, exist_ok=True)
    Path(s.export_dir).mkdir(parents=True, exist_ok=True)
    tasks, stop, pool = [], None, None
    if s.run_workers_in_api:
        from backend.worker import start_workers
        tasks, stop, pool = start_workers()
    yield
    if stop:
        stop.set()
        for t in tasks:
            t.cancel()
        pool.shutdown(wait=False)
    await engine().dispose()


app = FastAPI(title=get_settings().app_name, lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.include_router(student.router)
app.include_router(admin.router)

CSP = ("default-src 'self'; script-src 'self' https://telegram.org; style-src 'self' 'unsafe-inline'; "
       "img-src 'self' data: blob:; connect-src 'self'; media-src 'self' blob:; "
       "frame-ancestors 'self' https://web.telegram.org https://webk.telegram.org https://webz.telegram.org; "
       "base-uri 'none'; form-action 'self'")


def _body_limit(path: str) -> int:
    s = get_settings()
    if path == "/api/scans":
        return (s.max_upload_mb + 1) * 1024 * 1024
    if path == "/api/scan/preview":
        return 4 * 1024 * 1024
    return 1024 * 1024                                  # JSON so'rovlar


@app.middleware("http")
async def security_and_logging(request: Request, call_next):
    rid = (request.headers.get("x-request-id") or "")[:40]
    if not rid.replace("-", "").isalnum():              # log'ga begona belgilar kirmasin
        rid = uuid.uuid4().hex[:12]
    t0 = time.perf_counter()
    if request.method in ("POST", "PUT", "PATCH") and request.headers.get("content-length"):
        try:
            too_big = int(request.headers["content-length"]) > _body_limit(request.url.path)
        except ValueError:
            too_big = True
        if too_big:                                     # katta tanani o'qimasdan rad etamiz
            return JSONResponse({"error": {"code": "TOO_LARGE", "message": "So'rov hajmi juda katta"}}, status_code=413)
    try:
        resp = await call_next(request)
    except Exception:
        log.exception("unhandled rid=%s path=%s", rid, request.url.path)
        resp = JSONResponse({"error": {"code": "INTERNAL", "message": "Ichki xatolik"}}, status_code=500)
    resp.headers["X-Request-ID"] = rid
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "no-referrer"
    resp.headers["Permissions-Policy"] = "camera=(self), microphone=(), geolocation=()"
    resp.headers["Content-Security-Policy"] = CSP
    if request.url.path.startswith("/api"):
        resp.headers["Cache-Control"] = resp.headers.get("Cache-Control", "no-store")
        ms = (time.perf_counter() - t0) * 1000
        log.info("%s %s %s %.0fms rid=%s", request.method, request.url.path, resp.status_code, ms, rid)
    return resp


@app.exception_handler(ApiError)
async def api_error(request: Request, exc: ApiError):
    return JSONResponse({"error": {"code": exc.code, "message": exc.message, **exc.extra}}, status_code=exc.status)


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc):
    return JSONResponse({"error": {"code": "VALIDATION", "message": "So'rov ma'lumotlari noto'g'ri"}}, status_code=422)


@app.get("/health")
async def health():
    try:
        async with session_factory()() as s:
            await s.execute(text("SELECT 1"))
        return {"ok": True}
    except Exception:
        return JSONResponse({"ok": False}, status_code=503)


@app.get("/metrics")
async def metrics(request: Request):
    tok = get_settings().metrics_token
    given = request.headers.get("x-metrics-token", "")
    if not tok or tok == "change-me" or not hmac.compare_digest(given.encode(), tok.encode()):
        return PlainTextResponse("forbidden", status_code=403)
    from backend.models.models import StudentScan
    async with session_factory()() as s:
        rows = (await s.execute(select(StudentScan.status, func.count()).group_by(StudentScan.status))).all()
    lines = ["# TYPE exam_scans gauge"] + [f'exam_scans{{status="{k}"}} {v}' for k, v in rows]
    return PlainTextResponse("\n".join(lines) + "\n")


app.mount("/static", StaticFiles(directory=str(FRONT)), name="static")


@app.get("/")
async def index():
    return FileResponse(FRONT / "index.html", headers={"Cache-Control": "no-cache"})
