import asyncio
import hashlib
import hmac
import html
import json
import logging
import math
import os
import random
import re
import signal
import sqlite3
import ssl
import sys
import time
import urllib.parse
import uuid
from pathlib import Path

from aiohttp import web
from aiogram import Bot, Dispatcher
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    BotCommand,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    MenuButtonWebApp,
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
DATABASE_URL = clean_env("DATABASE_URL")
BOT_MODE = clean_env("BOT_MODE", "auto").lower()
WEBHOOK_PATH = "/webhook"

START_BALANCE = 100.0
REF_BONUS = 25.0
DAILY_COOLDOWN_SEC = 86400
HOUSE_EDGE = 0.96

PROMOCODES = {
    "START50": 50.0,
    "DARK100": 100.0,
    "VIP250": 250.0,
}

MINES_ALLOWED = (2, 3, 5, 10, 15, 20)

WHEEL_SECTORS = [
    {"index": 0, "mult": 0.0, "label": "x0", "color": "#334155", "weight": 26},
    {"index": 1, "mult": 1.2, "label": "x1.2", "color": "#059669", "weight": 22},
    {"index": 2, "mult": 0.5, "label": "x0.5", "color": "#475569", "weight": 18},
    {"index": 3, "mult": 1.8, "label": "x1.8", "color": "#2563eb", "weight": 13},
    {"index": 4, "mult": 0.0, "label": "x0", "color": "#1e293b", "weight": 10},
    {"index": 5, "mult": 2.5, "label": "x2.5", "color": "#7c3aed", "weight": 6},
    {"index": 6, "mult": 1.5, "label": "x1.5", "color": "#0d9488", "weight": 3},
    {"index": 7, "mult": 5.0, "label": "x5", "color": "#d97706", "weight": 2},
]

CASE_TIERS = {
    "start": {
        "id": "start",
        "name": "Базовый",
        "price": 20.0,
        "items": [
            {"label": "x0.2", "mult": 0.2, "rarity": "common", "weight": 30},
            {"label": "x0.8", "mult": 0.8, "rarity": "common", "weight": 28},
            {"label": "x1.2", "mult": 1.2, "rarity": "rare", "weight": 20},
            {"label": "x2.0", "mult": 2.0, "rarity": "epic", "weight": 12},
            {"label": "x4.0", "mult": 4.0, "rarity": "legendary", "weight": 8},
            {"label": "x8.0", "mult": 8.0, "rarity": "legendary", "weight": 2},
        ],
    },
    "pro": {
        "id": "pro",
        "name": "Премиум",
        "price": 50.0,
        "items": [
            {"label": "x0.3", "mult": 0.3, "rarity": "common", "weight": 30},
            {"label": "x0.9", "mult": 0.9, "rarity": "common", "weight": 26},
            {"label": "x1.6", "mult": 1.6, "rarity": "rare", "weight": 22},
            {"label": "x3.0", "mult": 3.0, "rarity": "epic", "weight": 13},
            {"label": "x6.0", "mult": 6.0, "rarity": "legendary", "weight": 7},
            {"label": "x12.0", "mult": 12.0, "rarity": "legendary", "weight": 2},
        ],
    },
    "elite": {
        "id": "elite",
        "name": "Элитный",
        "price": 100.0,
        "items": [
            {"label": "x0.2", "mult": 0.2, "rarity": "common", "weight": 28},
            {"label": "x0.8", "mult": 0.8, "rarity": "common", "weight": 24},
            {"label": "x1.8", "mult": 1.8, "rarity": "rare", "weight": 22},
            {"label": "x3.5", "mult": 3.5, "rarity": "epic", "weight": 15},
            {"label": "x8.0", "mult": 8.0, "rarity": "legendary", "weight": 8},
            {"label": "x20.0", "mult": 20.0, "rarity": "legendary", "weight": 3},
        ],
    },
    "vip": {
        "id": "vip",
        "name": "VIP",
        "price": 150.0,
        "items": [
            {"label": "x0.2", "mult": 0.2, "rarity": "common", "weight": 28},
            {"label": "x0.9", "mult": 0.9, "rarity": "common", "weight": 24},
            {"label": "x2.0", "mult": 2.0, "rarity": "rare", "weight": 22},
            {"label": "x4.0", "mult": 4.0, "rarity": "epic", "weight": 15},
            {"label": "x10.0", "mult": 10.0, "rarity": "legendary", "weight": 8},
            {"label": "x25.0", "mult": 25.0, "rarity": "legendary", "weight": 3},
        ],
    },
    "winter": {
        "id": "winter",
        "name": "Зимний",
        "price": 75.0,
        "items": [
            {"label": "x0.5", "mult": 0.5, "rarity": "common", "weight": 28},
            {"label": "x1.0", "mult": 1.0, "rarity": "common", "weight": 24},
            {"label": "x1.7", "mult": 1.7, "rarity": "rare", "weight": 22},
            {"label": "x3.2", "mult": 3.2, "rarity": "epic", "weight": 14},
            {"label": "x7.5", "mult": 7.5, "rarity": "legendary", "weight": 9},
            {"label": "x15.0", "mult": 15.0, "rarity": "legendary", "weight": 3},
        ],
    },
    "mythic": {
        "id": "mythic",
        "name": "Мифический",
        "price": 250.0,
        "items": [
            {"label": "x0.1", "mult": 0.1, "rarity": "common", "weight": 26},
            {"label": "x0.7", "mult": 0.7, "rarity": "common", "weight": 24},
            {"label": "x2.2", "mult": 2.2, "rarity": "rare", "weight": 22},
            {"label": "x5.0", "mult": 5.0, "rarity": "epic", "weight": 15},
            {"label": "x12.0", "mult": 12.0, "rarity": "legendary", "weight": 9},
            {"label": "x35.0", "mult": 35.0, "rarity": "legendary", "weight": 4},
        ],
    },
}

# ================= БАЗА ДАННЫХ =================
# Поддержка двух режимов:
# - PostgreSQL (если задан DATABASE_URL) — постоянное хранение для Render/Neon/Supabase
# - SQLite (локально, если DATABASE_URL не задан) — удобно для разработки
conn = None
cur = None
DB_MODE = "sqlite"  # "sqlite" | "postgres"


def _pg_url(url: str) -> str:
    # Render/Heroku иногда отдают postgres://, а psycopg ожидает postgresql://
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    return url


