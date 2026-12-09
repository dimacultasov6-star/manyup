import asyncio
import hashlib
import hmac
import html
import json
import logging
import os
import random
import re
import signal
import sqlite3
import sys
import time
import urllib.parse
import uuid
from pathlib import Path

from aiohttp import web
from aiogram import Bot, Dispatcher
from aiogram.filters import CommandStart
from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
    WebAppInfo,
)
from aiogram.webhook.aiohttp_server import SimpleRequestHandler

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(line_buffering=True)
    except Exception:
        pass

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    stream=sys.stdout,
    force=True,
)
logger = logging.getLogger("manyup")

# ================= НАСТРОЙКИ =================
BASE_DIR = Path(__file__).resolve().parent
INDEX_PATH = BASE_DIR / "index.html"
DEFAULT_WEBAPP_URL = "https://manyup.onrender.com"


def clean_env(name: str, default: str = "") -> str:
    val = os.getenv(name)
    if val is None:
        return default
    return val.strip().strip('"').strip("'").strip()


def normalize_webapp_url(raw_url: str) -> str:
    url = (raw_url or "").strip().strip('"').strip("'").strip()
    # Защита от дублирования вида https://site.com(https://site.com) или [text](https://site.com)
    md_match = re.search(r"\((https?://[^)\s]+)\)", url)
    if md_match and (url.startswith("[") or url.startswith("http")):
        url = md_match.group(1).strip()
    if not url or "ваш-домен" in url:
        url = clean_env("RENDER_EXTERNAL_URL") or DEFAULT_WEBAPP_URL
    return url.rstrip("/")


BOT_TOKEN = clean_env("BOT_TOKEN")
WEBAPP_URL = normalize_webapp_url(
    clean_env("WEBAPP_URL") or clean_env("RENDER_EXTERNAL_URL") or DEFAULT_WEBAPP_URL
)
PORT = int(clean_env("PORT", "8080") or "8080")
DB_PATH = Path(clean_env("DB_PATH") or str(BASE_DIR / "arcade.db"))
BOT_MODE = clean_env("BOT_MODE", "auto").lower()
WEBHOOK_PATH = "/webhook"

START_BALANCE = 100.0
REF_BONUS = 25.0

PROMOCODES = {
    "START50": 50.0,
    "DARK100": 100.0,
    "VIP250": 250.0,
}

# ================= БАЗА ДАННЫХ =================
conn: sqlite3.Connection | None = None
cur: sqlite3.Cursor | None = None


def init_db() -> None:
    global conn, cur
    if conn is not None and cur is not None:
        return
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, check_same_thread=False, timeout=30.0)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    cur.execute("PRAGMA journal_mode=WAL;")
    cur.execute("PRAGMA busy_timeout=5000;")

    cur.executescript("""
CREATE TABLE IF NOT EXISTS users (
    user_id INTEGER PRIMARY KEY,
    username TEXT,
    first_name TEXT,
    referrer_id INTEGER,
    balance REAL DEFAULT 100.0,
    games_played INTEGER DEFAULT 0,
    created_at INTEGER
);

CREATE TABLE IF NOT EXISTS used_promos (
    user_id INTEGER,
    code TEXT,
    used_at INTEGER,
    PRIMARY KEY (user_id, code)
);

CREATE TABLE IF NOT EXISTS mines_games (
    game_id TEXT PRIMARY KEY,
    user_id INTEGER,
    bet REAL,
    mines_count INTEGER,
    bombs_json TEXT,
    opened_json TEXT,
    active INTEGER DEFAULT 1
);
""")
    conn.commit()
    logger.info("SQLite база инициализирована: %s", DB_PATH)


