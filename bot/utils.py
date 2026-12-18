"""Bot yordamchilari: HTML ekranlash, xavfsiz yuborish, oddiy throttle."""
from __future__ import annotations

import html
import logging
import time
from typing import Dict

log = logging.getLogger("bot")


def esc(x) -> str:
    """Foydalanuvchi kiritgan har qanday matn HTML parse_mode ga qo'yilishidan oldin ekranlanadi."""
    return html.escape(str(x if x is not None else ""), quote=False)


async def safe_send(bot, chat_id: int, text: str, **kw) -> bool:
    """Xabar yuboradi; foydalanuvchi botni boshlamagan/bloklagan bo'lsa jim o'tadi."""
    try:
        await bot.send_message(chat_id, text, **kw)
        return True
    except Exception as e:  # noqa: BLE001
        log.info("xabar yuborilmadi chat=%s: %s", chat_id, type(e).__name__)
        return False


_last: Dict[str, float] = {}


def throttle(key: str, seconds: float) -> bool:
    """True -- ruxsat. Bir xil kalit uchun `seconds` ichida takroriy chaqiruv rad etiladi."""
    now = time.monotonic()
    if len(_last) > 5000:
        for k in [k for k, v in _last.items() if now - v > 3600]:
            _last.pop(k, None)
    if now - _last.get(key, -1e9) < seconds:
        return False
    _last[key] = now
    return True
