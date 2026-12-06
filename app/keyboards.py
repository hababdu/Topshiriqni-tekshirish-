"""Botdagi yagona tugma: Mini App'ni ochish."""
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo

from .config import Config


def open_app_kb(cfg: Config, text: str = "📚 Mini App'ni ochish") -> InlineKeyboardMarkup | None:
    """Telegram web_app tugmasi faqat HTTPS manzil bilan ishlaydi."""
    if not cfg.webapp_url.startswith("https://"):
        return None
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text=text, web_app=WebAppInfo(url=cfg.webapp_url + "/"))]]
    )