def get_or_create_user(user_id: int, username: str = "", first_name: str = "Игрок", referrer_id: int | None = None):
    init_db()
    cur.execute("SELECT * FROM users WHERE user_id = ?", (user_id,))
    row = cur.fetchone()
    if row:
        if username or first_name:
            cur.execute(
                "UPDATE users SET username = ?, first_name = ? WHERE user_id = ?",
                (username or row["username"], first_name or row["first_name"], user_id),
            )
            conn.commit()
        cur.execute("SELECT * FROM users WHERE user_id = ?", (user_id,))
        return dict(cur.fetchone())

    valid_ref = referrer_id if (referrer_id and referrer_id != user_id) else None
    cur.execute(
        """
        INSERT INTO users (user_id, username, first_name, referrer_id, balance, games_played, created_at)
        VALUES (?, ?, ?, ?, ?, 0, ?)
        """,
        (user_id, username, first_name, valid_ref, START_BALANCE, int(time.time())),
    )
    if valid_ref:
        cur.execute("UPDATE users SET balance = balance + ? WHERE user_id = ?", (REF_BONUS, valid_ref))
    conn.commit()
    cur.execute("SELECT * FROM users WHERE user_id = ?", (user_id,))
    return dict(cur.fetchone())


def get_ref_count(user_id: int) -> int:
    cur.execute("SELECT COUNT(*) AS cnt FROM users WHERE referrer_id = ?", (user_id,))
    return int(cur.fetchone()["cnt"])


# ================= ПРОВЕРКА TELEGRAM INITDATA =================
def verify_telegram_init_data(init_data: str) -> dict | None:
    if not init_data or not BOT_TOKEN:
        return None
    try:
        parsed = dict(urllib.parse.parse_qsl(init_data, strict_parsing=True))
    except ValueError:
        return None
    received_hash = parsed.pop("hash", None)
    if not received_hash:
        return None

    data_check_string = "\n".join(f"{k}={v}" for k, v in sorted(parsed.items()))
    secret_key = hmac.new(b"WebAppData", BOT_TOKEN.encode(), hashlib.sha256).digest()
    calculated_hash = hmac.new(secret_key, data_check_string.encode(), hashlib.sha256).hexdigest()

    if not hmac.compare_digest(calculated_hash, received_hash):
        return None

    user_raw = parsed.get("user")
    if not user_raw:
        return None
    return json.loads(user_raw)


def auth_user(request: web.Request) -> dict | None:
    init_data = request.headers.get("X-Telegram-Init-Data", "")
    tg_user = verify_telegram_init_data(init_data)
    if not tg_user:
        return None
    return get_or_create_user(
        user_id=int(tg_user["id"]),
        username=tg_user.get("username", ""),
        first_name=tg_user.get("first_name", "Игрок"),
    )


# ================= TELEGRAM БОТ =================
dp = Dispatcher()
bot: Bot | None = None
BOT_USERNAME: str | None = None


@dp.message(CommandStart())
async def cmd_start(message: Message):
    if not message.from_user:
        return
    user_id = message.from_user.id
    username = message.from_user.username or ""
    first_name = message.from_user.first_name or "Игрок"
    logger.info("Получена команда /start: user_id=%s username=%r text=%r", user_id, username, message.text)

    parts = (message.text or "").split(maxsplit=1)
    ref_id = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else None

    try:
        user = get_or_create_user(
            user_id=user_id,
            username=username,
            first_name=first_name,
            referrer_id=ref_id,
        )
        safe_name = html.escape(str(user["first_name"] or "Игрок"))

        kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="🎮 Открыть Mini App", web_app=WebAppInfo(url=WEBAPP_URL))]
            ]
        )
        await message.answer(
            f"Привет, <b>{safe_name}</b>!\n"
            f"Баланс: <b>{user['balance']:.2f}</b>\n\n"
            f"Нажмите кнопку ниже, чтобы запустить игры и промокоды.",
            reply_markup=kb,
            parse_mode="HTML",
        )
        logger.info("Ответ на /start отправлен: user_id=%s webapp_url=%s", user_id, WEBAPP_URL)
    except Exception:
        logger.exception("Ошибка при обработке /start для user_id=%s", user_id)