class _DBCursor:
    """Тонкая обёртка, чтобы код мог использовать один интерфейс для SQLite и Postgres."""

    def __init__(self, inner, mode: str):
        self._inner = inner
        self._mode = mode

    def _adapt(self, query: str) -> str:
        if self._mode == "postgres":
            # sqlite использует ? плейсхолдеры
            q = query.replace("?", "%s")
            # В Postgres ROUND(double precision, int) не существует.
            # Преобразуем ROUND(expr, 2) -> ROUND((expr)::numeric, 2)::double precision
            q = re.sub(r"ROUND\((.+?),\s*2\)", lambda m: f"ROUND(({m.group(1)})::numeric, 2)::double precision", q, flags=re.IGNORECASE)
            return q
        return query

    def _rollback_if_postgres(self):
        if self._mode != "postgres":
            return
        try:
            # psycopg cursor -> connection.rollback()
            conn_obj = getattr(self._inner, "connection", None)
            if conn_obj is not None:
                conn_obj.rollback()
        except Exception:
            pass

    def execute(self, query: str, params=None):
        q = self._adapt(query)
        try:
            if params is None:
                return self._inner.execute(q)
            return self._inner.execute(q, params)
        except Exception as e:
            # Если предыдущая команда в Postgres упала, транзакция становится aborted.
            # Делаем rollback и один раз повторяем текущий запрос.
            if self._mode == "postgres":
                msg = str(e).lower()
                is_aborted = "infailedsqltransaction" in type(e).__name__.lower() or "current transaction is aborted" in msg
                self._rollback_if_postgres()
                if is_aborted:
                    if params is None:
                        return self._inner.execute(q)
                    return self._inner.execute(q, params)
            raise

    def executemany(self, query: str, seq):
        q = self._adapt(query)
        try:
            return self._inner.executemany(q, seq)
        except Exception as e:
            if self._mode == "postgres":
                msg = str(e).lower()
                is_aborted = "infailedsqltransaction" in type(e).__name__.lower() or "current transaction is aborted" in msg
                self._rollback_if_postgres()
                if is_aborted:
                    return self._inner.executemany(q, seq)
            raise

    def executescript(self, script: str):
        # Только для SQLite
        return self._inner.executescript(script)

    def fetchone(self):
        return self._inner.fetchone()

    def fetchall(self):
        return self._inner.fetchall()

    @property
    def rowcount(self):
        return self._inner.rowcount


class _DBConn:
    def __init__(self, inner, mode: str):
        self._inner = inner
        self._mode = mode

    def cursor(self):
        return _DBCursor(self._inner.cursor(), self._mode)

    def commit(self):
        return self._inner.commit()

    def close(self):
        return self._inner.close()


def init_db() -> None:
    global conn, cur, DB_MODE
    if conn is not None and cur is not None:
        return

    if DATABASE_URL:
        try:
            import psycopg  # type: ignore
            from psycopg.rows import dict_row  # type: ignore
        except Exception as e:
            raise RuntimeError(
                "DATABASE_URL задан, но пакет 'psycopg' не установлен. "
                "Добавьте psycopg[binary] в requirements.txt"
            ) from e

        DB_MODE = "postgres"
        pg_url = _pg_url(DATABASE_URL)
        # На hosted Postgres (Neon/Render/Supabase) обычно нужен SSL.
        connect_kwargs = {"row_factory": dict_row}
        lower = pg_url.lower()
        is_local = "localhost" in lower or "127.0.0.1" in lower or "::1" in lower
        if (not is_local) and ("sslmode=" not in lower):
            connect_kwargs["sslmode"] = "require"
        raw_conn = psycopg.connect(pg_url, **connect_kwargs)
        raw_conn.autocommit = False
        conn = _DBConn(raw_conn, DB_MODE)
        cur = conn.cursor()
        _init_schema_postgres()
        conn.commit()
        logger.info("PostgreSQL база инициализирована (DATABASE_URL)")
        return

    # Fallback: локальный SQLite
    DB_MODE = "sqlite"
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    raw_conn = sqlite3.connect(DB_PATH, check_same_thread=False, timeout=30.0)
    raw_conn.row_factory = sqlite3.Row
    conn = _DBConn(raw_conn, DB_MODE)
    cur = conn.cursor()
    cur.execute("PRAGMA journal_mode=WAL;")
    cur.execute("PRAGMA busy_timeout=5000;")
    _init_schema_sqlite()
    conn.commit()
    logger.info("SQLite база инициализирована: %s", DB_PATH)


def _init_schema_sqlite() -> None:
    cur.executescript("""
CREATE TABLE IF NOT EXISTS users (
    user_id INTEGER PRIMARY KEY,
    username TEXT,
    first_name TEXT,
    referrer_id INTEGER,
    balance REAL DEFAULT 100.0,
    games_played INTEGER DEFAULT 0,
    total_wagered REAL DEFAULT 0.0,
    total_won REAL DEFAULT 0.0,
    best_win REAL DEFAULT 0.0,
    last_daily_at INTEGER DEFAULT 0,
    daily_streak INTEGER DEFAULT 0,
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

CREATE TABLE IF NOT EXISTS history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER,
    game TEXT,
    bet REAL,
    mult REAL,
    win REAL,
    delta REAL,
    details TEXT,
    created_at INTEGER
);

CREATE INDEX IF NOT EXISTS idx_history_user_id ON history(user_id, id DESC);
CREATE INDEX IF NOT EXISTS idx_history_created ON history(id DESC);
""")

    existing_cols = {row["name"] for row in cur.execute("PRAGMA table_info(users)").fetchall()}
    migrations = [
        ("total_wagered", "REAL DEFAULT 0.0"),
        ("total_won", "REAL DEFAULT 0.0"),
        ("best_win", "REAL DEFAULT 0.0"),
        ("last_daily_at", "INTEGER DEFAULT 0"),
        ("daily_streak", "INTEGER DEFAULT 0"),
    ]
    for col_name, col_def in migrations:
        if col_name not in existing_cols:
            cur.execute(f"ALTER TABLE users ADD COLUMN {col_name} {col_def}")


