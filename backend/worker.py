"""Fon ishchilari: DB navbatidan (SKIP LOCKED) skanlarni olib OMR bajaradi.
Alohida jarayon sifatida ham ishlaydi:  python -m backend.worker
"""
from __future__ import annotations

import asyncio
import logging
import signal
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from sqlalchemy import select

from backend.db import session_factory
from backend.models.models import Test
from backend.services import scans as scans_svc
from backend.services.core import get_omr_config
from config.settings import get_settings

log = logging.getLogger("worker")
_wake = asyncio.Event()


def wake() -> None:
    _wake.set()


async def _process_one(pool: ThreadPoolExecutor) -> bool:
    sf = session_factory()
    async with sf() as s:
        scan = await scans_svc.claim_next(s)
        if not scan:
            return False
        scan_id = scan.id
        abs_path = str(Path(get_settings().storage_dir) / scan.image_path)
        cfg = await get_omr_config(s)
        n_q = (await s.execute(select(Test.n_questions).where(Test.id == scan.test_id))).scalar_one()
    loop = asyncio.get_running_loop()
    try:
        out, jpg = await loop.run_in_executor(pool, scans_svc.run_omr, abs_path, cfg.to_dict(), n_q)
    except Exception as e:  # noqa
        log.exception("omr failed scan=%s", scan_id)
        async with sf() as s:
            await scans_svc.mark_failed(s, scan_id, f"{type(e).__name__}: {e}")
        return True
    try:
        async with sf() as s:
            sc = await scans_svc.load_scan(s, scan_id)
            await scans_svc.apply_outcome(s, sc, out, jpg, cfg)
            await s.commit()
        log.info("scan done id=%s valid=%s ms=%s", scan_id, out.valid, out.timings.get("total"))
    except Exception as e:  # noqa
        log.exception("apply failed scan=%s", scan_id)
        async with sf() as s:
            await scans_svc.mark_failed(s, scan_id, f"apply: {type(e).__name__}: {e}")
    return True


async def worker_loop(idx: int, pool: ThreadPoolExecutor, stop: asyncio.Event) -> None:
    while not stop.is_set():
        try:
            did = await _process_one(pool)
        except Exception:
            log.exception("worker %s loop error", idx)
            did = False
        if not did:
            try:
                await asyncio.wait_for(_wake.wait(), timeout=1.0)
            except asyncio.TimeoutError:
                pass
            _wake.clear()


async def housekeeping(stop: asyncio.Event) -> None:
    sf = session_factory()
    while not stop.is_set():
        try:
            async with sf() as s:
                n = await scans_svc.requeue_stuck(s)
                if n:
                    log.warning("requeued %s stuck scans", n)
        except Exception:
            log.exception("housekeeping error")
        try:
            await asyncio.wait_for(stop.wait(), timeout=60)
        except asyncio.TimeoutError:
            pass


def start_workers(n: int | None = None):
    """FastAPI lifespan uchun: (tasks, stop_event, pool)."""
    n = n or get_settings().worker_concurrency
    stop = asyncio.Event()
    pool = ThreadPoolExecutor(max_workers=n, thread_name_prefix="omr")
    tasks = [asyncio.create_task(worker_loop(i, pool, stop)) for i in range(n)]
    tasks.append(asyncio.create_task(housekeeping(stop)))
    return tasks, stop, pool


async def _main() -> None:
    from backend.logging_setup import setup_logging
    setup_logging()
    tasks, stop, pool = start_workers()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)
    await stop.wait()
    for t in tasks:
        t.cancel()
    pool.shutdown(wait=False)


if __name__ == "__main__":
    asyncio.run(_main())
