"""Shaxsiy xabardagi bot: faqat Mini App'ni ochadi (hamma ish Mini App ichida)."""
from aiogram import Bot, F, Router
from aiogram.filters import CommandStart
from aiogram.types import Message

from ..config import Config
from ..db import DB
from ..keyboards import open_app_kb
from ..roster import in_group
from ..texts import esc, title

router = Router()
router.message.filter(F.chat.type == "private")

NO_URL = (
    "⚠️ Mini App manzili sozlanmagan. Render'da <code>WEBAPP_URL</code> (yoki <code>RENDER_EXTERNAL_URL</code>) "
    "ni https://… ko'rinishida kiriting."
)


@router.message(CommandStart())
async def start(m: Message, db: DB, cfg: Config, bot: Bot):
    uid = m.from_user.id
    kb = open_app_kb(cfg)
    if uid in cfg.admin_ids:
        await m.answer(
            f"{title('👨‍🏫', 'Admin paneli')}\n"
            "Vazifa qo'shish, tekshirish, hisobot, Excel va zaxira — hammasi Mini App ichida 👇"
            + ("" if kb else f"\n\n{NO_URL}"),
            reply_markup=kb,
        )
        return
    if not await in_group(bot, cfg.group_id, uid):
        await db.mark_left(uid)
        await m.answer(
            f"{title('🔒', 'Kirish yopiq')}\n"
            "Bu bot faqat guruh o'quvchilari uchun.\n"
            "Avval o'quv guruhiga qo'shiling, keyin /start ni qayta bosing."
        )
        return
    existing = await db.get_student(uid)
    student = await db.register_started(uid, m.from_user.full_name, m.from_user.username)
    head = (
        title("👋", "Xush kelibsiz!")
        if existing and existing["started"]
        else title("✅", "Roʻyxatdan oʻtdingiz")
    )
    await m.answer(
        f"{head}\n<b>{esc(student['full_name'])}</b>, vazifalarni topshirish va natijalaringizni "
        "ko'rish uchun Mini App'ni oching 👇\n\n"
        "Bot sizga eslatma va baho haqidagi xabarlarni shu yerga yuboradi."
        + ("" if kb else f"\n\n{NO_URL}"),
        reply_markup=kb,
    )


@router.message()
async def anything(m: Message, cfg: Config):
    """Eski odat bo'yicha fayl yoki matn yuborilsa — Mini App'ga yo'naltiramiz."""
    await m.answer(
        "📱 Endi vazifa topshirish va tekshirish <b>Mini App</b> orqali amalga oshiriladi.\n"
        "Pastdagi tugmani bosing 👇",
        reply_markup=open_app_kb(cfg),
    )
