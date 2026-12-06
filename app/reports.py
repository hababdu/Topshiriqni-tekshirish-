"""Haftalik hisobot: Mini App uchun JSON va guruhga yuboriladigan matn + diagrammalar."""
from datetime import date, timedelta

from aiogram import Bot
from aiogram.types import BufferedInputFile, InputMediaPhoto

from .charts import lesson_completion_chart, overall_progress_chart, ranking_chart
from .config import Config
from .db import DB
from .texts import esc, kv, split_lines, title
from .timeutil import today, week_range


async def collect(db: DB, cfg: Config, offset: int) -> dict:
    start, end = week_range(today(cfg.timezone), offset)
    rows = await db.week_stats(start, end)
    tasks = await db.tasks_for_week(start)
    roster = await db.all_students()
    submitted_map = await db.week_submissions(start)
    last_day = date.fromisoformat(end) - timedelta(days=1)
    period = f"{date.fromisoformat(start):%d.%m} – {last_day:%d.%m}"

    task_stats = []
    submitted_slots = 0
    for task in tasks:
        done = sum(1 for s in roster if task["id"] in submitted_map.get(s["user_id"], {}))
        submitted_slots += done
        task_stats.append((task["title"], done, max(0, len(roster) - done)))
    missing_slots = max(0, len(roster) * len(tasks) - submitted_slots)
    return {
        "period": period,
        "offset": offset,
        "rows": rows,
        "tasks": tasks,
        "roster": roster,
        "task_stats": task_stats,
        "active": sum(1 for r in rows if r["total"] > 0),
        "graded_students": [r for r in rows if r["graded"] > 0],
        "submitted_slots": submitted_slots,
        "missing_slots": missing_slots,
        "silent": [r["full_name"] for r in rows if r["total"] == 0],
    }


def to_json(c: dict) -> dict:
    """Mini App uchun ixcham JSON."""
    return {
        "period": c["period"],
        "offset": c["offset"],
        "students": len(c["rows"]),
        "active": c["active"],
        "tasks_count": len(c["tasks"]),
        "submitted_slots": c["submitted_slots"],
        "missing_slots": c["missing_slots"],
        "graded_students": len(c["graded_students"]),
        "ranking": [
            {
                "name": r["full_name"],
                "avg": round(r["avg_score"], 1) if r["avg_score"] is not None else None,
                "points": r["points"],
                "total": r["total"],
                "graded": r["graded"],
            }
            for r in c["rows"]
        ],
        "tasks": [{"title": t, "done": d, "missing": m} for t, d, m in c["task_stats"]],
        "silent": c["silent"],
    }


async def build_report(db: DB, cfg: Config, offset: int) -> tuple[list[str], list[bytes]]:
    """Guruhga yuboriladigan matn (HTML) va 3 ta diagramma."""
    c = await collect(db, cfg, offset)
    rows, graded_students = c["rows"], c["graded_students"]
    lines = [
        title("📊", f"Haftalik natijalar · {c['period']}"),
        kv("👥", "Faol o'quvchilar", f"{c['active']}/{len(rows)}", code=True),
        kv("📚", "Vazifalar soni", len(c["tasks"]), code=True),
        kv("🟢", "Topshirilgan vazifa-o'quvchi", c["submitted_slots"], code=True),
        kv("🔴", "Topshirilmagan vazifa-o'quvchi", c["missing_slots"], code=True),
        kv("⭐", "Baholangan o'quvchilar", len(graded_students), code=True),
        "",
    ]
    if graded_students:
        lines.append("<b>🏆 Eng yaxshi o'quvchilar</b>")
        medals = ["🥇", "🥈", "🥉"]
        for i, r in enumerate(graded_students[:10]):
            avg = r["avg_score"]
            avg_txt = f"{avg:.1f}" if avg is not None else "—"
            mark = medals[i] if i < 3 else f"<code>{i + 1:>2}.</code>"
            lines.append(
                f"{mark} <b>{esc(r['full_name'])}</b>\n"
                f"      ⭐️ <code>{avg_txt}/10</code>  🏅 <code>{r['points']}</code>  "
                f"📤 <code>{r['total']}</code> ta topshirgan"
            )
    else:
        lines.append("🏆 <b>Hali baholangan topshiriqlar yo'q.</b>")

    silent = c["silent"]
    if silent:
        lines += ["", "❗ <b>Hech narsa topshirmaganlar:</b>"]
        lines += [f"• {esc(n)}" for n in silent[:30]]
        if len(silent) > 30:
            lines.append(f"… va yana {len(silent) - 30} nafar")
    lines += [
        "",
        "<i>📤 topshirilgan ishlar · ⭐️ o'rtacha baho · 🏅 jami ball</i>",
        "<i>🔴 qaytarilgan yoki topshirilmagan ish qayta topshirilmaguncha bajarilgan hisoblanmaydi.</i>",
    ]
    chart_title = f"Haftalik natijalar ({c['period']})"
    charts = [
        ranking_chart(rows, chart_title),
        lesson_completion_chart(c["task_stats"], chart_title),
        overall_progress_chart(c["submitted_slots"], c["missing_slots"], chart_title),
    ]
    return split_lines(lines), charts


async def send_report(bot: Bot, chat_id: int, parts: list[str], charts: list[bytes]) -> None:
    media = [
        InputMediaPhoto(media=BufferedInputFile(png, f"hisobot-{i + 1}.png"))
        for i, png in enumerate(charts[:3])
    ]
    if len(media) >= 2:
        await bot.send_media_group(chat_id, media)
    elif media:
        await bot.send_photo(chat_id, media[0].media)
    for part in parts:
        await bot.send_message(chat_id, part)