def _init_schema_postgres() -> None:
    # Совместимая схема для Postgres. Типы DOUBLE PRECISION/BIGINT подходят для наших объёмов.
    statements = [
        """
        CREATE TABLE IF NOT EXISTS users (
            user_id BIGINT PRIMARY KEY,
            username TEXT,
            first_name TEXT,
            referrer_id BIGINT,
            balance DOUBLE PRECISION DEFAULT 100.0,
            games_played INTEGER DEFAULT 0,
            total_wagered DOUBLE PRECISION DEFAULT 0.0,
            total_won DOUBLE PRECISION DEFAULT 0.0,
            best_win DOUBLE PRECISION DEFAULT 0.0,
            last_daily_at BIGINT DEFAULT 0,
            daily_streak INTEGER DEFAULT 0,
            created_at BIGINT
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS used_promos (
            user_id BIGINT,
            code TEXT,
            used_at BIGINT,
            PRIMARY KEY (user_id, code)
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS mines_games (
            game_id TEXT PRIMARY KEY,
            user_id BIGINT,
            bet DOUBLE PRECISION,
            mines_count INTEGER,
            bombs_json TEXT,
            opened_json TEXT,
            active INTEGER DEFAULT 1
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS history (
            id BIGSERIAL PRIMARY KEY,
            user_id BIGINT,
            game TEXT,
            bet DOUBLE PRECISION,
            mult DOUBLE PRECISION,
            win DOUBLE PRECISION,
            delta DOUBLE PRECISION,
            details TEXT,
            created_at BIGINT
        )
        """,
        "CREATE INDEX IF NOT EXISTS idx_history_user_id ON history(user_id, id DESC)",
        "CREATE INDEX IF NOT EXISTS idx_history_created ON history(id DESC)",
    ]
    for stmt in statements:
        cur.execute(stmt)

    # Миграции на случай старой схемы
    migrations = [
        ("total_wagered", "DOUBLE PRECISION DEFAULT 0.0"),
        ("total_won", "DOUBLE PRECISION DEFAULT 0.0"),
        ("best_win", "DOUBLE PRECISION DEFAULT 0.0"),
        ("last_daily_at", "BIGINT DEFAULT 0"),
        ("daily_streak", "INTEGER DEFAULT 0"),
    ]
    for col_name, col_def in migrations:
        cur.execute(
            f"ALTER TABLE users ADD COLUMN IF NOT EXISTS {col_name} {col_def}"
        )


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
    now = int(time.time())
    cur.execute(
        """
        INSERT INTO users (
            user_id, username, first_name, referrer_id, balance,
            games_played, total_wagered, total_won, best_win,
            last_daily_at, daily_streak, created_at
        )
        VALUES (?, ?, ?, ?, ?, 0, 0.0, 0.0, 0.0, 0, 0, ?)
        """,
        (user_id, username, first_name, valid_ref, START_BALANCE, now),
    )
    if valid_ref:
        cur.execute("UPDATE users SET balance = balance + ? WHERE user_id = ?", (REF_BONUS, valid_ref))
        cur.execute(
            "INSERT INTO history (user_id, game, bet, mult, win, delta, details, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (valid_ref, "referral", 0.0, 1.0, REF_BONUS, REF_BONUS, f"Бонус за друга #{user_id}", now),
        )
    conn.commit()
    cur.execute("SELECT * FROM users WHERE user_id = ?", (user_id,))
    return dict(cur.fetchone())


def get_ref_count(user_id: int) -> int:
    init_db()
    cur.execute("SELECT COUNT(*) AS cnt FROM users WHERE referrer_id = ?", (user_id,))
    return int(cur.fetchone()["cnt"])


def get_user_balance(user_id: int) -> float:
    cur.execute("SELECT balance FROM users WHERE user_id = ?", (user_id,))
    row = cur.fetchone()
    if not row:
        return 0.0
    return round(float(row["balance"]), 2)


def find_transfer_target(identifier: str):
    raw = str(identifier or "").strip()
    if not raw:
        return None
    # @username
    if raw.startswith("@"):
        uname = raw[1:].strip().lower()
        if not uname:
            return None
        cur.execute("SELECT user_id, username, first_name, balance FROM users WHERE LOWER(username) = ?", (uname,))
        return cur.fetchone()
    # tg://user?id=123 or plain id
    m = re.search(r"(\d{5,})", raw)
    if m:
        uid = int(m.group(1))
        cur.execute("SELECT user_id, username, first_name, balance FROM users WHERE user_id = ?", (uid,))
        return cur.fetchone()
    # username without @
    uname = raw.lower()
    cur.execute("SELECT user_id, username, first_name, balance FROM users WHERE LOWER(username) = ?", (uname,))
    return cur.fetchone()


def is_admin_user(user_row) -> bool:
    if not user_row:
        return False
    uname = str(user_row.get("username") or "").strip().lower()
    return uname == "dimadidim"


