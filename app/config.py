import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class Config:
    bot_token: str
    admin_ids: frozenset[int]
    group_id: int
    storage_channel_id: int
    timezone: str
    reminder_hour: int
    db_path: str
    database_url: str
    backup_hour: int
    webapp_url: str   # Mini App manzili (https://nom.onrender.com)
    webapp_link: str  # guruhdagi e'londa ko'rsatiladigan t.me havolasi (ixtiyoriy)


def _required(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise RuntimeError(f".env faylida {name} ko'rsatilmagan")
    return value


def load_config() -> Config:
    admin_ids = frozenset(
        int(x) for x in _required("ADMIN_IDS").split(",") if x.strip()
    )
    # Render o'zi RENDER_EXTERNAL_URL ni beradi (https://nom.onrender.com)
    webapp_url = (os.getenv("WEBAPP_URL") or os.getenv("RENDER_EXTERNAL_URL") or "").strip().rstrip("/")
    return Config(
        bot_token=_required("BOT_TOKEN"),
        admin_ids=admin_ids,
        group_id=int(_required("GROUP_ID")),
        storage_channel_id=int(_required("STORAGE_CHANNEL_ID")),
        timezone=os.getenv("TIMEZONE", "Asia/Tashkent"),
        reminder_hour=int(os.getenv("REMINDER_HOUR", "18")),
        db_path=os.getenv("DB_PATH", "data/bot.db"),
        database_url=os.getenv("DATABASE_URL", "").strip(),
        backup_hour=int(os.getenv("BACKUP_HOUR", "2")),
        webapp_url=webapp_url,
        webapp_link=os.getenv("WEBAPP_LINK", "").strip(),
    )
