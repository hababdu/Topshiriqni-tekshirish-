import asyncio
import logging
import os

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.types import BotCommand, BotCommandScopeChat, BotCommandScopeDefault, MenuButtonWebApp, WebAppInfo
from aiogram.fsm.storage.memory import MemoryStorage
from aiohttp import web

from .config import load_config
from .db import DB
from .handlers import group, start
from .roster import sync_roster
from .scheduler import setup_scheduler
from .web import create_app

log = logging.getLogger(__name__)


async def start_web(bot: Bot, db: DB, cfg) -> web.AppRunner:
    """Mini App serveri (statik sahifa + API). Render PORT beradi; lokalda 8080."""
    runner = web.AppRunner(create_app(bot, db, cfg), access_log=None)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", int(os.getenv("PORT", "8080"))).start()
    return runner


async def setup_commands(bot: Bot, cfg) -> None:
    """Telegram «Menyu» tugmasi Mini App'ni ochadi; eski admin buyruqlari o'chiriladi."""
    await bot.set_my_commands([BotCommand(command="start", description="Boshlash / Mini App")], BotCommandScopeDefault())
    for admin_id in cfg.admin_ids:
        try:  # avvalgi versiyada adminlarga alohida buyruqlar ro'yxati o'rnatilgan edi
            await bot.delete_my_commands(BotCommandScopeChat(chat_id=admin_id))
        except Exception as e:  # admin hali botga /start bosmagan bo'lishi mumkin
            log.warning("Admin buyruqlari tozalanmadi (%s): %s", admin_id, e)
    if cfg.webapp_url.startswith("https://"):
        try:
            await bot.set_chat_menu_button(
                menu_button=MenuButtonWebApp(text="📚 Ochish", web_app=WebAppInfo(url=cfg.webapp_url + "/"))
            )
        except Exception as e:
            log.warning("Menyu tugmasi o'rnatilmadi: %s", e)
    else:
        log.error("WEBAPP_URL / RENDER_EXTERNAL_URL yo'q yoki https emas — Mini App tugmalari ishlamaydi!")


async def check_access(bot: Bot, cfg) -> None:
    """Ishga tushganda guruh va kanalga kirish huquqini tekshirib, logga yozadi."""
    clog = logging.getLogger("check")
    me = await bot.me()
    for name, chat_id in (("GROUP_ID", cfg.group_id), ("STORAGE_CHANNEL_ID", cfg.storage_channel_id)):
        try:
            chat = await bot.get_chat(chat_id)
            member = await bot.get_chat_member(chat_id, me.id)
            clog.info("%s OK: «%s», bot holati: %s", name, chat.title, member.status)
            if name == "STORAGE_CHANNEL_ID" and member.status != "administrator":
                clog.error("%s: bot kanalda administrator EMAS — xabar yubora olmaydi!", name)
        except Exception as e:
            clog.error("%s=%s ga kirib bo'lmadi: %s", name, chat_id, e)


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    cfg = load_config()
    db = DB(cfg.db_path, cfg.admin_ids, cfg.database_url)
    await db.init()

    bot = Bot(cfg.bot_token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = Dispatcher(storage=MemoryStorage())
    dp["db"] = db
    dp["cfg"] = cfg
    # Guruh router birinchi (a'zolarni kuzatadi); shaxsiy xabarlar uchun — faqat Mini App tugmasi
    dp.include_router(group.router)
    dp.include_router(start.router)

    scheduler = setup_scheduler(bot, db, cfg)
    scheduler.start()

    await check_access(bot, cfg)
    await setup_commands(bot, cfg)
    runner = await start_web(bot, db, cfg)
    await bot.delete_webhook(drop_pending_updates=True)
    sync_task = asyncio.create_task(sync_roster(bot, db, cfg))  # ketganlarni ro'yxatdan chiqarish
    # chat_member yangilanishlari avtomatik so'raladi (group.router da handler bor)
    try:
        await dp.start_polling(bot)
        await sync_task
    finally:
        await runner.cleanup()
        await db.close()


if __name__ == "__main__":
    asyncio.run(main())