def record_game_round(
    user_id: int,
    game: str,
    bet: float,
    mult: float,
    win: float,
    details: str = "",
    apply_balance_delta: bool = True,
    increment_games: bool = True,
) -> float:
    """Обновляет баланс/статистику пользователя и записывает раунд в историю."""
    delta = round(win - bet, 2)
    now = int(time.time())
    if apply_balance_delta:
        cur.execute(
            """
            UPDATE users
            SET balance = ROUND(balance + ?, 2),
                games_played = games_played + ?,
                total_wagered = ROUND(total_wagered + ?, 2),
                total_won = ROUND(total_won + ?, 2),
                best_win = CASE WHEN best_win >= ? THEN best_win ELSE ? END
            WHERE user_id = ?
            """,
            (delta, 1 if increment_games else 0, bet, win, win, win, user_id),
        )
    else:
        cur.execute(
            """
            UPDATE users
            SET games_played = games_played + ?,
                total_wagered = ROUND(total_wagered + ?, 2),
                total_won = ROUND(total_won + ?, 2),
                best_win = CASE WHEN best_win >= ? THEN best_win ELSE ? END
            WHERE user_id = ?
            """,
            (1 if increment_games else 0, bet, win, win, win, user_id),
        )
    cur.execute(
        """
        INSERT INTO history (user_id, game, bet, mult, win, delta, details, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (user_id, game, round(bet, 2), round(mult, 2), round(win, 2), delta, details, now),
    )
    conn.commit()
    return get_user_balance(user_id)


def get_active_mines_state(user_id: int) -> dict | None:
    # Для PostgreSQL нет rowid, используем game_id (hex uuid) как стабильный порядок вставки.
    order_col = "rowid" if DB_MODE == "sqlite" else "game_id"
    cur.execute(
        f"SELECT * FROM mines_games WHERE user_id = ? AND active = 1 ORDER BY {order_col} DESC LIMIT 1",
        (user_id,),
    )
    game = cur.fetchone()
    if not game:
        return None
    opened = json.loads(game["opened_json"])
    mines_cnt = int(game["mines_count"])
    bet = float(game["bet"])
    mult = mines_multiplier(len(opened), mines_cnt)
    next_mult = mines_multiplier(len(opened) + 1, mines_cnt)
    return {
        "game_id": game["game_id"],
        "bet": round(bet, 2),
        "mines": mines_cnt,
        "opened": opened,
        "multiplier": mult,
        "payout": round(bet * mult, 2),
        "next_multiplier": next_mult,
        "next_payout": round(bet * next_mult, 2),
    }


def get_live_feed(limit: int = 12) -> list[dict]:
    rows = cur.execute(
        """
        SELECT h.game, h.bet, h.mult, h.win, h.created_at, u.first_name, u.username
        FROM history h
        JOIN users u ON u.user_id = h.user_id
        WHERE h.game IN ('mines', 'wheel', 'case', 'dice', 'rocket') AND h.win > 0
        ORDER BY h.id DESC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()
    result = []
    for r in rows:
        raw_name = r["username"] or r["first_name"] or "Игрок"
        masked = (raw_name[:2] + "***") if len(raw_name) > 2 else (raw_name + "***")
        result.append({
            "player": masked,
            "game": r["game"],
            "bet": round(float(r["bet"]), 2),
            "mult": round(float(r["mult"]), 2),
            "win": round(float(r["win"]), 2),
            "created_at": int(r["created_at"]),
        })
    return result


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
    try:
        return json.loads(user_raw)
    except json.JSONDecodeError:
        return None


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


async def parse_json_body(request: web.Request) -> dict | None:
    try:
        data = await request.json()
        return data if isinstance(data, dict) else {}
    except Exception:
        return None


def parse_bet(body: dict, balance: float, min_bet: float = 1.0) -> tuple[float | None, str | None]:
    try:
        bet = round(float(body.get("bet", 0)), 2)
    except (TypeError, ValueError):
        return None, "Некорректная сумма ставки"
    if not math.isfinite(bet) or bet < min_bet:
        return None, f"Минимальная ставка: {min_bet:.2f}"
    if bet > balance:
        return None, "Недостаточно средств на балансе"
    return bet, None


# ================= TELEGRAM БОТ =================
dp = Dispatcher()
bot: Bot | None = None
BOT_USERNAME: str | None = None


def build_main_keyboard(bot_username: str | None, user_id: int) -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(text="Открыть ManyUP", web_app=WebAppInfo(url=WEBAPP_URL))]
    ]
    if bot_username:
        ref_url = f"https://t.me/{bot_username}?start={user_id}"
        share_url = (
            "https://t.me/share/url?"
            + urllib.parse.urlencode({"url": ref_url, "text": "Заходи в ManyUP — бонус 100 ₽ на старте"})
        )
        rows.append([InlineKeyboardButton(text="Пригласить друга (+25 ₽)", url=share_url)])
    return InlineKeyboardMarkup(inline_keyboard=rows)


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
        refs = get_ref_count(user_id)
        kb = build_main_keyboard(BOT_USERNAME, user_id)

        await message.answer(
            f"Привет, <b>{safe_name}</b>.\n\n"
            f"Баланс: <b>{user['balance']:.2f} ₽</b>\n"
            f"Игр сыграно: <b>{user['games_played']}</b> | Друзей: <b>{refs}</b>\n\n"
            f"Стартовый промокод: <code>START50</code>",
            reply_markup=kb,
            parse_mode="HTML",
        )
        logger.info("Ответ на /start отправлен: user_id=%s webapp_url=%s", user_id, WEBAPP_URL)
    except Exception:
        logger.exception("Ошибка при обработке /start для user_id=%s", user_id)


@dp.message(Command("balance"))
async def cmd_balance(message: Message):
    if not message.from_user:
        return
    user = get_or_create_user(
        user_id=message.from_user.id,
        username=message.from_user.username or "",
        first_name=message.from_user.first_name or "Игрок",
    )
    refs = get_ref_count(user["user_id"])
    kb = build_main_keyboard(BOT_USERNAME, user["user_id"])
    await message.answer(
        f"<b>Профиль</b>\n\n"
        f"Баланс: <b>{user['balance']:.2f} ₽</b>\n"
        f"Игр сыграно: <b>{user['games_played']}</b>\n"
        f"Макс. выигрыш: <b>{float(user.get('best_win') or 0):.2f} ₽</b>\n"
        f"Рефералов: <b>{refs}</b>",
        reply_markup=kb,
        parse_mode="HTML",
    )


@dp.message(Command("bonus"))
async def cmd_bonus(message: Message):
    if not message.from_user:
        return
    kb = build_main_keyboard(BOT_USERNAME, message.from_user.id)
    await message.answer(
        "<b>Промокоды и бонусы</b>\n\n"
        "• <code>START50</code> (+50 ₽)\n"
        "• <code>DARK100</code> (+100 ₽)\n"
        "• <code>VIP250</code> (+250 ₽)\n\n"
        "Ежедневный бонус доступен каждые 24 часа в разделе «Бонусы».",
        reply_markup=kb,
        parse_mode="HTML",
    )


# ================= API ДЛЯ MINI APP =================
@web.middleware
async def error_middleware(request, handler):
    try:
        resp = await handler(request)
        return resp
    except web.HTTPException:
        # Для API возвращаем JSON вместо дефолтного HTML от aiohttp
        raise
    except Exception as e:
        logger.exception("Unhandled error on %s %s", request.method, request.path)
        try:
            if conn is not None:
                # Сбрасываем aborted transaction (важно для PostgreSQL), чтобы следующие запросы не падали.
                conn.rollback()
        except Exception:
            pass
        # Возвращаем JSON, чтобы фронт не падал на JSON.parse при 500 от aiohttp
        return web.json_response({"ok": False, "error": f"Server error: {type(e).__name__}: {str(e)[:180]}"}, status=500)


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
        "db_mode": DB_MODE,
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

    now = int(time.time())
    last_daily = int(user.get("last_daily_at") or 0)
    elapsed = now - last_daily
    next_daily_in = max(0, DAILY_COOLDOWN_SEC - elapsed) if last_daily else 0
    streak = int(user.get("daily_streak") or 0)
    if last_daily and elapsed > DAILY_COOLDOWN_SEC * 2:
        streak = 0
    next_bonus = min(50.0, 15.0 + streak * 5.0)

    return web.json_response({
        "ok": True,
        "user": {
            "user_id": user["user_id"],
            "username": user["username"],
            "first_name": user["first_name"],
            "balance": round(float(user["balance"]), 2),
            "games_played": int(user["games_played"]),
            "total_wagered": round(float(user.get("total_wagered") or 0), 2),
            "total_won": round(float(user.get("total_won") or 0), 2),
            "best_win": round(float(user.get("best_win") or 0), 2),
            "referrals": get_ref_count(user["user_id"]),
            "ref_link": f"https://t.me/{username}?start={user['user_id']}",
            "daily_ready": next_daily_in == 0,
            "daily_in": next_daily_in,
            "daily_streak": streak,
            "daily_reward": next_bonus,
            "is_admin": is_admin_user(user),
        },
        "active_mines": get_active_mines_state(user["user_id"]),
        "wheel_sectors": [{"index": s["index"], "mult": s["mult"], "label": s["label"], "color": s["color"]} for s in WHEEL_SECTORS],
        "cases": {
            k: {"id": v["id"], "name": v["name"], "price": v["price"], "items": [{"label": i["label"], "mult": i["mult"], "rarity": i["rarity"]} for i in v["items"]]}
            for k, v in CASE_TIERS.items()
        },
        "live": get_live_feed(12),
    })


