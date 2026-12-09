"""Telegram Mini App uchun HTTP server: statik sahifa + JSON API.

Hamma /api/* so'rovlar `X-Telegram-Init-Data` sarlavhasi bilan keladi va imzosi tekshiriladi
(app/webauth.py). Admin yoki o'quvchi ekanligi Telegram ID bo'yicha aniqlanadi.
"""
import io
import json
import logging
import mimetypes
import secrets
import time
from datetime import date, timedelta
from pathlib import Path

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError
from aiogram.types import BufferedInputFile, InlineKeyboardButton, InlineKeyboardMarkup
from aiohttp import web

from . import channel
from .backup import parse_backup, send_backup
from .config import Config
from .db import DB
from .export import PERIODS, build_stats_xlsx
from .keyboards import open_app_kb
from .reports import build_report, collect, send_report, to_json
from .roster import in_group
from .texts import bar, esc, kv, quote, score_badge, title
from .timeutil import today, week_range, week_start
from .webauth import validate_init_data

log = logging.getLogger(__name__)
STATIC = Path(__file__).parent / "static"

MB = 1024 * 1024
MAX_FILE = 50 * MB    # Telegram Bot API yuklash chegarasi
MAX_TOTAL = 60 * MB   # bitta so'rovdagi jami hajm (server xotirasi uchun)
MAX_FILES = 10
MAX_QUEUE = 12        # kanal navbati shundan uzun bo'lsa, yangi topshirishlar kutadi

ADMIN_PREFIXES = ("/api/admin/", "/api/file/")
STUDENT_PATHS = {"/api/tasks", "/api/submit", "/api/stats", "/api/write-access"}
SHARED_PATHS = {"/api/leaderboard"}  # o'quvchi (guruh a'zosi) ham, admin ham ko'radi
PHOTO_TYPES = {"image/jpeg", "image/png", "image/webp"}
# Faqat shu turlar brauzerda ko'rsatiladi; qolgani (HTML, SVG va h.k.) har doim yuklab olinadigan fayl.
SAFE_INLINE = {
    "image/jpeg", "image/png", "image/webp", "image/gif",
    "video/mp4", "video/quicktime", "video/webm",
    "audio/mpeg", "audio/ogg", "audio/mp4", "audio/x-m4a", "audio/wav", "audio/webm",
}
KIND_TYPES = {"photo": "image/jpeg", "video": "video/mp4", "video_note": "video/mp4", "voice": "audio/ogg", "audio": "audio/mpeg"}


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, **extra):
        super().__init__(message)
        self.status, self.code, self.message, self.extra = status, code, message, extra


def ok(data=None) -> web.Response:
    return web.json_response(data if data is not None else {"ok": True}, dumps=lambda o: json.dumps(o, ensure_ascii=False, default=str))


class Ctx:
    def __init__(self, bot: Bot, db: DB, cfg: Config):
        self.bot, self.db, self.cfg = bot, db, cfg
        self.member_ok: dict[int, float] = {}
        self.restore: dict[int, tuple[str, dict, float]] = {}
        self._username: str | None = None

    async def username(self) -> str:
        if not self._username:
            self._username = (await self.bot.me()).username
        return self._username

    async def student_access(self, user: dict, fresh: bool) -> dict:
        """O'quvchi guruh a'zosi ekanini tekshiradi (10 daqiqa keshlanadi) va qatorini qaytaradi."""
        uid = user["id"]
        now = time.time()
        seen = self.member_ok.get(uid)
        if fresh or seen is None or now - seen > 600:
            if not await in_group(self.bot, self.cfg.group_id, uid):
                self.member_ok.pop(uid, None)
                await self.db.mark_left(uid)
                raise ApiError(403, "not_in_group", "Bu ilova faqat guruh o'quvchilari uchun. Avval o'quv guruhiga qo'shiling.")
            self.member_ok[uid] = now
            if fresh:
                name = " ".join(x for x in (user.get("first_name"), user.get("last_name")) if x) or str(uid)
                if user.get("allows_write_to_pm"):
                    await self.db.register_started(uid, name, user.get("username"))
                else:
                    await self.db.upsert_member(uid, name, user.get("username"))
        s = await self.db.get_student(uid)
        if not s or not s["in_group"]:
            raise ApiError(403, "not_in_group", "Bu ilova faqat guruh o'quvchilari uchun.")
        return s

    async def alert_admins(self, text: str) -> None:
        for admin_id in self.cfg.admin_ids:
            try:
                await self.bot.send_message(admin_id, text)
            except TelegramAPIError:
                pass

    async def notify(self, user_id: int, text: str, button: str = "📚 Mini App'ni ochish") -> bool:
        try:
            await self.bot.send_message(user_id, text, reply_markup=open_app_kb(self.cfg, button))
            return True
        except TelegramAPIError:
            return False