# ================= API ДЛЯ MINI APP =================
async def serve_index(request: web.Request):
    if not INDEX_PATH.exists():
        logger.error("Файл index.html не найден: %s", INDEX_PATH)
        return web.Response(text="index.html not found", status=404)
    return web.FileResponse(INDEX_PATH)


async def health(request: web.Request):
    return web.json_response({
        "ok": True,
        "mode": request.app.get("bot_mode"),
        "bot_username": BOT_USERNAME,
        "webapp_url": WEBAPP_URL,
    })


async def api_me(request: web.Request):
    user = auth_user(request)
    if not user:
        return web.json_response({"ok": False, "error": "Откройте приложение внутри Telegram"}, status=401)
    username = BOT_USERNAME
    if not username:
        active_bot = request.app.get("bot") or bot
        if active_bot is None:
            return web.json_response({"ok": False, "error": "Бот не инициализирован"}, status=503)
        bot_info = await active_bot.get_me()
        username = bot_info.username
    return web.json_response({
        "ok": True,
        "user": {
            "user_id": user["user_id"],
            "username": user["username"],
            "first_name": user["first_name"],
            "balance": round(user["balance"], 2),
            "games_played": user["games_played"],
            "referrals": get_ref_count(user["user_id"]),
            "ref_link": f"https://t.me/{username}?start={user['user_id']}",
        },
    })


async def api_promo(request: web.Request):
    user = auth_user(request)
    if not user:
        return web.json_response({"ok": False, "error": "Ошибка авторизации"}, status=401)

    body = await request.json()
    code = str(body.get("code", "")).strip().upper()
    if code not in PROMOCODES:
        return web.json_response({"ok": False, "error": "Промокод не найден"}, status=400)

    cur.execute("SELECT 1 FROM used_promos WHERE user_id = ? AND code = ?", (user["user_id"], code))
    if cur.fetchone():
        return web.json_response({"ok": False, "error": "Этот промокод уже активирован"}, status=400)

    bonus = PROMOCODES[code]
    cur.execute("INSERT INTO used_promos (user_id, code, used_at) VALUES (?, ?, ?)", (user["user_id"], code, int(time.time())))
    cur.execute("UPDATE users SET balance = balance + ? WHERE user_id = ?", (bonus, user["user_id"]))
    conn.commit()

    cur.execute("SELECT balance FROM users WHERE user_id = ?", (user["user_id"],))
    new_bal = cur.fetchone()["balance"]
    return web.json_response({"ok": True, "bonus": bonus, "balance": round(new_bal, 2)})


# --- MINES ---
def mines_multiplier(opened: int, bombs: int) -> float:
    if opened <= 0:
        return 1.0
    mult = 1.0
    for step in range(opened):
        mult *= (25 - step) / (25 - bombs - step)
    return round(mult * 0.96, 2)


async def api_mines_start(request: web.Request):
    user = auth_user(request)
    if not user:
        return web.json_response({"ok": False, "error": "Ошибка авторизации"}, status=401)

    body = await request.json()
    bet = round(float(body.get("bet", 0)), 2)
    bombs_count = int(body.get("mines", 3))

    if bombs_count not in (3, 5, 10):
        return web.json_response({"ok": False, "error": "Допустимо 3, 5 или 10 мин"}, status=400)
    if bet < 1 or bet > user["balance"]:
        return web.json_response({"ok": False, "error": "Неверная ставка или не хватает средств"}, status=400)

    # Закрываем прошлые незавершённые сессии пользователя
    cur.execute("UPDATE mines_games SET active = 0 WHERE user_id = ? AND active = 1", (user["user_id"],))

    bombs = sorted(random.sample(range(25), bombs_count))
    game_id = uuid.uuid4().hex
    cur.execute("UPDATE users SET balance = balance - ?, games_played = games_played + 1 WHERE user_id = ?", (bet, user["user_id"]))
    cur.execute(
        "INSERT INTO mines_games (game_id, user_id, bet, mines_count, bombs_json, opened_json, active) VALUES (?, ?, ?, ?, ?, '[]', 1)",
        (game_id, user["user_id"], bet, bombs_count, json.dumps(bombs)),
    )
    conn.commit()

    cur.execute("SELECT balance FROM users WHERE user_id = ?", (user["user_id"],))
    return web.json_response({"ok": True, "game_id": game_id, "balance": round(cur.fetchone()["balance"], 2)})