async def api_daily(request: web.Request):
    user = auth_user(request)
    if not user:
        return web.json_response({"ok": False, "error": "Ошибка авторизации"}, status=401)

    now = int(time.time())
    last_daily = int(user.get("last_daily_at") or 0)
    elapsed = now - last_daily
    if last_daily and elapsed < DAILY_COOLDOWN_SEC:
        rem = DAILY_COOLDOWN_SEC - elapsed
        return web.json_response({"ok": False, "error": "Бонус уже получен, приходите позже", "daily_in": rem}, status=400)

    streak = int(user.get("daily_streak") or 0)
    if last_daily and elapsed > DAILY_COOLDOWN_SEC * 2:
        streak = 0
    reward = min(50.0, 15.0 + streak * 5.0)
    new_streak = streak + 1

    cur.execute(
        "UPDATE users SET balance = ROUND(balance + ?, 2), last_daily_at = ?, daily_streak = ? WHERE user_id = ?",
        (reward, now, new_streak, user["user_id"]),
    )
    cur.execute(
        "INSERT INTO history (user_id, game, bet, mult, win, delta, details, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (user["user_id"], "daily", 0.0, 1.0, reward, reward, f"Ежедневный бонус (день {new_streak})", now),
    )
    conn.commit()

    return web.json_response({
        "ok": True,
        "reward": reward,
        "streak": new_streak,
        "daily_in": DAILY_COOLDOWN_SEC,
        "balance": get_user_balance(user["user_id"]),
    })


async def api_promo(request: web.Request):
    user = auth_user(request)
    if not user:
        return web.json_response({"ok": False, "error": "Ошибка авторизации"}, status=401)

    body = await parse_json_body(request)
    if body is None:
        return web.json_response({"ok": False, "error": "Неверный формат запроса"}, status=400)

    code = str(body.get("code", "")).strip().upper()
    if code not in PROMOCODES:
        return web.json_response({"ok": False, "error": "Промокод не найден"}, status=400)

    cur.execute("SELECT 1 FROM used_promos WHERE user_id = ? AND code = ?", (user["user_id"], code))
    if cur.fetchone():
        return web.json_response({"ok": False, "error": "Этот промокод уже активирован"}, status=400)

    bonus = PROMOCODES[code]
    now = int(time.time())
    cur.execute("INSERT INTO used_promos (user_id, code, used_at) VALUES (?, ?, ?)", (user["user_id"], code, now))
    cur.execute("UPDATE users SET balance = ROUND(balance + ?, 2) WHERE user_id = ?", (bonus, user["user_id"]))
    cur.execute(
        "INSERT INTO history (user_id, game, bet, mult, win, delta, details, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (user["user_id"], "promo", 0.0, 1.0, bonus, bonus, f"Промокод {code}", now),
    )
    conn.commit()

    return web.json_response({"ok": True, "bonus": bonus, "balance": get_user_balance(user["user_id"])})


async def api_history(request: web.Request):
    user = auth_user(request)
    if not user:
        return web.json_response({"ok": False, "error": "Ошибка авторизации"}, status=401)

    rows = cur.execute(
        """
        SELECT game, bet, mult, win, delta, details, created_at
        FROM history
        WHERE user_id = ?
        ORDER BY id DESC
        LIMIT 25
        """,
        (user["user_id"],),
    ).fetchall()
    return web.json_response({
        "ok": True,
        "items": [dict(r) for r in rows],
        "live": get_live_feed(12),
    })


async def api_leaderboard(request: web.Request):
    user = auth_user(request)
    if not user:
        return web.json_response({"ok": False, "error": "Ошибка авторизации"}, status=401)

    rows = cur.execute(
        """
        SELECT user_id, username, first_name, balance, games_played, best_win
        FROM users
        ORDER BY balance DESC, best_win DESC
        LIMIT 15
        """
    ).fetchall()
    top = []
    for idx, r in enumerate(rows, start=1):
        name = f"@{r['username']}" if r["username"] else (r["first_name"] or f"ID {r['user_id']}")
        top.append({
            "rank": idx,
            "is_me": int(r["user_id"]) == int(user["user_id"]),
            "name": name,
            "balance": round(float(r["balance"]), 2),
            "games_played": int(r["games_played"]),
            "best_win": round(float(r["best_win"] or 0), 2),
        })

    rank_row = cur.execute(
        "SELECT COUNT(*) + 1 AS rk FROM users WHERE balance > ?",
        (user["balance"],),
    ).fetchone()
    return web.json_response({
        "ok": True,
        "my_rank": int(rank_row["rk"]),
        "top": top,
    })


# --- MINES ---
def mines_multiplier(opened: int, bombs: int) -> float:
    if opened <= 0:
        return 1.0
    if opened > 25 - bombs:
        opened = 25 - bombs
    mult = 1.0
    for step in range(opened):
        mult *= (25 - step) / (25 - bombs - step)
    return round(mult * HOUSE_EDGE, 2)


async def api_mines_start(request: web.Request):
    user = auth_user(request)
    if not user:
        return web.json_response({"ok": False, "error": "Ошибка авторизации"}, status=401)

    body = await parse_json_body(request)
    if body is None:
        return web.json_response({"ok": False, "error": "Неверный формат запроса"}, status=400)

    bet, err = parse_bet(body, float(user["balance"]))
    if err:
        return web.json_response({"ok": False, "error": err}, status=400)

    try:
        bombs_count = int(body.get("mines", 3))
    except (TypeError, ValueError):
        bombs_count = 3
    if bombs_count not in MINES_ALLOWED:
        return web.json_response({"ok": False, "error": f"Допустимо мин: {', '.join(map(str, MINES_ALLOWED))}"}, status=400)

    # Закрываем прошлую активную игру, если осталась незавершённой без ходов или брошена
    cur.execute("UPDATE mines_games SET active = 0 WHERE user_id = ? AND active = 1", (user["user_id"],))

    bombs = sorted(random.sample(range(25), bombs_count))
    game_id = uuid.uuid4().hex
    cur.execute(
        "UPDATE users SET balance = ROUND(balance - ?, 2), games_played = games_played + 1, total_wagered = ROUND(total_wagered + ?, 2) WHERE user_id = ?",
        (bet, bet, user["user_id"]),
    )
    cur.execute(
        "INSERT INTO mines_games (game_id, user_id, bet, mines_count, bombs_json, opened_json, active) VALUES (?, ?, ?, ?, ?, '[]', 1)",
        (game_id, user["user_id"], bet, bombs_count, json.dumps(bombs)),
    )
    conn.commit()

    next_mult = mines_multiplier(1, bombs_count)
    return web.json_response({
        "ok": True,
        "game_id": game_id,
        "mines": bombs_count,
        "bet": bet,
        "next_multiplier": next_mult,
        "next_payout": round(bet * next_mult, 2),
        "balance": get_user_balance(user["user_id"]),
    })