@web.middleware
async def guard(request: web.Request, handler):
    path = request.path
    if not path.startswith("/api/"):
        resp = await handler(request)
        resp.headers.setdefault("Cache-Control", "no-cache")
        return resp
    ctx: Ctx = request.app["ctx"]
    try:
        user = validate_init_data(request.headers.get("X-Telegram-Init-Data", ""), ctx.cfg.bot_token)
        if not user:
            raise ApiError(401, "unauthorized", "Mini App'ni Telegram ichida oching")
        uid = user["id"]
        is_admin = uid in ctx.cfg.admin_ids
        request["user"], request["uid"], request["admin"] = user, uid, is_admin
        if path.startswith(ADMIN_PREFIXES) and not is_admin:
            raise ApiError(403, "forbidden", "Bu bo'lim faqat o'qituvchilar uchun")
        if path in STUDENT_PATHS and is_admin:
            raise ApiError(403, "forbidden", "Bu bo'lim faqat o'quvchilar uchun")
        if not is_admin and (path in STUDENT_PATHS or path in SHARED_PATHS or path == "/api/me"):
            request["student"] = await ctx.student_access(user, fresh=(path == "/api/me"))
        return await handler(request)
    except ApiError as e:
        return web.json_response({"error": e.code, "message": e.message, **e.extra}, status=e.status)
    except web.HTTPException:
        raise
    except Exception:
        log.exception("API xatosi: %s", path)
        return web.json_response({"error": "server", "message": "Server xatosi, birozdan keyin qayta urinib ko'ring"}, status=500)


async def read_json(request: web.Request) -> dict:
    try:
        data = await request.json()
    except ValueError:
        raise ApiError(400, "bad_request", "So'rov noto'g'ri")
    if not isinstance(data, dict):
        raise ApiError(400, "bad_request", "So'rov noto'g'ri")
    return data


def to_int(value, default: int | None = None) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        if default is not None:
            return default
        raise ApiError(400, "bad_request", "So'rov noto'g'ri")


# ======================= umumiy =======================
async def h_index(request: web.Request) -> web.StreamResponse:
    return web.FileResponse(STATIC / "index.html")


async def h_health(request: web.Request) -> web.Response:
    return web.Response(text="ok")


async def h_me(request: web.Request) -> web.Response:
    ctx: Ctx = request.app["ctx"]
    user = request["user"]
    start, end = week_range(today(ctx.cfg.timezone), 0)
    last = date.fromisoformat(end) - timedelta(days=1)
    if request["admin"]:
        role, can = "admin", True
        name = " ".join(x for x in (user.get("first_name"), user.get("last_name")) if x) or "O'qituvchi"
    else:
        s = request["student"]
        role, can, name = "student", bool(s["started"]), s["full_name"]
    return ok({
        "id": request["uid"], "name": name, "role": role, "can_message": can,
        "week": f"{date.fromisoformat(start):%d.%m} – {last:%d.%m}",
        "max_file_mb": MAX_FILE // MB, "max_files": MAX_FILES,
        "bot": await ctx.username(),
    })


async def h_write_access(request: web.Request) -> web.Response:
    """O'quvchi Mini App ichida «xabar yuborishga ruxsat» bergach, bot unga yozishi mumkinligini tekshiramiz."""
    ctx: Ctx = request.app["ctx"]
    s = request["student"]
    try:
        await ctx.bot.send_chat_action(request["uid"], "typing")
    except TelegramAPIError:
        return ok({"can_message": False})
    await ctx.db.register_started(s["user_id"], s["full_name"], s["username"])
    return ok({"can_message": True})