async def api_mines_step(request: web.Request):
    user = auth_user(request)
    if not user:
        return web.json_response({"ok": False, "error": "Ошибка авторизации"}, status=401)

    body = await request.json()
    game_id = str(body.get("game_id", ""))
    cell = int(body.get("cell", -1))

    cur.execute("SELECT * FROM mines_games WHERE game_id = ? AND user_id = ? AND active = 1", (game_id, user["user_id"]))
    game = cur.fetchone()
    if not game or cell < 0 or cell >= 25:
        return web.json_response({"ok": False, "error": "Игра не найдена"}, status=400)

    bombs = json.loads(game["bombs_json"])
    opened = json.loads(game["opened_json"])
    if cell in opened:
        return web.json_response({"ok": False, "error": "Клетка уже открыта"}, status=400)

    if cell in bombs:
        cur.execute("UPDATE mines_games SET active = 0 WHERE game_id = ?", (game_id,))
        conn.commit()
        cur.execute("SELECT balance FROM users WHERE user_id = ?", (user["user_id"],))
        return web.json_response({
            "ok": True,
            "status": "boom",
            "bombs": bombs,
            "balance": round(cur.fetchone()["balance"], 2),
        })

    opened.append(cell)
    mult = mines_multiplier(len(opened), game["mines_count"])
    payout = round(game["bet"] * mult, 2)
    cur.execute("UPDATE mines_games SET opened_json = ? WHERE game_id = ?", (json.dumps(opened), game_id))
    conn.commit()

    return web.json_response({
        "ok": True,
        "status": "safe",
        "opened": opened,
        "multiplier": mult,
        "payout": payout,
    })


async def api_mines_cashout(request: web.Request):
    user = auth_user(request)
    if not user:
        return web.json_response({"ok": False, "error": "Ошибка авторизации"}, status=401)

    body = await request.json()
    game_id = str(body.get("game_id", ""))
    cur.execute("SELECT * FROM mines_games WHERE game_id = ? AND user_id = ? AND active = 1", (game_id, user["user_id"]))
    game = cur.fetchone()
    if not game:
        return web.json_response({"ok": False, "error": "Активная игра не найдена"}, status=400)

    opened = json.loads(game["opened_json"])
    if not opened:
        return web.json_response({"ok": False, "error": "Откройте хотя бы одну клетку"}, status=400)

    bombs = json.loads(game["bombs_json"])
    mult = mines_multiplier(len(opened), game["mines_count"])
    win = round(game["bet"] * mult, 2)

    cur.execute("UPDATE mines_games SET active = 0 WHERE game_id = ?", (game_id,))
    cur.execute("UPDATE users SET balance = balance + ? WHERE user_id = ?", (win, user["user_id"]))
    conn.commit()

    cur.execute("SELECT balance FROM users WHERE user_id = ?", (user["user_id"],))
    return web.json_response({
        "ok": True,
        "win": win,
        "bombs": bombs,
        "balance": round(cur.fetchone()["balance"], 2),
    })


# --- WHEEL ---
WHEEL_SECTORS = [
    {"index": 0, "mult": 0.0, "weight": 28},
    {"index": 1, "mult": 1.2, "weight": 26},
    {"index": 2, "mult": 1.5, "weight": 20},
    {"index": 3, "mult": 2.0, "weight": 14},
    {"index": 4, "mult": 3.0, "weight": 8},
    {"index": 5, "mult": 5.0, "weight": 4},
]


