# ManyUP Telegram Mini App Bot

## Что это
Telegram Mini App (бот + веб-интерфейс) на iogram + iohttp + БД (PostgreSQL или SQLite).

## Переменные окружения
- BOT_TOKEN — токен Telegram-бота от BotFather.
- WEBAPP_URL — публичный HTTPS URL веб-приложения (для Render: https://manyup.onrender.com).
- DATABASE_URL — строка подключения к PostgreSQL (рекомендуется для постоянного хранения данных на Render).
  - Если DATABASE_URL **не задан**, бот автоматически использует локальный SQLite (DB_PATH, по умолчанию rcade.db) — удобно для локальной разработки.
- PORT — порт HTTP-сервера (Render задаёт сам).
- BOT_MODE — uto (по умолчанию), webhook или polling.
  - На Render в uto при HTTPS WEBAPP_URL бот сам включит webhook.

## Запуск на Render (24/7)
1. Создайте **Web Service** из репозитория.
2. Build command: pip install -r requirements.txt
3. Start command: python bot.py
4. В Environment добавьте BOT_TOKEN, WEBAPP_URL, DATABASE_URL (см. ниже).
5. Убедитесь, что сервис отвечает 200 OK на /health или /ping.

## Постоянная БД (чтобы данные не пропадали на Render Free)
Render Free использует эфемерный диск — локальный SQLite будет сбрасываться при рестарте/деплое/сне.

Рекомендуемый вариант: **Neon.tech (бесплатный PostgreSQL)**.
1. Зарегистрируйтесь на https://neon.tech и создайте проект/Postgres DB.
2. Скопируйте connection string (обычно начинается с postgresql://...).
3. В Render -> Environment добавьте переменную:
   - Key: DATABASE_URL
   - Value: вставьте строку подключения из Neon (как есть).
4. Перезапустите сервис Render (Manual Deploy / Restart).

Альтернативы: Supabase Postgres / Render PostgreSQL (если доступен).

## Анти-сон Render Free (чтобы бот не засыпал через 15 минут)
Используйте внешний пинг (например, UptimeRobot):
1. Создайте монитор типа HTTP(s).
2. URL: https://manyup.onrender.com/ping (или /health).
3. Интервал: 5 минут.
4. Это будет пинговать веб-сервис и держать его "живым". 

Важно: внешний пинг не делает диск постоянным — для сохранения данных всё равно нужен DATABASE_URL на PostgreSQL.

## Локальный запуск
`ash
pip install -r requirements.txt
set BOT_TOKEN=...
set WEBAPP_URL=https://your-domain
python bot.py
`
(На Windows в PowerShell используйте $env:BOT_TOKEN="...".)