# ======================= o'quvchi =======================
async def _student_tasks(db: DB, uid: int, ws: str) -> tuple[list[dict], dict[int, str | None]]:
    """Shu haftaning vazifalari + qaytarilgan (qayta topshirilishi kerak) eski vazifalar."""
    base = await db.tasks_for_week(ws)
    ret = await db.returned_tasks(uid)
    base_ids = {t["id"] for t in base}
    extra = await db.tasks_by_ids([i for i in ret if i not in base_ids])
    return extra + base, ret


async def h_tasks(request: web.Request) -> web.Response:
    ctx: Ctx = request.app["ctx"]
    uid = request["uid"]
    ws = week_start(today(ctx.cfg.timezone)).isoformat()
    tasks, ret = await _student_tasks(ctx.db, uid, ws)
    mine = (await ctx.db.week_submissions(ws)).get(uid, {})
    comments = await ctx.db.comments_map(uid, [t["id"] for t in tasks])
    out = []
    for t in tasks:
        if t["id"] in mine:
            status, score = "submitted", mine[t["id"]]
        elif t["id"] in ret:
            status, score = "returned", None
        else:
            status, score = "missing", None
        out.append({
            "id": t["id"], "title": t["title"], "description": t["description"], "status": status,
            "score": round(score, 1) if score is not None else None,
            "graded": score is not None,
            "note": ret.get(t["id"]) if status == "returned" else None,
            "comment": comments.get(t["id"]) if status == "submitted" else None,
        })
    return ok({"tasks": out})


async def h_stats(request: web.Request) -> web.Response:
    ctx: Ctx = request.app["ctx"]
    uid = request["uid"]
    d = today(ctx.cfg.timezone)
    summary = await ctx.db.student_summary(uid)
    start, end = week_range(d, 0)
    rows = await ctx.db.week_stats(start, end)
    rank = next((i + 1 for i, r in enumerate(rows) if r["user_id"] == uid), None)
    week_row = next((r for r in rows if r["user_id"] == uid), None)
    series = await ctx.db.student_weekly_series(uid, d, 8)
    avg = summary["avg_score"]
    return ok({
        "summary": {"total": summary["total"], "graded": summary["graded"], "avg": round(avg, 1) if avg is not None else None},
        "week": {"total": week_row["total"], "points": week_row["points"], "rank": rank, "of": len(rows)} if week_row else None,
        "series": [{"label": label, "value": round(v, 1)} for label, v in series],
    })


def _board_range(period: str, d: date) -> tuple[str, str, str]:
    if period == "m":
        first = d.replace(day=1)
        nxt = (first + timedelta(days=32)).replace(day=1)
        return first.isoformat(), nxt.isoformat(), f"{first:%m.%Y}"
    if period == "all":
        return "0001-01-01", "9999-12-31", "Barcha vaqt"
    start, end = week_range(d, 0)
    return start, end, f"{date.fromisoformat(start):%d.%m} – {date.fromisoformat(end) - timedelta(days=1):%d.%m}"


async def h_leaderboard(request: web.Request) -> web.Response:
    ctx: Ctx = request.app["ctx"]
    period = request.query.get("period", "w")
    period = period if period in ("w", "m", "all") else "w"
    start, end, label = _board_range(period, today(ctx.cfg.timezone))
    rows = await ctx.db.leaderboard(start, end)
    me = request["uid"]
    top = [
        {"rank": r["rank"], "name": r["full_name"], "points": r["points"], "tasks": r["total"],
         "avg": round(r["avg_score"], 1) if r["avg_score"] is not None else None, "me": r["user_id"] == me}
        for r in rows[:20]
    ]
    mine = next(({"rank": r["rank"], "name": r["full_name"], "points": r["points"], "tasks": r["total"],
                  "avg": round(r["avg_score"], 1) if r["avg_score"] is not None else None, "me": True}
                 for r in rows if r["user_id"] == me), None)
    return ok({"period": period, "label": label, "total": len(rows), "top": top,
               "mine": mine if mine and not any(t["me"] for t in top) else None})


def _fid(m, kind_attr: str):
    obj = getattr(m, kind_attr, None)
    return obj.file_id if obj else None


