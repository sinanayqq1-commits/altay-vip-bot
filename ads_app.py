import logging
import os
import re
import sqlite3
from datetime import datetime
from zoneinfo import ZoneInfo

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update, BotCommand
from telegram.ext import (
    Application, CallbackQueryHandler, CommandHandler, ContextTypes,
    ConversationHandler, MessageHandler, filters,
)

TOKEN = os.getenv("BOT_TOKEN", "").strip()
ADMIN_IDS = {int(x.strip()) for x in os.getenv("ADMIN_IDS", "").split(",") if x.strip()}
DB_PATH = os.getenv("DB_PATH", "/data/medyaecan_ads.sqlite3").strip() or "/data/medyaecan_ads.sqlite3"
TZ = ZoneInfo(os.getenv("TIMEZONE", "Europe/Istanbul"))
log = logging.getLogger("medyaecan-ads")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

TYPE, CHANNEL, CATEGORY, CONTENT, BUDGET, DATES, CONTACT = range(7)
ORDER_TYPES = {
    "official": "Resmî Telegram Ads kampanya desteği",
    "placement": "Telegram kanalında ücretli tanıtım",
}
CATEGORIES = ["İşletme", "E-ticaret", "Eğitim", "Teknoloji", "Medya / içerik", "Diğer"]
RESTRICTED = re.compile(
    r"\b(bahis|bahisçi|bahis sitesi|casino|kumar|slot|rulet|poker|iddaa|betting|sportsbook|gambling|online casino|sports bet|"
    r"oran\s*paylaşımı|kupon\s*tahmini|canlı\s*bahis|şans\s*oyunu)\b",
    re.IGNORECASE,
)

def now():
    return datetime.now(TZ).isoformat(timespec="seconds")

def db():
    conn = sqlite3.connect(DB_PATH, timeout=20)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA journal_mode=WAL")
    return conn

