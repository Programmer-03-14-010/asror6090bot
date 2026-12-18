from aiogram.types import (InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton, KeyboardButtonRequestUsers,
                           ReplyKeyboardMarkup, WebAppInfo)

from config.settings import get_settings

NAME_PLACEHOLDER = "Abdullaxo'ja Bahodirov"

CANCEL = "❌ Bekor qilish"
MENU = [
    ["➕ Test yaratish", "🗂 Testlar tarixi"],
    ["🏁 Testni yakunlash", "📊 Natijalar"],
    ["➕ O'quvchi qo'shish", "👥 O'quvchilar"],
    ["📗 Excel yuklab olish", "📕 PDF yuklab olish"],
    ["🔍 Skanlarni tekshirish", "📈 Statistika"],
    ["👮 Adminlar", "ℹ️ Yordam"],
]
MENU_TEXTS = frozenset(t for row in MENU for t in row) | {CANCEL}


def webapp_ok() -> bool:
    return get_settings().webapp_url.lower().startswith("https://")


def webapp_url(path: str = "") -> str:
    base = get_settings().webapp_url.rstrip("/")
    return f"{base}/{('#' + path) if path else ''}"


def open_app(path: str = "", text: str = "📱 Ilovani ochish"):
    """Telegram faqat HTTPS manzilli Mini App tugmasini qabul qiladi; aks holda tugma ko'rsatilmaydi."""
    if not webapp_ok():
        return None
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=text, web_app=WebAppInfo(url=webapp_url(path)))]])


def admin_menu() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text=t) for t in row] for row in MENU], resize_keyboard=True)


def cancel_inline() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=CANCEL, callback_data="cancel")]])


def pick_user_kb() -> ReplyKeyboardMarkup:
    """Telegram'dan foydalanuvchini tanlash tugmasi (aniq ID qaytaradi) yoki ID ni qo'lda yozish."""
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="👤 Telegramdan tanlash",
                                  request_users=KeyboardButtonRequestUsers(request_id=1, user_is_bot=False, max_quantity=1))],
                  [KeyboardButton(text=CANCEL)]],
        resize_keyboard=True, one_time_keyboard=True, input_field_placeholder="yoki Telegram ID raqamini yozing")


def tests_inline(tests, prefix: str) -> InlineKeyboardMarkup:
    rows = [[InlineKeyboardButton(text=f"#{t.code} · {t.name or 'nomsiz'} · {t.status}"[:60], callback_data=f"{prefix}:{t.id}")]
            for t in tests]
    return InlineKeyboardMarkup(inline_keyboard=rows or [[InlineKeyboardButton(text="Testlar yo'q", callback_data="noop")]])