async def _store_file(ctx: Ctx, filename: str, ctype: str, data: bytes, caption: str) -> tuple[str, str, int]:
    """Faylni yopiq saqlash kanaliga yuboradi. Qaytaradi: (tur, file_id, kanaldagi xabar id)."""
    bot, chat = ctx.bot, ctx.cfg.storage_channel_id
    ctype = (ctype or "").split(";")[0].strip().lower()
    name = (filename or "fayl")[:100]

    def inp() -> BufferedInputFile:
        return BufferedInputFile(data, filename=name)

    if ctype in PHOTO_TYPES and len(data) <= 10 * MB:
        m = await channel.call(lambda: bot.send_photo(chat, inp(), caption=caption))
        return "photo", m.photo[-1].file_id, m.message_id
    if ctype.startswith("video/"):
        m = await channel.call(lambda: bot.send_video(chat, inp(), caption=caption, supports_streaming=True))
        if m.video:
            return "video", m.video.file_id, m.message_id
        fid = _fid(m, "animation") or _fid(m, "document")
        if fid:
            return "document", fid, m.message_id
    elif ctype.startswith("audio/"):
        m = await channel.call(lambda: bot.send_audio(chat, inp(), caption=caption))
        if m.audio:
            return "audio", m.audio.file_id, m.message_id
        fid = _fid(m, "document")
        if fid:
            return "document", fid, m.message_id
    m = await channel.call(lambda: bot.send_document(chat, inp(), caption=caption))
    return "document", m.document.file_id, m.message_id


async def h_submit(request: web.Request) -> web.Response:
    ctx: Ctx = request.app["ctx"]
    uid, student = request["uid"], request["student"]
    if channel.waiting() >= MAX_QUEUE:
        raise ApiError(503, "busy", "Hozir ishlar ko'p yuborilyapti. Bir daqiqadan keyin qayta urinib ko'ring.")

    task_id, text, files, total = None, "", [], 0
    if not request.content_type.startswith("multipart/"):
        raise ApiError(400, "bad_request", "So'rov noto'g'ri")
    reader = await request.multipart()
    async for part in reader:
        if part.name == "task_id":
            task_id = to_int((await part.text()).strip())
        elif part.name == "text":
            text = (await part.text()).strip()[:3000]
        elif part.name == "files" and part.filename:
            if len(files) >= MAX_FILES:
                raise ApiError(400, "too_many", f"Bir martada {MAX_FILES} tagacha fayl yuborish mumkin")
            buf = bytearray()
            while True:
                chunk = await part.read_chunk(MB)
                if not chunk:
                    break
                buf.extend(chunk)
                total += len(chunk)
                if len(buf) > MAX_FILE:
                    raise ApiError(413, "too_big", f"«{part.filename}» {MAX_FILE // MB} MB dan katta. Katta videoni Google Drive / YouTube havolasi qilib matnda yuboring.")
                if total > MAX_TOTAL:
                    raise ApiError(413, "too_big", f"Fayllar jami {MAX_TOTAL // MB} MB dan oshmasligi kerak. Qolganini alohida yuboring.")
            if buf:
                files.append((part.filename, part.headers.get("Content-Type", ""), bytes(buf)))

    if task_id is None:
        raise ApiError(400, "bad_request", "Vazifa tanlanmagan")
    if not text and not files:
        raise ApiError(400, "empty", "Fayl tanlang yoki matn yozing")
    ws = week_start(today(ctx.cfg.timezone)).isoformat()
    tasks, _ = await _student_tasks(ctx.db, uid, ws)
    task = next((t for t in tasks if t["id"] == task_id), None)
    if not task:
        raise ApiError(404, "no_task", "Vazifa topilmadi yoki uni topshirish vaqti o'tgan")

    day = today(ctx.cfg.timezone)
    caption = (
        f"📥 <b>{esc(student['full_name'][:80])}</b>\n"
        f"📝 {esc(task['title'][:120])}\n"
        f"🗓 <code>{day.isoformat()}</code>"
    )
    saved = 0
    try:
        for fname, ctype, data in files:
            kind, file_id, msg_id = await _store_file(ctx, fname, ctype, data, caption)
            await ctx.db.add_submission(uid, task_id, kind, None, file_id, msg_id, day.isoformat())
            saved += 1
        if text:
            m = await channel.call(lambda: ctx.bot.send_message(ctx.cfg.storage_channel_id, f"{caption}\n\n{esc(text)}"))
            await ctx.db.add_submission(uid, task_id, "text", text, None, m.message_id, day.isoformat())
            saved += 1
    except TelegramAPIError as e:
        log.error("Kanalga saqlab bo'lmadi (STORAGE_CHANNEL_ID=%s): %s", ctx.cfg.storage_channel_id, e)
        await ctx.alert_admins(
            f"{title('⚠️', 'Ishni kanalga saqlab bo‘lmadi')}\n"
            f"{kv('❓', 'Sabab', e, code=True)}\n\n"
            "Tekshiring: <code>STORAGE_CHANNEL_ID</code> to'g'rimi (<code>-100</code> bilan boshlanadi) "
            "va bot kanalda administratormi?"
        )
        raise ApiError(502, "storage", "Saqlashda xatolik. O'qituvchiga xabar yuborildi, birozdan keyin qayta urinib ko'ring.", saved=saved)
    return ok({"saved": saved})