def init_db():
    os.makedirs(os.path.dirname(DB_PATH) or ".", exist_ok=True)
    with db() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS ads_orders (
            order_id INTEGER PRIMARY KEY AUTOINCREMENT,
            customer_id INTEGER NOT NULL,
            username TEXT NOT NULL DEFAULT '',
            customer_name TEXT NOT NULL DEFAULT '',
            order_type TEXT NOT NULL,
            channel_url TEXT NOT NULL,
            category TEXT NOT NULL,
            creative TEXT NOT NULL,
            budget REAL NOT NULL,
            currency TEXT NOT NULL DEFAULT 'TRY',
            preferred_dates TEXT NOT NULL,
            contact TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',
            policy_status TEXT NOT NULL DEFAULT 'clear',
            policy_note TEXT NOT NULL DEFAULT '',
            agency_fee REAL NOT NULL DEFAULT 0,
            ad_spend REAL NOT NULL DEFAULT 0,
            publisher_id INTEGER,
            result_views INTEGER,
            result_clicks INTEGER,
            admin_note TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )""")
        c.execute("""CREATE TABLE IF NOT EXISTS ads_publishers (
            publisher_id INTEGER PRIMARY KEY AUTOINCREMENT,
            channel_title TEXT NOT NULL,
            channel_url TEXT NOT NULL UNIQUE,
            rate REAL NOT NULL DEFAULT 0,
            notes TEXT NOT NULL DEFAULT '',
            active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL
        )""")
        c.execute("""CREATE TABLE IF NOT EXISTS ads_order_events (
            event_id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_id INTEGER NOT NULL,
            actor_id INTEGER NOT NULL,
            event TEXT NOT NULL,
            note TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            FOREIGN KEY(order_id) REFERENCES ads_orders(order_id)
        )""")

def is_admin(user_id):
    return user_id in ADMIN_IDS

def is_restricted(text):
    return bool(RESTRICTED.search(text or ""))

def main_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("📣 Reklam Ver", callback_data="ads:new")],
        [InlineKeyboardButton("📊 Siparişlerim", callback_data="ads:mine"),
         InlineKeyboardButton("🆘 Destek", callback_data="ads:support")],
    ])

def admin_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🕒 Bekleyen Başvurular", callback_data="adm:pending")],
        [InlineKeyboardButton("📋 Tüm Siparişler", callback_data="adm:all")],
        [InlineKeyboardButton("📡 Yayıncı Kanallar", callback_data="adm:publishers")],
        [InlineKeyboardButton("💰 Gelir Raporu", callback_data="adm:report")],
    ])

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()
    text = (
        "👑 MEDYA E-CAN REKLAM AJANSI\n\n"
        "Telegram kanalınız veya işletmeniz için reklam başvurusu oluşturabilirsiniz.\n\n"
        "• Resmî Telegram Ads kampanya desteği\n"
        "• Telegram kanallarında ücretli tanıtım\n"
        "• Sipariş ve kampanya takibi\n\n"
        "Reklamlar yayın öncesinde içerik ve platform kurallarına göre incelenir."
    )
    await update.effective_message.reply_text(text, reply_markup=main_keyboard())

async def admin_panel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        await update.effective_message.reply_text("Bu panel yalnızca yöneticilere açıktır.")
        return
    await update.effective_message.reply_text("🛠 MEDYA E-CAN | YÖNETİCİ PANELİ", reply_markup=admin_keyboard())

async def begin_order(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    await q.edit_message_text(
        "Reklam türünü seçin:",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("Telegram Ads (resmî)", callback_data="type:official")],
            [InlineKeyboardButton("Kanalda ücretli tanıtım", callback_data="type:placement")],
            [InlineKeyboardButton("İptal", callback_data="ads:cancel")],
        ])
    )
    return TYPE

async def choose_type(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    key = q.data.split(":", 1)[1]
    context.user_data["order_type"] = key
    await q.edit_message_text("Tanıtılacak Telegram kanalının bağlantısını gönderin (ör. https://t.me/kanal).")
    return CHANNEL

async def get_channel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    value = (update.message.text or "").strip()
    if not re.fullmatch(r"https?://t\.me/[A-Za-z0-9_+/.-]+/?", value):
        await update.message.reply_text("Geçerli bir herkese açık Telegram kanal bağlantısı gönderin. Örnek: https://t.me/kanal")
        return CHANNEL
    context.user_data["channel_url"] = value
    buttons = [[InlineKeyboardButton(x, callback_data="cat:" + x)] for x in CATEGORIES]
    await update.message.reply_text("Kanalınızın faaliyet alanını seçin:", reply_markup=InlineKeyboardMarkup(buttons))
    return CATEGORY

async def get_category(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    category = q.data.split(":", 1)[1]
    context.user_data["category"] = category
    await q.edit_message_text("Reklamda kullanılacak metni ve tanıtım içeriğini yazın. Henüz hazır değilse 'Hazır değil' yazabilirsiniz.")
    return CONTENT

async def get_content(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["creative"] = (update.message.text or "").strip()[:3000]
    await update.message.reply_text("Reklam için ayırdığınız yaklaşık bütçeyi TL olarak yazın (yalnızca rakam, ör. 2500).")
    return BUDGET

async def get_budget(update: Update, context: ContextTypes.DEFAULT_TYPE):
    raw = (update.message.text or "").strip().replace(".", "").replace(",", ".")
    try:
        amount = float(raw)
        if amount <= 0 or amount > 100000000:
            raise ValueError
    except ValueError:
        await update.message.reply_text("Bütçeyi geçerli bir TL tutarı olarak yazın. Örnek: 2500")
        return BUDGET
    context.user_data["budget"] = amount
    await update.message.reply_text("Reklamın tercih edilen yayın tarihini veya tarih aralığını yazın.")
    return DATES

async def get_dates(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["preferred_dates"] = (update.message.text or "").strip()[:200]
    await update.message.reply_text("Size ulaşabileceğimiz Telegram kullanıcı adını veya iletişim bilginizi yazın.")
    return CONTACT

async def get_contact(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    data = context.user_data
    contact = (update.message.text or "").strip()[:200]
    creative = data.get("creative", "")
    policy_flag = is_restricted(creative + " " + data.get("category", ""))
    policy_status = "review" if policy_flag else "clear"
    policy_note = "İçerikte bahis/kumar ile ilişkili ifade tespit edildi; reklam uygunluğu için inceleme gerekli." if policy_flag else ""
    with db() as c:
        cur = c.execute("""INSERT INTO ads_orders
            (customer_id,username,customer_name,order_type,channel_url,category,creative,budget,
             preferred_dates,contact,policy_status,policy_note,created_at,updated_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (user.id, user.username or "", user.full_name or "", data["order_type"],
             data["channel_url"], data["category"], creative, data["budget"],
             data["preferred_dates"], contact, policy_status, policy_note, now(), now()))
        order_id = cur.lastrowid
        c.execute("INSERT INTO ads_order_events(order_id,actor_id,event,note,created_at) VALUES(?,?,?,?,?)",
                  (order_id, user.id, "created", "Müşteri reklam başvurusu oluşturdu.", now()))
    order_type = ORDER_TYPES[data["order_type"]]
    await update.message.reply_text(
        f"✅ Başvurunuz alındı.\n\nSipariş no: #{order_id}\nTür: {order_type}\n"
        f"Bütçe: {data['budget']:,.2f} TL\nDurum: Yönetici incelemesinde.\n\n"
        "Fiyat teklifi ve yayın planı ayrıca bildirilecektir.",
        reply_markup=main_keyboard()
    )
    admin_text = (
        f"🆕 YENİ REKLAM BAŞVURUSU #{order_id}\n"
        f"Müşteri: {user.full_name} (@{user.username or 'yok'}) / {user.id}\n"
        f"Tür: {order_type}\nKanal: {data['channel_url']}\nKategori: {data['category']}\n"
        f"Bütçe: {data['budget']:,.2f} TL\nTarih: {data['preferred_dates']}\n"
        f"İçerik: {creative[:700]}\nPolitika: {policy_status}"
    )
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("✅ Onayla", callback_data=f"adm:approve:{order_id}"),
         InlineKeyboardButton("❌ Reddet", callback_data=f"adm:reject:{order_id}")],
        [InlineKeyboardButton("📋 Detay", callback_data=f"adm:detail:{order_id}")],
    ])
    for aid in ADMIN_IDS:
        try:
            await context.bot.send_message(aid, admin_text, reply_markup=kb)
        except Exception:
            log.exception("Admin notification failed for order %s", order_id)
    context.user_data.clear()
    return ConversationHandler.END

