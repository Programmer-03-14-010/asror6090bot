"""Telegram Mini App initData tekshiruvi (rasmiy HMAC-SHA256 usuli). Framework'ga bog'liq emas."""
from __future__ import annotations

import hashlib
import hmac
import json
import time
from typing import Optional
from urllib.parse import parse_qsl, urlencode


class InitDataError(Exception):
    pass


def validate_init_data(init_data: str, bot_token: str, max_age: int = 86400, now: Optional[float] = None) -> dict:
    """To'g'ri bo'lsa {'user': {...}, 'auth_date': int, ...} qaytaradi, aks holda InitDataError."""
    if not init_data or not bot_token:
        raise InitDataError("empty")
    pairs = dict(parse_qsl(init_data, keep_blank_values=True, strict_parsing=False))
    recv_hash = pairs.pop("hash", None)
    if not recv_hash:
        raise InitDataError("no hash")
    check = "\n".join(f"{k}={v}" for k, v in sorted(pairs.items()))
    secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    calc = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(calc, recv_hash):
        raise InitDataError("bad signature")
    try:
        auth_date = int(pairs.get("auth_date", "0"))
    except ValueError:
        raise InitDataError("bad auth_date")
    t = now or time.time()
    if auth_date <= 0 or t - auth_date > max_age or auth_date - t > 300:      # eskirgan yoki "kelajakdagi" imzo
        raise InitDataError("expired")
    out = dict(pairs)
    out["auth_date"] = auth_date
    if "user" in pairs:
        try:
            out["user"] = json.loads(pairs["user"])
        except ValueError:
            raise InitDataError("bad user")
    if not isinstance(out.get("user"), dict) or "id" not in out["user"]:
        raise InitDataError("no user")
    return out


def sign_init_data(user: dict, bot_token: str, auth_date: Optional[int] = None) -> str:
    """Faqat sinov/dev uchun: o'z bot tokeningiz bilan initData yasaydi."""
    data = {"auth_date": str(auth_date or int(time.time())), "query_id": "AAtest", "user": json.dumps(user, separators=(",", ":"))}
    check = "\n".join(f"{k}={v}" for k, v in sorted(data.items()))
    secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    data["hash"] = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    return urlencode(data)