# ======================= admin: fayllarni ko'rish =======================
async def h_file(request: web.Request) -> web.Response:
    ctx: Ctx = request.app["ctx"]
    sub = await ctx.db.get_submission(to_int(request.match_info["sub_id"]))
    if not sub or not sub["file_id"]:
        raise ApiError(404, "no_file", "Fayl topilmadi")
    try:
        f = await ctx.bot.get_file(sub["file_id"])
        buf = io.BytesIO()
        await ctx.bot.download_file(f.file_path, destination=buf)
    except TelegramAPIError as e:
        if "too big" in str(e).lower():
            raise ApiError(413, "too_big", "Fayl 20 MB dan katta — «Botga yuborish» tugmasidan foydalaning")
        raise ApiError(502, "telegram", "Faylni Telegramdan olib bo'lmadi")
    ctype = KIND_TYPES.get(sub["kind"]) or mimetypes.guess_type(f.file_path or "")[0] or "application/octet-stream"
    headers = {
        "Cache-Control": "private, max-age=3600",
        "X-Content-Type-Options": "nosniff",
        # Foydalanuvchi yuborgan fayl hech qachon skript ishga tushira olmasin
        "Content-Security-Policy": "sandbox; default-src 'none'",
    }
    if ctype not in SAFE_INLINE:
        ctype = "application/octet-stream"
        headers["Content-Disposition"] = 'attachment; filename="fayl"'
    return web.Response(body=buf.getvalue(), content_type=ctype, headers=headers)


async def h_send_file(request: web.Request) -> web.Response:
    """Katta/ko'rsatib bo'lmaydigan faylni adminning bot bilan suhbatiga nusxalaydi."""
    ctx: Ctx = request.app["ctx"]
    data = await read_json(request)
    sub = await ctx.db.get_submission(to_int(data.get("sub_id")))
    if not sub:
        raise ApiError(404, "no_file", "Ish topilmadi")
    try:
        await ctx.bot.copy_message(request["uid"], ctx.cfg.storage_channel_id, sub["storage_msg_id"])
    except TelegramAPIError:
        raise ApiError(502, "telegram", "Faylni yuborib bo'lmadi. Botga /start bosganingizni tekshiring.")
    return ok()


# ======================= admin: tekshirish =======================
STATE_KEY = {"pending": "p", "graded": "g", "returned": "r"}


async def h_review(request: web.Request) -> web.Response:
    ctx: Ctx = request.app["ctx"]
    tasks = await ctx.db.recent_tasks(40)
    states = await ctx.db.task_states([t["id"] for t in tasks])
    out = []
    for t in tasks:
        c = {"p": 0, "g": 0, "r": 0}
        for u in states.get(t["id"], {}).values():
            c[STATE_KEY[u["state"]]] += 1
        out.append({"id": t["id"], "title": t["title"], "week_start": t["week_start"], **c})
    return ok({"tasks": out})