async def cancel_order(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.callback_query:
        await update.callback_query.answer()
        await update.callback_query.edit_message_text("Başvuru iptal edildi.")
    else:
        await update.effective_message.reply_text("Başvuru iptal edildi.")
    context.user_data.clear()
    return ConversationHandler.END

async def my_orders(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    uid = q.from_user.id
    with db() as c:
        rows = c.execute("""SELECT order_id,order_type,channel_url,status,budget,created_at
            FROM ads_orders WHERE customer_id=? ORDER BY order_id DESC LIMIT 10""", (uid,)).fetchall()
    if not rows:
        await q.message.reply_text("Henüz reklam siparişiniz bulunmuyor.")
        return
    lines = ["📊 SİPARİŞLERİM"]
    for r in rows:
        lines.append(f"#{r['order_id']} · {ORDER_TYPES.get(r['order_type'], r['order_type'])}\n"
                     f"{r['channel_url']}\n{r['budget']:,.2f} TL · {r['status']}")
    await q.message.reply_text("\n\n".join(lines)[:3900], reply_markup=main_keyboard())

async def support(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    if not ADMIN_IDS:
        await q.message.reply_text("Destek şu anda ayarlanmamış.")
        return
    kb = InlineKeyboardMarkup([[InlineKeyboardButton("💬 Yöneticiye ulaş", url=f"tg://user?id={sorted(ADMIN_IDS)[0]}")]])
    await q.message.reply_text("Destek için yöneticiye ulaşabilirsiniz.", reply_markup=kb)

def order_detail(order):
    return (
        f"📄 SİPARİŞ #{order['order_id']}\n"
        f"Müşteri: {order['customer_name']} (@{order['username'] or 'yok'}) / {order['customer_id']}\n"
        f"Tür: {ORDER_TYPES.get(order['order_type'], order['order_type'])}\n"
        f"Kanal: {order['channel_url']}\nKategori: {order['category']}\n"
        f"Bütçe: {order['budget']:,.2f} TL\nAjans ücreti: {order['agency_fee']:,.2f} TL\n"
        f"Reklam harcaması: {order['ad_spend']:,.2f} TL\nTarih: {order['preferred_dates']}\n"
        f"İletişim: {order['contact']}\nDurum: {order['status']}\n"
        f"Politika: {order['policy_status']} {order['policy_note']}\n"
        f"Not: {order['admin_note'] or '-'}"
    )

async def admin_callbacks(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    if not is_admin(q.from_user.id):
        await q.message.reply_text("Bu işlem yalnızca yöneticilere açıktır.")
        return
    parts = q.data.split(":")
    action = parts[1]
    if action in ("pending", "all"):
        status_filter = "WHERE status='pending'" if action == "pending" else ""
        with db() as c:
            rows = c.execute(f"SELECT order_id,customer_name,channel_url,budget,status,policy_status FROM ads_orders {status_filter} ORDER BY order_id DESC LIMIT 20").fetchall()
        if not rows:
            await q.message.reply_text("Gösterilecek sipariş yok.")
            return
        for r in rows:
            kb = InlineKeyboardMarkup([[InlineKeyboardButton("Detay", callback_data=f"adm:detail:{r['order_id']}")]])
            await q.message.reply_text(
                f"#{r['order_id']} · {r['customer_name']}\n{r['channel_url']}\n"
                f"{r['budget']:,.2f} TL · {r['status']} · Politika: {r['policy_status']}", reply_markup=kb)
        return
    if action == "detail":
        oid = int(parts[2])
        with db() as c:
            row = c.execute("SELECT * FROM ads_orders WHERE order_id=?", (oid,)).fetchone()
        if not row:
            await q.message.reply_text("Sipariş bulunamadı.")
            return
        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton("✅ Onayla", callback_data=f"adm:approve:{oid}"),
             InlineKeyboardButton("❌ Reddet", callback_data=f"adm:reject:{oid}")],
            [InlineKeyboardButton("🕒 Planlandı", callback_data=f"adm:status:{oid}:scheduled"),
             InlineKeyboardButton("🚀 Yayında", callback_data=f"adm:status:{oid}:live")],
            [InlineKeyboardButton("🏁 Tamamlandı", callback_data=f"adm:status:{oid}:completed")],
        ])
        await q.message.reply_text(order_detail(row), reply_markup=kb)
        return
    if action in ("approve", "reject"):
        oid = int(parts[2])
        with db() as c:
            row = c.execute("SELECT policy_status FROM ads_orders WHERE order_id=?", (oid,)).fetchone()
            if not row:
                await q.message.reply_text("Sipariş bulunamadı.")
                return
            if action == "approve" and row["policy_status"] != "clear":
                await q.message.reply_text("Bu siparişin politika uyarısı var. İnceleme tamamlanmadan onaylanamaz.")
                return
            status = "approved" if action == "approve" else "rejected"
            c.execute("UPDATE ads_orders SET status=?,updated_at=? WHERE order_id=?", (status, now(), oid))
            c.execute("INSERT INTO ads_order_events(order_id,actor_id,event,created_at) VALUES(?,?,?,?)",
                      (oid, q.from_user.id, status, now()))
            customer = c.execute("SELECT customer_id FROM ads_orders WHERE order_id=?", (oid,)).fetchone()
        try:
            await context.bot.send_message(customer["customer_id"], f"Reklam başvurunuz #{oid} güncellendi: {status}")
        except Exception:
            pass
        await q.message.reply_text(f"#{oid} sipariş durumu: {status}")
        return
    if action == "status":
        oid, status = int(parts[2]), parts[3]
        if status not in ("scheduled", "live", "completed"):
            return
        with db() as c:
            row = c.execute("SELECT customer_id FROM ads_orders WHERE order_id=?", (oid,)).fetchone()
            if not row:
                await q.message.reply_text("Sipariş bulunamadı.")
                return
            c.execute("UPDATE ads_orders SET status=?,updated_at=? WHERE order_id=?", (status, now(), oid))
            c.execute("INSERT INTO ads_order_events(order_id,actor_id,event,created_at) VALUES(?,?,?,?)",
                      (oid, q.from_user.id, status, now()))
        try:
            await context.bot.send_message(row["customer_id"], f"Reklam siparişiniz #{oid} güncellendi: {status}")
        except Exception:
            pass
        await q.message.reply_text(f"#{oid} → {status}")
        return
    if action == "publishers":
        with db() as c:
            rows = c.execute("SELECT * FROM ads_publishers WHERE active=1 ORDER BY publisher_id DESC LIMIT 20").fetchall()
        lines = ["📡 YAYINCI KANALLAR"]
        lines += [f"#{r['publisher_id']} · {r['channel_title']} · {r['channel_url']} · {r['rate']:,.2f} TL" for r in rows]
        lines.append("\nYeni yayıncı eklemek: /yayinciekle Kanal Adı | https://t.me/kanal | Ücret | Not")
        await q.message.reply_text("\n".join(lines)[:3900])
        return
    if action == "report":
        with db() as c:
            row = c.execute("""SELECT COUNT(*) AS total,
                COALESCE(SUM(agency_fee),0) AS fees,
                COALESCE(SUM(ad_spend),0) AS spend,
                COALESCE(SUM(budget),0) AS budgets
                FROM ads_orders WHERE status IN ('approved','scheduled','live','completed')""").fetchone()
        await q.message.reply_text(
            f"💰 REKLAM RAPORU\nSipariş: {row['total']}\nMüşteri bütçesi: {row['budgets']:,.2f} TL\n"
            f"Ajans ücreti: {row['fees']:,.2f} TL\nReklam harcaması: {row['spend']:,.2f} TL")
        return

async def add_publisher(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return
    raw = update.effective_message.text.partition(" ")[2].strip()
    parts = [x.strip() for x in raw.split("|")]
    if len(parts) < 3:
        await update.effective_message.reply_text("Kullanım: /yayinciekle Kanal Adı | https://t.me/kanal | Ücret | Not")
        return
    title, url = parts[0], parts[1]
    if not re.fullmatch(r"https?://t\.me/[A-Za-z0-9_+/.-]+/?", url):
        await update.effective_message.reply_text("Kanal bağlantısı geçersiz.")
        return
    try:
        rate = float(parts[2].replace(",", "."))
    except ValueError:
        await update.effective_message.reply_text("Ücret rakam olmalı.")
        return
    with db() as c:
        c.execute("INSERT OR IGNORE INTO ads_publishers(channel_title,channel_url,rate,notes,created_at) VALUES(?,?,?,?,?)",
                  (title[:120], url, rate, parts[3][:300] if len(parts) > 3 else "", now()))
    await update.effective_message.reply_text("Yayıncı kanal kaydedildi.")

async def set_fee(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return
    if len(context.args) != 3:
        await update.effective_message.reply_text("Kullanım: /reklamucret SIPARIS_NO AJANS_UCRETI REKLAM_HARCAMASI")
        return
    try:
        oid, fee, spend = int(context.args[0]), float(context.args[1]), float(context.args[2])
        if min(fee, spend) < 0:
            raise ValueError
    except ValueError:
        await update.effective_message.reply_text("Sipariş no ve tutarlar geçerli olmalı.")
        return
    with db() as c:
        cur = c.execute("UPDATE ads_orders SET agency_fee=?,ad_spend=?,updated_at=? WHERE order_id=?",
                        (fee, spend, now(), oid))
    await update.effective_message.reply_text("Ücretler güncellendi." if cur.rowcount else "Sipariş bulunamadı.")

async def assign_publisher(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return
    if len(context.args) != 2:
        await update.effective_message.reply_text("Kullanım: /reklamyayinci SIPARIS_NO YAYINCI_ID")
        return
    try:
        oid, pid = int(context.args[0]), int(context.args[1])
    except ValueError:
        await update.effective_message.reply_text("Sipariş ve yayıncı numaraları sayısal olmalı.")
        return
    with db() as c:
        publisher = c.execute("SELECT publisher_id FROM ads_publishers WHERE publisher_id=? AND active=1", (pid,)).fetchone()
        if not publisher:
            await update.effective_message.reply_text("Aktif yayıncı bulunamadı.")
            return
        cur = c.execute("UPDATE ads_orders SET publisher_id=?,updated_at=? WHERE order_id=?", (pid, now(), oid))
    await update.effective_message.reply_text("Yayıncı siparişe atandı." if cur.rowcount else "Sipariş bulunamadı.")

async def set_results(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return
    if len(context.args) != 3:
        await update.effective_message.reply_text("Kullanım: /reklamsonuc SIPARIS_NO GORUNTULENME TIKLAMA")
        return
    try:
        oid, views, clicks = map(int, context.args)
        if min(views, clicks) < 0:
            raise ValueError
    except ValueError:
        await update.effective_message.reply_text("Tüm değerler sıfır veya daha büyük tam sayı olmalı.")
        return
    with db() as c:
        cur = c.execute("UPDATE ads_orders SET result_views=?,result_clicks=?,updated_at=? WHERE order_id=?",
                        (views, clicks, now(), oid))
    await update.effective_message.reply_text("Kampanya sonuçları kaydedildi." if cur.rowcount else "Sipariş bulunamadı.")

async def set_status(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return
    if len(context.args) != 2 or context.args[1] not in ("pending", "approved", "scheduled", "live", "completed", "rejected"):
        await update.effective_message.reply_text("Kullanım: /reklamdurum SIPARIS_NO pending|approved|scheduled|live|completed|rejected")
        return
    try:
        oid = int(context.args[0])
    except ValueError:
        await update.effective_message.reply_text("Sipariş no sayısal olmalı.")
        return
    with db() as c:
        cur = c.execute("UPDATE ads_orders SET status=?,updated_at=? WHERE order_id=?",
                        (context.args[1], now(), oid))
    await update.effective_message.reply_text("Sipariş güncellendi." if cur.rowcount else "Sipariş bulunamadı.")

async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE):
    log.exception("Unhandled bot error", exc_info=context.error)

async def post_init(app: Application):
    await app.bot.set_my_commands([
        BotCommand("start", "Reklam ana menüsü"),
        BotCommand("admin", "Yönetici paneli"),
        BotCommand("yayinciekle", "Yayıncı kanal ekle"),
        BotCommand("reklamucret", "Sipariş ücretlerini kaydet"),
        BotCommand("reklamdurum", "Sipariş durumunu değiştir"),
        BotCommand("reklamyayinci", "Siparişe yayıncı ata"),
        BotCommand("reklamsonuc", "Görüntülenme ve tıklama kaydet"),
    ])

def main():
    if not TOKEN:
        raise RuntimeError("BOT_TOKEN ayarlanmamış.")
    if not ADMIN_IDS:
        raise RuntimeError("ADMIN_IDS ayarlanmamış.")
    init_db()
    app = Application.builder().token(TOKEN).post_init(post_init).build()
    app.add_error_handler(error_handler)
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("admin", admin_panel))
    app.add_handler(CommandHandler("yayinciekle", add_publisher))
    app.add_handler(CommandHandler("reklamucret", set_fee))
    app.add_handler(CommandHandler("reklamdurum", set_status))
    app.add_handler(CommandHandler("reklamyayinci", assign_publisher))
    app.add_handler(CommandHandler("reklamsonuc", set_results))
    app.add_handler(CallbackQueryHandler(my_orders, pattern=r"^ads:mine$"))
    app.add_handler(CallbackQueryHandler(support, pattern=r"^ads:support$"))
    app.add_handler(CallbackQueryHandler(admin_callbacks, pattern=r"^adm:"))
    conv = ConversationHandler(
        entry_points=[CallbackQueryHandler(begin_order, pattern=r"^ads:new$")],
        states={
            TYPE: [CallbackQueryHandler(choose_type, pattern=r"^type:(official|placement)$")],
            CHANNEL: [MessageHandler(filters.TEXT & ~filters.COMMAND, get_channel)],
            CATEGORY: [CallbackQueryHandler(get_category, pattern=r"^cat:")],
            CONTENT: [MessageHandler(filters.TEXT & ~filters.COMMAND, get_content)],
            BUDGET: [MessageHandler(filters.TEXT & ~filters.COMMAND, get_budget)],
            DATES: [MessageHandler(filters.TEXT & ~filters.COMMAND, get_dates)],
            CONTACT: [MessageHandler(filters.TEXT & ~filters.COMMAND, get_contact)],
        },
        fallbacks=[CallbackQueryHandler(cancel_order, pattern=r"^ads:cancel$"), CommandHandler("cancel", cancel_order)],
        allow_reentry=True,
    )
    app.add_handler(conv)
    log.info("MEDYA E-CAN reklam ajansı botu başlatılıyor.")
    app.run_polling(allowed_updates=Update.ALL_TYPES)

if __name__ == "__main__":
    main()