async def api_wheel(request: web.Request):
    user = auth_user(request)
    if not user:
        return web.json_response({"ok": False, "error": "Ошибка авторизации"}, status=401)

    body = await request.json()
    bet = round(float(body.get("bet", 0)), 2)
    if bet < 1 or bet > user["balance"]:
        return web.json_response({"ok": False, "error": "Неверная ставка или не хватает средств"}, status=400)

    pick = random.choices(WHEEL_SECTORS, weights=[s["weight"] for s in WHEEL_SECTORS], k=1)[0]
    win = round(bet * pick["mult"], 2)
    delta = round(win - bet, 2)

    cur.execute("UPDATE users SET balance = balance + ?, games_played = games_played + 1 WHERE user_id = ?", (delta, user["user_id"]))
    conn.commit()
    cur.execute("SELECT balance FROM users WHERE user_id = ?", (user["user_id"],))

    return web.json_response({
        "ok": True,
        "sector": pick["index"],
        "mult": pick["mult"],
        "win": win,
        "balance": round(cur.fetchone()["balance"], 2),
    })


# --- CASE ---
CASE_ITEMS = [
    {"label": "x0.4", "mult": 0.4, "rarity": "common", "weight": 35},
    {"label": "x0.8", "mult": 0.8, "rarity": "common", "weight": 28},
    {"label": "x1.5", "mult": 1.5, "rarity": "rare", "weight": 20},
    {"label": "x2.5", "mult": 2.5, "rarity": "epic", "weight": 12},
    {"label": "x5.0", "mult": 5.0, "rarity": "legendary", "weight": 5},
]


async def api_case(request: web.Request):
    user = auth_user(request)
    if not user:
        return web.json_response({"ok": False, "error": "Ошибка авторизации"}, status=401)

    price = 20.0
    if user["balance"] < price:
        return web.json_response({"ok": False, "error": "Недостаточно средств (нужно 20.00)"}, status=400)

    drop = random.choices(CASE_ITEMS, weights=[i["weight"] for i in CASE_ITEMS], k=1)[0]
    win = round(price * drop["mult"], 2)
    delta = round(win - price, 2)

    cur.execute("UPDATE users SET balance = balance + ?, games_played = games_played + 1 WHERE user_id = ?", (delta, user["user_id"]))
    conn.commit()
    cur.execute("SELECT balance FROM users WHERE user_id = ?", (user["user_id"],))

    return web.json_response({
        "ok": True,
        "drop": drop,
        "win": win,
        "balance": round(cur.fetchone()["balance"], 2),
    })


# --- DICE ---
async def api_dice(request: web.Request):
    user = auth_user(request)
    if not user:
        return web.json_response({"ok": False, "error": "Ошибка авторизации"}, status=401)

    body = await request.json()
    bet = round(float(body.get("bet", 0)), 2)
    mode = str(body.get("mode", ""))

    if mode not in ("low", "high") or bet < 1 or bet > user["balance"]:
        return web.json_response({"ok": False, "error": "Неверные параметры ставки"}, status=400)

    roll = random.randint(1, 100)
    won = (mode == "low" and roll < 50) or (mode == "high" and roll > 50)
    win = round(bet * 1.9, 2) if won else 0.0
    delta = round(win - bet, 2)

    cur.execute("UPDATE users SET balance = balance + ?, games_played = games_played + 1 WHERE user_id = ?", (delta, user["user_id"]))
    conn.commit()
    cur.execute("SELECT balance FROM users WHERE user_id = ?", (user["user_id"],))

    return web.json_response({
        "ok": True,
        "roll": roll,
        "won": won,
        "win": win,
        "balance": round(cur.fetchone()["balance"], 2),
    })


# ================= ЗАПУСК СЕРВЕРА И БОТА =================
def resolve_bot_mode() -> str:
    if BOT_MODE in ("webhook", "polling"):
        return BOT_MODE
    is_render = bool(clean_env("RENDER") or clean_env("RENDER_EXTERNAL_URL"))
    if is_render and WEBAPP_URL.startswith("https://"):
        return "webhook"
    return "polling"