async def h_task_panel(request: web.Request) -> web.Response:
    ctx: Ctx = request.app["ctx"]
    task_id = to_int(request.match_info["task_id"])
    task = await ctx.db.get_task(task_id)
    if not task:
        raise ApiError(404, "no_task", "Vazifa topilmadi")
    states = (await ctx.db.task_states([task_id])).get(task_id, {})
    roster = await ctx.db.all_students()

    def pick(state: str) -> list[dict]:
        rows = [{"name": u["name"], "avg": round(u["avg"], 1) if u["avg"] is not None else None}
                for u in states.values() if u["state"] == state]
        return sorted(rows, key=lambda r: r["name"].lower())

    return ok({
        "task": {"id": task["id"], "title": task["title"], "description": task["description"]},
        "pending": pick("pending"), "graded": pick("graded"), "returned": pick("returned"),
        "missing": sorted((r["full_name"] for r in roster if r["user_id"] not in states), key=str.lower),
    })


async def h_next(request: web.Request) -> web.Response:
    ctx: Ctx = request.app["ctx"]
    scope = to_int(request.query.get("task"), 0)
    after = to_int(request.query.get("after"), 0)
    graded = request.query.get("mode") == "g"
    sub = await ctx.db.next_pending(scope, after, graded)
    if not sub:
        left = 0 if graded else await ctx.db.pending_groups(scope)
        return ok({"done": True, "skipped": left if after else 0})
    group = await ctx.db.pending_group(sub["user_id"], sub["task_id"], graded=graded)
    left = None if graded else max(await ctx.db.pending_groups(scope) - 1, 0)
    return ok({
        "done": False, "student": sub["full_name"], "task_title": sub["task_title"], "date": sub["submit_date"],
        "first": group[0]["id"], "last": group[-1]["id"],
        "current": group[0]["score"] if graded else None, "left": left,
        "files": [{"id": f["id"], "kind": f["kind"], "text": f["text"], "has_file": bool(f["file_id"])} for f in group],
    })


async def _review_group(ctx: Ctx, data: dict):
    first, last = to_int(data.get("first")), to_int(data.get("last"))
    graded = data.get("mode") == "g"
    sub = await ctx.db.get_submission(first)
    group = await ctx.db.pending_group(sub["user_id"], sub["task_id"], last, graded=graded) if sub else []
    if not group:
        raise ApiError(409, "reviewed", "Bu ish allaqachon ko'rib chiqilgan")
    return sub, group, graded


async def h_grade(request: web.Request) -> web.Response:
    ctx: Ctx = request.app["ctx"]
    data = await read_json(request)
    score = data.get("score")
    if isinstance(score, bool) or not isinstance(score, int) or not 0 <= score <= 10:
        raise ApiError(400, "bad_score", "Baho 0 dan 10 gacha butun son bo'lishi kerak")
    comment = str(data.get("comment") or "").strip()[:500] or None
    sub, group, graded = await _review_group(ctx, data)
    await ctx.db.grade_many([f["id"] for f in group], score, comment)
    text = (
        f"{title('✅', 'Baho yangilandi' if graded else 'Ishingiz baholandi')}\n"
        f"{kv('📌', 'Vazifa', sub['task_title'])}\n"
        f"⭐️ <b>Ball:</b> {score_badge(score)}\n{bar(score)}"
    )
    if comment:
        text += f"\n{kv('💬', 'Izoh', comment)}"
    notified = await ctx.notify(sub["user_id"], text, "📊 Natijamni ko'rish")
    return ok({"after": group[-1]["id"], "notified": notified})


async def h_return(request: web.Request) -> web.Response:
    ctx: Ctx = request.app["ctx"]
    data = await read_json(request)
    note = (data.get("note") or "").strip()[:500] or None
    sub, group, _ = await _review_group(ctx, data)
    await ctx.db.return_many([f["id"] for f in group], note)
    text = f"{title('🔁', 'Ishingiz qaytarildi')}\n{kv('📌', 'Vazifa', sub['task_title'])}\n"
    if note:
        text += f"{kv('💬', 'Sabab', note)}\n"
    text += "\nVazifani qayta bajarib topshiring 👇"
    notified = await ctx.notify(sub["user_id"], text, "📤 Qayta topshirish")
    return ok({"after": group[-1]["id"], "notified": notified})