async def api_mines_step(request: web.Request):
    user = auth_user(request)
    if not user:
        return web.json_response({"ok": False, "error": "Ошибка авторизации"}, status=401)

    body = await parse_json_body(request)
    if body is None:
        return web.json_response({"ok": False, "error": "Неверный формат запроса"}, status=400)

    game_id = str(body.get("game_id", ""))
    try:
        cell = int(body.get("cell", -1))
    except (TypeError, ValueError):
        cell = -1

    cur.execute("SELECT * FROM mines_games WHERE game_id = ? AND user_id = ? AND active = 1", (game_id, user["user_id"]))
    game = cur.fetchone()
    if not game or cell < 0 or cell >= 25:
        return web.json_response({"ok": False, "error": "Игра не найдена"}, status=400)

    bombs = json.loads(game["bombs_json"])
    opened = json.loads(game["opened_json"])
    if cell in opened:
        return web.json_response({"ok": False, "error": "Клетка уже открыта"}, status=400)

    bet = float(game["bet"])
    mines_cnt = int(game["mines_count"])

    if cell in bombs:
        cur.execute("UPDATE mines_games SET active = 0 WHERE game_id = ?", (game_id,))
        new_bal = record_game_round(
            user_id=user["user_id"],
            game="mines",
            bet=bet,
            mult=0.0,
            win=0.0,
            details=f"{mines_cnt} мин • взрыв на {len(opened) + 1} ходе",
            apply_balance_delta=False,
            increment_games=False,
        )
        return web.json_response({
            "ok": True,
            "status": "boom",
            "bombs": bombs,
            "opened": opened,
            "balance": new_bal,
        })

    opened.append(cell)
    mult = mines_multiplier(len(opened), mines_cnt)
    payout = round(bet * mult, 2)

    # Авто-кэшаут, если открыты все безопасные клетки
    if len(opened) >= 25 - mines_cnt:
        cur.execute("UPDATE mines_games SET opened_json = ?, active = 0 WHERE game_id = ?", (json.dumps(opened), game_id))
        cur.execute("UPDATE users SET balance = ROUND(balance + ?, 2) WHERE user_id = ?", (payout, user["user_id"]))
        new_bal = record_game_round(
            user_id=user["user_id"],
            game="mines",
            bet=bet,
            mult=mult,
            win=payout,
            details=f"{mines_cnt} мин • фулл-клир x{mult:.2f}",
            apply_balance_delta=False,
            increment_games=False,
        )
        return web.json_response({
            "ok": True,
            "status": "auto_cashout",
            "opened": opened,
            "bombs": bombs,
            "multiplier": mult,
            "win": payout,
            "balance": new_bal,
        })

    cur.execute("UPDATE mines_games SET opened_json = ? WHERE game_id = ?", (json.dumps(opened), game_id))
    conn.commit()

    next_mult = mines_multiplier(len(opened) + 1, mines_cnt)
    return web.json_response({
        "ok": True,
        "status": "safe",
        "opened": opened,
        "multiplier": mult,
        "payout": payout,
        "next_multiplier": next_mult,
        "next_payout": round(bet * next_mult, 2),
    })


async def api_mines_cashout(request: web.Request):
    user = auth_user(request)
    if not user:
        return web.json_response({"ok": False, "error": "Ошибка авторизации"}, status=401)

    body = await parse_json_body(request)
    if body is None:
        return web.json_response({"ok": False, "error": "Неверный формат запроса"}, status=400)

    game_id = str(body.get("game_id", ""))
    cur.execute("SELECT * FROM mines_games WHERE game_id = ? AND user_id = ? AND active = 1", (game_id, user["user_id"]))
    game = cur.fetchone()
    if not game:
        return web.json_response({"ok": False, "error": "Активная игра не найдена"}, status=400)

    opened = json.loads(game["opened_json"])
    if not opened:
        return web.json_response({"ok": False, "error": "Откройте хотя бы одну клетку"}, status=400)

    bombs = json.loads(game["bombs_json"])
    bet = float(game["bet"])
    mines_cnt = int(game["mines_count"])
    mult = mines_multiplier(len(opened), mines_cnt)
    win = round(bet * mult, 2)

    cur.execute("UPDATE mines_games SET active = 0 WHERE game_id = ?", (game_id,))
    cur.execute("UPDATE users SET balance = ROUND(balance + ?, 2) WHERE user_id = ?", (win, user["user_id"]))
    new_bal = record_game_round(
        user_id=user["user_id"],
        game="mines",
        bet=bet,
        mult=mult,
        win=win,
        details=f"{mines_cnt} мин • {len(opened)} кл. (x{mult:.2f})",
        apply_balance_delta=False,
        increment_games=False,
    )

    return web.json_response({
        "ok": True,
        "win": win,
        "multiplier": mult,
        "bombs": bombs,
        "balance": new_bal,
    })


# --- WHEEL ---
async def api_wheel(request: web.Request):
    user = auth_user(request)
    if not user:
        return web.json_response({"ok": False, "error": "Ошибка авторизации"}, status=401)

    body = await parse_json_body(request)
    if body is None:
        return web.json_response({"ok": False, "error": "Неверный формат запроса"}, status=400)

    bet, err = parse_bet(body, float(user["balance"]))
    if err:
        return web.json_response({"ok": False, "error": err}, status=400)

    pick = random.choices(WHEEL_SECTORS, weights=[s["weight"] for s in WHEEL_SECTORS], k=1)[0]
    win = round(bet * pick["mult"], 2)
    new_bal = record_game_round(
        user_id=user["user_id"],
        game="wheel",
        bet=bet,
        mult=pick["mult"],
        win=win,
        details=f"Сектор {pick['label']}",
    )

    return web.json_response({
        "ok": True,
        "sector": pick["index"],
        "mult": pick["mult"],
        "label": pick["label"],
        "win": win,
        "balance": new_bal,
    })


