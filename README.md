# uyvazifa-bot 📚 — Telegram Mini App

Telegram guruhda o'qiydigan o'quvchilar uchun uy vazifalarini qabul qiluvchi va baholovchi tizim.
**Hamma ish Mini App ichida bajariladi**; bot faqat Mini App'ni ochadi va o'quvchi/o'qituvchiga eslatma va ogohlantirishlar yuboradi.

## Nima qayerda

| | Mini App | Bot (chat) |
|---|---|---|
| O'quvchi | vazifalar ro'yxati, ish topshirish (fayl/rasm/video/matn), natijam, 🏆 reyting (hafta / oy / barcha vaqt), o'qituvchi izohi, 8 haftalik grafik | `/start` → Mini App tugmasi; kunlik eslatma; baho va «ish qaytarildi» xabarlari |
| Admin | tekshirish va baholash (ixtiyoriy izoh bilan), qaytarish, o'quvchilar holati, hisobot, yangi vazifa, Excel, zaxira/tiklash | `/start` → Mini App tugmasi; yakshanba kuni tekshirish eslatmasi; Excel/zaxira fayllari shu yerga keladi |
| Guruh | — | yangi vazifa e'loni («Topshirish» tugmasi bilan), haftalik hisobot (diagrammalar bilan) |

Interfeys Telegram mavzusiga (och/to'q rang) avtomatik moslashadi.

## Qanday ishlaydi

- `app/web.py` — aiohttp server: Mini App sahifasi (`app/static/`) va JSON API (`/api/...`).
- Har bir so'rov Telegram `initData` imzosi bilan tekshiriladi (`app/webauth.py`); kim admin ekanligi `ADMIN_IDS` bo'yicha aniqlanadi. O'quvchi guruh a'zosi bo'lishi shart.
- Topshirilgan fayl yopiq saqlash kanaliga yuboriladi (kim, qaysi vazifa, qachon — izoh bilan), bazada esa `file_id` saqlanadi. Admin tekshirganda fayl shu kanaldan olinadi.
- Bir o'quvchining shu vazifadagi hamma fayli birga ko'rsatiladi va **bitta 0–10 ball** qo'yiladi. Ball har vazifa uchun bir marta hisoblanadi.

### Cheklovlar (bilib qo'ying)

- **Fayl hajmi — 50 MB** (Telegram Bot API yuklash chegarasi), bir martada 10 tagacha. Kattaroq videoni o'quvchi Google Drive / YouTube havolasi qilib matnda yuboradi.
- Admin brauzerda **20 MB gacha** fayllarni ko'radi; kattasi (yoki PDF/hujjat) uchun **📨 Botga yuborish** tugmasi faylni bot chatiga nusxalaydi.
- Excel va zaxira fayllari adminning bot bilan suhbatiga yuboriladi (admin botga bir marta `/start` bosgan bo'lishi kerak).

## Uxlab qolish (Render bepul reja)

Botda serverni uyg'otib turuvchi funksiya **olib tashlandi**. Render bepul xizmati 15 daqiqa so'rovsiz qolsa uxlaydi:

- Mini App ochilganda server o'zi uyg'onadi (birinchi ochilish ~30–60 soniya olishi mumkin).
- Server uxlab turganda bot (polling) xabarlarni qabul qilmaydi, rejalashtirilgan ishlar — kunlik eslatma (`REMINDER_HOUR`), yakshanba xabari, tungi zaxira va a'zolar sinxronizatsiyasi — o'z vaqtida bajarilmasligi mumkin.
- Agar [UptimeRobot](https://uptimerobot.com) kabi tashqi monitorni `https://NOM.onrender.com/health` ga qo'ygan bo'lsangiz, u serverni baribir uyg'oq tutadi — uyg'otmaslik uchun monitorni o'chiring.

## Sozlash

`.env` / Render Environment:

| O'zgaruvchi | Izoh |
|---|---|
| `BOT_TOKEN`, `ADMIN_IDS`, `GROUP_ID`, `STORAGE_CHANNEL_ID` | avvalgidek |
| `DATABASE_URL` | Neon Postgres (bo'lmasa lokal SQLite — Renderda ma'lumot o'chib ketadi!) |
| `WEBAPP_URL` | Mini App manzili `https://NOM.onrender.com`. Render'da bo'sh qoldirsangiz `RENDER_EXTERNAL_URL` ishlatiladi |
| `WEBAPP_LINK` | ixtiyoriy: guruhdagi «Topshirish» tugmasi havolasi (`https://t.me/BOT/ILOVA`). Bo'sh bo'lsa `https://t.me/BOT?startapp` |
| `REMINDER_HOUR`, `BACKUP_HOUR`, `TIMEZONE`, `PORT` | ixtiyoriy |

Mini App tugmasi (menyu) bot ishga tushganda avtomatik o'rnatiladi. Guruhdagi «Topshirish» tugmasi to'g'ridan-to'g'ri Mini App'ni ochishi uchun [@BotFather](https://t.me/BotFather) → botingiz → **Bot Settings → Configure Mini App** da `WEBAPP_URL` manzilini kiriting.

### Lokal ishga tushirish

```bash
cp .env.example .env   # va ichini to'ldiring
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m app.main     # http://localhost:8080
```

Telegram Mini App faqat HTTPS bilan ishlaydi, shuning uchun lokalda sinash uchun `cloudflared`/`ngrok` orqali manzil oling va `WEBAPP_URL` ga qo'ying.

## O'quvchilar ro'yxati = guruh a'zolari

Telegram Bot API guruh a'zolarining to'liq ro'yxatini bermaydi, shuning uchun bot a'zolarni o'zi yig'adi: guruhga qo'shilganda/chiqqanda, guruhda yozganda, botga `/start` bosganda va Mini App ochganda. Guruhdan chiqqanlar avtomatik ro'yxatdan olinadi. Adminlar (`ADMIN_IDS`) o'quvchi hisoblanmaydi. **Bot guruhda administrator bo'lishi kerak.**

O'quvchi eslatma va baho xabarlarini olishi uchun botga yozish ruxsati kerak: Mini App buni o'zi so'raydi (yoki botga `/start` bosadi). Ruxsat bermaganlar admin ro'yxatida ⚠️ bilan ko'rinadi.

## Zaxira va tiklash

- Har kuni `BACKUP_HOUR`:30 da bazaning to'liq nusxasi (`zaxira_….json.gz`) yopiq kanalga yuboriladi.
- Admin → **Boshqaruv → Zaxira nusxasini olish** istalgan vaqtda nusxani bot chatiga yuboradi.
- **Tiklash:** Boshqaruv → *Zaxiradan tiklash* → faylni tanlang → tasdiqlang. Almashtirishdan oldin joriy bazaning zaxirasi yuboriladi; xatoda eski ma'lumot saqlanadi.

## Tuzilishi

```
app/
  main.py        # bot (polling) + veb-server + rejalashtiruvchi
  web.py         # Mini App API va statik sahifa
  webauth.py     # Telegram initData imzosini tekshirish
  static/        # Mini App: index.html, app.js, style.css
  handlers/
    start.py     # /start → Mini App tugmasi
    group.py     # guruh a'zolarini kuzatish
  reports.py     # haftalik hisobot (JSON + guruhga matn/diagramma)
  charts.py      # matplotlib diagrammalari
  scheduler.py   # kunlik eslatma, hafta oxiri xabari, zaxira
  channel.py     # saqlash kanaliga yozish navbati (flood control)
  db.py, backup.py, export.py, roster.py, texts.py, keyboards.py, timeutil.py, config.py
```