# ======================= admin: vazifa, o'quvchilar, hisobot =======================
async def h_new_task(request: web.Request) -> web.Response:
    ctx: Ctx = request.app["ctx"]
    data = await read_json(request)
    name = (data.get("title") or "").strip()[:120]
    desc = (data.get("description") or "").strip()[:2000] or None
    if not name:
        raise ApiError(400, "bad_request", "Vazifa nomini yozing")
    ws = week_start(today(ctx.cfg.timezone)).isoformat()
    task_id = await ctx.db.add_task(name, desc, ws)
    link = ctx.cfg.webapp_link or f"https://t.me/{await ctx.username()}?startapp"
    text = title("📌", f"Yangi vazifa: {name}")
    if desc:
        text += "\n" + quote(desc)
    announced = True
    try:
        await ctx.bot.send_message(
            ctx.cfg.group_id, text,
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="📤 Topshirish", url=link)]]),
        )
    except TelegramAPIError:
        announced = False
    return ok({"id": task_id, "announced": announced})


async def board_data(ctx: Ctx, task_id: int, status: str) -> dict:
    ws = week_start(today(ctx.cfg.timezone)).isoformat()
    tasks = await ctx.db.tasks_for_week(ws)
    roster = await ctx.db.all_students()
    ids = [t["id"] for t in tasks]
    if task_id not in ids:
        task_id = 0
    if status not in ("a", "g", "r"):
        status = "a"
    subs = await ctx.db.week_submissions(ws)
    ret = await ctx.db.returned_map(ids)
    rows, n_ok = [], 0
    for s in roster:
        done = subs.get(s["user_id"], {})
        rset = ret.get(s["user_id"], set())
        if not ids:
            is_ok, mark = False, "none"
        else:
            is_ok = (task_id in done) if task_id else all(i in done for i in ids)
            if is_ok:
                mark = "ok"
            elif (task_id in rset) if task_id else bool(rset & set(ids)):
                mark = "ret"
            else:
                mark = "miss"
        n_ok += is_ok
        if status == "g" and not is_ok or status == "r" and is_ok:
            continue
        score = done.get(task_id) if task_id and is_ok else None
        rows.append({
            "name": s["full_name"], "started": bool(s["started"]), "mark": mark,
            "graded": score is not None, "score": round(score, 1) if score is not None else None,
            "marks": ["ok" if i in done else "ret" if i in rset else "miss" for i in ids] if not task_id and len(ids) > 1 else None,
        })
    return {
        "tasks": [{"id": t["id"], "title": t["title"]} for t in tasks], "task_id": task_id, "status": status,
        "total": len(roster), "n_ok": n_ok, "n_bad": len(roster) - n_ok if ids else 0, "rows": rows,
    }


async def h_students(request: web.Request) -> web.Response:
    ctx: Ctx = request.app["ctx"]
    return ok(await board_data(ctx, to_int(request.query.get("task"), 0), request.query.get("status", "a")))


async def h_report(request: web.Request) -> web.Response:
    ctx: Ctx = request.app["ctx"]
    offset = min(max(to_int(request.query.get("offset"), 0), 0), 52)
    return ok(to_json(await collect(ctx.db, ctx.cfg, offset)))


async def h_report_send(request: web.Request) -> web.Response:
    ctx: Ctx = request.app["ctx"]
    data = await read_json(request)
    offset = min(max(to_int(data.get("offset"), 0), 0), 52)
    texts, charts = await build_report(ctx.db, ctx.cfg, offset)
    try:
        await send_report(ctx.bot, ctx.cfg.group_id, texts, charts)
    except TelegramAPIError:
        raise ApiError(502, "telegram", "Guruhga yuborib bo'lmadi (bot guruhda bormi?)")
    return ok()


async def h_excel(request: web.Request) -> web.Response:
    ctx: Ctx = request.app["ctx"]
    data = await read_json(request)
    period = data.get("period")
    if period not in PERIODS:
        raise ApiError(400, "bad_request", "Davr noto'g'ri")
    content, name = await build_stats_xlsx(ctx.db, ctx.cfg, period)
    try:
        await ctx.bot.send_document(
            request["uid"], BufferedInputFile(content, name),
            caption=f"{title('📥', 'Statistika')} · {esc(PERIODS[period])}",
        )
    except TelegramAPIError:
        raise ApiError(502, "telegram", "Faylni yuborib bo'lmadi. Botga /start bosganingizni tekshiring.")
    return ok()


