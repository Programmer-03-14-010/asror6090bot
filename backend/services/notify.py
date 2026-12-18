"""Telegram orqali xabar/fayl yuborish (aiogram Bot)."""
from __future__ import annotations

from pathlib import Path
from typing import Iterable

from config.settings import get_settings


async def send_files(chat_id: int, paths: Iterable[str], caption: str = "") -> int:
    from aiogram import Bot
    from aiogram.types import FSInputFile
    s = get_settings()
    if not s.bot_token:
        raise RuntimeError("BOT_TOKEN sozlanmagan")
    bot = Bot(token=s.bot_token)
    sent = 0
    try:
        for i, p in enumerate(paths):
            if Path(p).exists():
                await bot.send_document(chat_id, FSInputFile(p), caption=caption if i == 0 else None)
                sent += 1
    finally:
        await bot.session.close()
    return sent


async def send_text(chat_id: int, text: str) -> None:
    from aiogram import Bot
    bot = Bot(token=get_settings().bot_token)
    try:
        await bot.send_message(chat_id, text)
    finally:
        await bot.session.close()