# --- CASE ---
async def api_case(request: web.Request):
    user = auth_user(request)
    if not user:
        return web.json_response({"ok": False, "error": "Ошибка авторизации"}, status=401)

    body = await parse_json_body(request)
    tier_id = str((body or {}).get("tier", "start")).lower()
    tier = CASE_TIERS.get(tier_id)
    if not tier:
        return web.json_response({"ok": False, "error": "Неизвестный тип кейса"}, status=400)

    price = float(tier["price"])
    if float(user["balance"]) < price:
        return web.json_response({"ok": False, "error": f"Недостаточно средств (нужно {price:.2f})"}, status=400)

    items = tier["items"]
    drop = random.choices(items, weights=[i["weight"] for i in items], k=1)[0]
    win = round(price * drop["mult"], 2)
    new_bal = record_game_round(
        user_id=user["user_id"],
        game="case",
        bet=price,
        mult=drop["mult"],
        win=win,
        details=f"{tier['name']} • {drop['label']}",
    )

    return web.json_response({
        "ok": True,
        "tier": tier_id,
        "price": price,
        "drop": {"label": drop["label"], "mult": drop["mult"], "rarity": drop["rarity"]},
        "win": win,
        "balance": new_bal,
    })


# --- ADMIN ---
async def api_admin_grant(request: web.Request):
    admin = auth_user(request)
    if not admin:
        return web.json_response({"ok": False, "error": "Ошибка авторизации"}, status=401)
    if not is_admin_user(admin):
        return web.json_response({"ok": False, "error": "Нет доступа"}, status=403)

    body = await parse_json_body(request)
    if body is None:
        return web.json_response({"ok": False, "error": "Некорректный формат данных"}, status=400)

    to_raw = str(body.get("to", "")).strip()
    try:
        amount = round(float(body.get("amount", 0)), 2)
    except (TypeError, ValueError):
        amount = 0.0
    comment = str(body.get("comment", "")).strip()[:120]

    if not to_raw:
        return web.json_response({"ok": False, "error": "Укажи получателя (@username или ID)"}, status=400)
    if amount <= 0:
        return web.json_response({"ok": False, "error": "Сумма должна быть больше 0"}, status=400)
    if amount > 1000000:
        return web.json_response({"ok": False, "error": "Слишком большая сумма"}, status=400)

    target = find_transfer_target(to_raw)
    if not target:
        return web.json_response({"ok": False, "error": "Пользователь не найден. Он должен хотя бы раз открыть бота."}, status=404)

    now = int(time.time())
    cur.execute(
        "UPDATE users SET balance = ROUND(balance + ?, 2) WHERE user_id = ?",
        (amount, int(target["user_id"])),
    )
    target_name = ("@" + target["username"]) if target.get("username") else (target.get("first_name") or str(target["user_id"]))
    details = f"Админ-выдача {amount:.2f} ₽ для {target_name}"
    if comment:
        details += f" • {comment}"

    cur.execute(
        "INSERT INTO history (user_id, game, bet, mult, win, delta, details, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (int(target["user_id"]), "admin_grant", 0.0, 1.0, amount, amount, details, now),
    )
    conn.commit()

    cur.execute("SELECT balance FROM users WHERE user_id = ?", (int(target["user_id"]),))
    row = cur.fetchone()
    target_balance = round(float(row["balance"]), 2) if row else 0.0

    # Если админ выдал сам себе - обновим его баланс в ответе админки тоже
    admin_balance = get_user_balance(int(admin["user_id"]))

    return web.json_response({
        "ok": True,
        "amount": amount,
        "to": {"user_id": int(target["user_id"]), "name": target_name, "balance": target_balance},
        "admin_balance": admin_balance,
    })


# --- TRANSFER ---
async def api_transfer(request: web.Request):
    user = auth_user(request)
    if not user:
        return web.json_response({"ok": False, "error": "Ошибка авторизации"}, status=401)

    body = await parse_json_body(request)
    if body is None:
        return web.json_response({"ok": False, "error": "Некорректный формат данных"}, status=400)

    to_raw = str(body.get("to", "")).strip()
    try:
        amount = round(float(body.get("amount", 0)), 2)
    except (TypeError, ValueError):
        amount = 0.0

    if not to_raw:
        return web.json_response({"ok": False, "error": "Укажи получателя (@username или ID)"}, status=400)
    if amount < 1:
        return web.json_response({"ok": False, "error": "Минимальная сумма перевода: 1 ₽"}, status=400)
    if amount > 100000:
        return web.json_response({"ok": False, "error": "Слишком большая сумма"}, status=400)
    if float(user["balance"]) < amount:
        return web.json_response({"ok": False, "error": "Недостаточно средств"}, status=400)

    target = find_transfer_target(to_raw)
    if not target:
        return web.json_response({"ok": False, "error": "Пользователь не найден. Он должен хотя бы раз открыть бота."}, status=404)
    if int(target["user_id"]) == int(user["user_id"]):
        return web.json_response({"ok": False, "error": "Нельзя переводить самому себе"}, status=400)

    # Свежий баланс отправителя
    cur.execute("SELECT balance FROM users WHERE user_id = ?", (user["user_id"],))
    sender_row = cur.fetchone()
    if not sender_row:
        return web.json_response({"ok": False, "error": "Пользователь не найден"}, status=400)
    sender_balance = round(float(sender_row["balance"]), 2)
    if sender_balance < amount:
        return web.json_response({"ok": False, "error": "Недостаточно средств"}, status=400)

    now = int(time.time())
    # Списываем с проверкой баланса
    cur.execute(
        "UPDATE users SET balance = ROUND(balance - ?, 2) WHERE user_id = ? AND balance >= ?",
        (amount, user["user_id"], amount),
    )
    cur.execute("SELECT balance FROM users WHERE user_id = ?", (user["user_id"],))
    after_row = cur.fetchone()
    sender_new_balance = round(float(after_row["balance"]), 2) if after_row else sender_balance
    if sender_new_balance > round(sender_balance - amount + 0.01, 2):
        conn.rollback()
        return web.json_response({"ok": False, "error": "Не удалось выполнить перевод. Попробуй ещё раз."}, status=400)

    # Зачисляем получателю
    cur.execute(
        "UPDATE users SET balance = ROUND(balance + ?, 2) WHERE user_id = ?",
        (amount, int(target["user_id"])),
    )

    target_name = ("@" + target["username"]) if target.get("username") else (target.get("first_name") or str(target["user_id"]))
    sender_name = ("@" + user["username"]) if user.get("username") else (user.get("first_name") or str(user["user_id"]))

    cur.execute(
        "INSERT INTO history (user_id, game, bet, mult, win, delta, details, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (user["user_id"], "transfer_out", amount, 1.0, 0.0, -amount, f"Перевод для {target_name}", now),
    )
    cur.execute(
        "INSERT INTO history (user_id, game, bet, mult, win, delta, details, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (int(target["user_id"]), "transfer_in", 0.0, 1.0, amount, amount, f"Перевод от {sender_name}", now),
    )
    conn.commit()

    return web.json_response({
        "ok": True,
        "balance": sender_new_balance,
        "amount": amount,
        "to": {"user_id": int(target["user_id"]), "name": target_name},
    })