async def h_backup(request: web.Request) -> web.Response:
    ctx: Ctx = request.app["ctx"]
    try:
        await send_backup(ctx.bot, request["uid"], ctx.db, ctx.cfg)
    except TelegramAPIError:
        raise ApiError(502, "telegram", "Zaxirani yuborib bo'lmadi. Botga /start bosganingizni tekshiring.")
    return ok()


async def h_restore_preview(request: web.Request) -> web.Response:
    ctx: Ctx = request.app["ctx"]
    if not request.content_type.startswith("multipart/"):
        raise ApiError(400, "bad_request", "So'rov noto'g'ri")
    reader = await request.multipart()
    raw = b""
    async for part in reader:
        if part.name == "file" and part.filename:
            buf = bytearray()
            while True:
                chunk = await part.read_chunk(MB)
                if not chunk:
                    break
                buf.extend(chunk)
                if len(buf) > 15 * MB:
                    raise ApiError(413, "too_big", "Fayl juda katta")
            raw = bytes(buf)
    if not raw:
        raise ApiError(400, "empty", "Zaxira faylini tanlang")
    try:
        tables = parse_backup(raw)
    except ValueError as e:
        raise ApiError(400, "bad_backup", str(e))
    token = secrets.token_urlsafe(12)
    ctx.restore[request["uid"]] = (token, tables, time.time())
    return ok({
        "token": token,
        "students": len(tables["students"]), "tasks": len(tables["tasks"]), "submissions": len(tables["submissions"]),
    })


async def h_restore_confirm(request: web.Request) -> web.Response:
    ctx: Ctx = request.app["ctx"]
    data = await read_json(request)
    saved = ctx.restore.pop(request["uid"], None)
    if not saved or saved[0] != data.get("token") or time.time() - saved[2] > 900:
        raise ApiError(410, "expired", "So'rov eskirgan, zaxira faylini qayta tanlang")
    try:
        await send_backup(ctx.bot, request["uid"], ctx.db, ctx.cfg)  # xavfsizlik uchun hozirgi holat
        counts = await ctx.db.import_all(saved[1])
    except Exception as e:  # tranzaksiya qaytarilgan — eski ma'lumot joyida
        log.exception("Tiklashda xato")
        raise ApiError(500, "restore", f"Tiklanmadi, eski ma'lumotlar joyida: {str(e)[:200]}")
    return ok(counts)


def create_app(bot: Bot, db: DB, cfg: Config) -> web.Application:
    app = web.Application(middlewares=[guard])
    app["ctx"] = Ctx(bot, db, cfg)
    r = app.router
    r.add_get("/", h_index)
    r.add_get("/health", h_health)
    r.add_static("/static/", STATIC, show_index=False)
    r.add_get("/api/me", h_me)
    r.add_post("/api/write-access", h_write_access)
    r.add_get("/api/tasks", h_tasks)
    r.add_get("/api/stats", h_stats)
    r.add_get("/api/leaderboard", h_leaderboard)
    r.add_post("/api/submit", h_submit)
    r.add_get("/api/file/{sub_id}", h_file)
    r.add_post("/api/admin/send-file", h_send_file)
    r.add_get("/api/admin/review", h_review)
    r.add_get("/api/admin/task/{task_id}", h_task_panel)
    r.add_get("/api/admin/next", h_next)
    r.add_post("/api/admin/grade", h_grade)
    r.add_post("/api/admin/return", h_return)
    r.add_post("/api/admin/task", h_new_task)
    r.add_get("/api/admin/students", h_students)
    r.add_get("/api/admin/report", h_report)
    r.add_post("/api/admin/report/send", h_report_send)
    r.add_post("/api/admin/excel", h_excel)
    r.add_post("/api/admin/backup", h_backup)
    r.add_post("/api/admin/restore/preview", h_restore_preview)
    r.add_post("/api/admin/restore/confirm", h_restore_confirm)
    return app