def build_webhook_secret(token: str) -> str:
    return hashlib.sha256(f"{token}:manyup-webhook".encode()).hexdigest()[:32]


async def main():
    global bot, BOT_USERNAME

    if not BOT_TOKEN or BOT_TOKEN == "ВСТАВЬТЕ_ТОКЕН_ОТ_BOTFATHER":
        logger.critical("BOT_TOKEN не задан! Укажите корректный токен в переменной окружения BOT_TOKEN.")
        raise RuntimeError("BOT_TOKEN is not configured")

    if not WEBAPP_URL.startswith("https://"):
        logger.warning("WEBAPP_URL не начинается с https:// (%s) — Telegram Mini App требует HTTPS!", WEBAPP_URL)

    mode = resolve_bot_mode()
    token_prefix = BOT_TOKEN.split(":", 1)[0] if ":" in BOT_TOKEN else "invalid"
    logger.info(
        "Запуск сервиса: mode=%s, token_id=%s, port=%s, webapp_url=%s, db_path=%s",
        mode,
        token_prefix,
        PORT,
        WEBAPP_URL,
        DB_PATH,
    )

    init_db()

    try:
        bot = Bot(token=BOT_TOKEN)
    except Exception as exc:
        logger.critical("Некорректный формат BOT_TOKEN: %s", exc)
        raise

    app = web.Application()
    app["bot"] = bot
    app["bot_mode"] = mode
    app.router.add_get("/", serve_index)
    app.router.add_get("/health", health)
    app.router.add_get("/api/me", api_me)
    app.router.add_post("/api/promo", api_promo)
    app.router.add_post("/api/mines/start", api_mines_start)
    app.router.add_post("/api/mines/step", api_mines_step)
    app.router.add_post("/api/mines/cashout", api_mines_cashout)
    app.router.add_post("/api/wheel", api_wheel)
    app.router.add_post("/api/case", api_case)
    app.router.add_post("/api/dice", api_dice)

    webhook_secret = build_webhook_secret(BOT_TOKEN)
    if mode == "webhook":
        webhook_handler = SimpleRequestHandler(
            dispatcher=dp,
            bot=bot,
            secret_token=webhook_secret,
            handle_in_background=False,
        )
        webhook_handler.register(app, path=WEBHOOK_PATH)

    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", PORT)
    await site.start()
    logger.info("WebApp сервер запущен на http://0.0.0.0:%s", PORT)

    try:
        me = await bot.get_me()
        BOT_USERNAME = me.username
        logger.info("Бот авторизован в Telegram: @%s (id=%s)", me.username, me.id)

        if mode == "webhook":
            webhook_url = f"{WEBAPP_URL}{WEBHOOK_PATH}"
            await bot.set_webhook(
                url=webhook_url,
                secret_token=webhook_secret,
                drop_pending_updates=False,
                allowed_updates=dp.resolve_used_update_types(),
            )
            logger.info("Webhook установлен: %s", webhook_url)

            stop_event = asyncio.Event()
            loop = asyncio.get_running_loop()
            for sig in (signal.SIGINT, signal.SIGTERM):
                try:
                    loop.add_signal_handler(sig, stop_event.set)
                except NotImplementedError:
                    pass
            await stop_event.wait()
        else:
            webhook_info = await bot.get_webhook_info()
            if webhook_info.url:
                logger.warning("Обнаружен активный webhook (%s), удаляем перед polling...", webhook_info.url)
            await bot.delete_webhook(drop_pending_updates=True)
            logger.info("Webhook сброшен (drop_pending_updates=True), запускаем polling...")

            await dp.start_polling(bot, close_bot_session=False)
    finally:
        logger.info("Остановка сервера и закрытие сессии бота...")
        await runner.cleanup()
        await bot.session.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("Остановлено пользователем")