# --- DICE ---
async def api_dice(request: web.Request):
    user = auth_user(request)
    if not user:
        return web.json_response({"ok": False, "error": "Ошибка авторизации"}, status=401)

    body = await parse_json_body(request)
    if body is None:
        return web.json_response({"ok": False, "error": "Неверный формат запроса"}, status=400)

    bet, err = parse_bet(body, float(user["balance"]))
    if err:
        return web.json_response({"ok": False, "error": err}, status=400)

    mode = str(body.get("mode", "under")).lower()
    if mode == "low":
        mode = "under"
    elif mode == "high":
        mode = "over"

    try:
        chance = int(body.get("chance", 50))
    except (TypeError, ValueError):
        chance = 50

    if mode not in ("under", "over") or chance < 5 or chance > 95:
        return web.json_response({"ok": False, "error": "Шанс должен быть от 5% до 95%"}, status=400)

    roll = round(random.uniform(0.01, 100.00), 2)
    if mode == "under":
        target = float(chance)
        won = roll <= target
        cond_text = f"< {target:.0f}"
    else:
        target = float(100 - chance)
        won = roll > target
        cond_text = f"> {target:.0f}"

    mult = round((96.0 / chance), 2)
    win = round(bet * mult, 2) if won else 0.0
    new_bal = record_game_round(
        user_id=user["user_id"],
        game="dice",
        bet=bet,
        mult=mult if won else 0.0,
        win=win,
        details=f"{cond_text} ({chance}%) • вып. {roll:.2f}",
    )

    return web.json_response({
        "ok": True,
        "roll": roll,
        "target": target,
        "chance": chance,
        "mode": mode,
        "mult": mult,
        "won": won,
        "win": win,
        "balance": new_bal,
    })


# --- ROCKET (CRASH TARGET) ---
async def api_rocket(request: web.Request):
    user = auth_user(request)
    if not user:
        return web.json_response({"ok": False, "error": "Ошибка авторизации"}, status=401)

    body = await parse_json_body(request)
    if body is None:
        return web.json_response({"ok": False, "error": "Неверный формат запроса"}, status=400)

    bet, err = parse_bet(body, float(user["balance"]))
    if err:
        return web.json_response({"ok": False, "error": err}, status=400)

    try:
        target = round(float(body.get("target", 2.0)), 2)
    except (TypeError, ValueError):
        return web.json_response({"ok": False, "error": "Некорректный множитель"}, status=400)

    if not math.isfinite(target) or target < 1.1 or target > 100.0:
        return web.json_response({"ok": False, "error": "Цель должна быть от x1.10 до x100.00"}, status=400)

    # Классическое распределение Crash с 4% преимуществом площадки
    u = random.random()
    if u < 0.04:
        crash_point = 1.00
    else:
        raw = 0.96 / max(1e-6, 1.0 - u)
        crash_point = round(min(150.0, max(1.00, raw)), 2)

    won = crash_point >= target
    win = round(bet * target, 2) if won else 0.0
    new_bal = record_game_round(
        user_id=user["user_id"],
        game="rocket",
        bet=bet,
        mult=target if won else 0.0,
        win=win,
        details=f"Цель x{target:.2f} • краш x{crash_point:.2f}",
    )

    return web.json_response({
        "ok": True,
        "target": target,
        "crash_point": crash_point,
        "won": won,
        "win": win,
        "balance": new_bal,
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


async def setup_bot_ui(active_bot: Bot) -> None:
    try:
        await active_bot.set_my_commands([
            BotCommand(command="start", description="Запустить ManyUP"),
            BotCommand(command="balance", description="Профиль и баланс"),
            BotCommand(command="bonus", description="Промокоды и бонусы"),
        ])
        if WEBAPP_URL.startswith("https://"):
            await active_bot.set_chat_menu_button(
                menu_button=MenuButtonWebApp(text="Играть", web_app=WebAppInfo(url=WEBAPP_URL))
            )
    except Exception:
        logger.warning("Не удалось обновить меню/команды бота (не критично)", exc_info=True)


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

    app = web.Application(middlewares=[error_middleware])
    app["bot"] = bot
    app["bot_mode"] = mode
    app.router.add_get("/", serve_index)
    app.router.add_get("/health", health)
    app.router.add_get("/ping", health)
    app.router.add_head("/", serve_index)
    app.router.add_head("/health", health)
    app.router.add_head("/ping", health)
    app.router.add_get("/api/me", api_me)
    app.router.add_post("/api/daily", api_daily)
    app.router.add_post("/api/promo", api_promo)
    app.router.add_get("/api/history", api_history)
    app.router.add_get("/api/leaderboard", api_leaderboard)
    app.router.add_post("/api/mines/start", api_mines_start)
    app.router.add_post("/api/mines/step", api_mines_step)
    app.router.add_post("/api/mines/cashout", api_mines_cashout)
    app.router.add_post("/api/wheel", api_wheel)
    app.router.add_post("/api/case", api_case)
    app.router.add_post("/api/transfer", api_transfer)
    app.router.add_post("/api/admin/grant", api_admin_grant)
    app.router.add_post("/api/dice", api_dice)
    app.router.add_post("/api/rocket", api_rocket)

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
        await setup_bot_ui(bot)

        if mode == "webhook":
            webhook_url = f"{WEBAPP_URL}{WEBHOOK_PATH}"
            await bot.set_webhook(
                url=webhook_url,
                secret_token=webhook_secret,
                drop_pending_updates=True,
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

            # Важно: на Render используется webhook-режим (BOT_MODE=auto + https WEBAPP_URL).
            # Polling оставлен для локальной разработки. drop_pending_updates=True снижает шанс конфликтов.
            await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types(), drop_pending_updates=True)
    finally:
        logger.info("Остановка сервера и закрытие сессии бота...")
        await runner.cleanup()
        await bot.session.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("Остановлено пользователем")
