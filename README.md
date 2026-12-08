# Мем-биржа

Тёмный терминал, где мемы — это активы. Telegram-бот + Mini App.

## Что уже работает
- Каталог из 15 мемов по 5 темам (техно, аниме, мемы, деньги, игры)
- Покупка и продажа, средняя цена входа, P/L по портфелю
- Кнопка «Хайп» — игроки сами двигают цену
- Ежедневный бонус со стриком
- Уровни и XP за сделки
- Рейтинг трейдеров по чистому капиталу
- Раздел «Стиль» под будущую монетизацию за Stars
- Автоматический пересчёт цен (случайный дрейф + хайп)

## Запуск локально
```bash
cd meme-exchange
python -m venv .venv
.venv\Scripts\activate        # Windows
pip install -r requirements.txt

copy .env.example .env        # Windows (или cp на Linux/Mac)
python run.py
```

Открывай http://localhost:8000 — в браузере откроется тестовый пользователь (`DEV_MODE=1`).

База создаётся сама в `data/app.db`. Сбросить прогресс — удалить файл и перезапустить.

## Подключить к Telegram
1. Создай бота у `@BotFather`, возьми токен.
2. Пропиши `BOT_TOKEN` в `.env`.
3. Нужен публичный HTTPS-адрес. Для теста удобно:
   ```bash
   cloudflared tunnel --url http://localhost:8000
   ```
   Полученный `https://...trycloudflare.com` вставь в `WEBAPP_URL`.
4. Перезапусти `python run.py`, напиши боту `/start`.

Telegram принимает в кнопке Mini App только HTTPS, поэтому локальный `http://localhost` работает в браузере, но не в боте.

## Структура
```
app/
  config.py    настройки из .env
  db.py        схема SQLite и сиды
  auth.py      проверка подписи Telegram initData
  pricing.py   движок цен (тикер)
  api.py       FastAPI: API + раздача Mini App
  bot.py       aiogram: /start с кнопкой
run.py         запуск веба, бота и тикера в одном процессе
web/           Mini App (HTML/CSS/JS)
```

## Экономика (крутилки в .env)
| Параметр | Смысл |
|---|---|
| `START_BALANCE` | стартовый баланс |
| `DAILY_BASE` / `DAILY_STEP` / `DAILY_MAX` | бонус за вход и рост стрика |
| `HYPE_COST` | цена одного «хайпа» |
| `TICK_SECONDS` | как часто двигаются цены |

## Публичный доступ

Важно: бесплатные туннели (serveo, localhost.run, cloudflared quick) на многих сетях
живут минуты или блокируются. Для стабильной ссылки нужен хостинг.

### Render (бесплатно, нужен GitHub)
1. Залей проект в GitHub-репозиторий.
2. На render.com: New → Blueprint → выбери репозиторий (подхватит `render.yaml`).
3. В переменных окружения задай `BOT_TOKEN` и `WEBAPP_URL` = адрес сервиса Render.
4. После первого деплоя обнови кнопку меню: `python tools/set_menu.py https://<адрес>`.

Минус бесплатного Render: сервис засыпает после ~15 минут без запросов, а диск временный
(SQLite обнулится при рестарте). Для игры на старте терпимо, для продакшена — VPS.

### VPS
```bash
git clone <репозиторий> && cd meme-exchange
python -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env   # вписать BOT_TOKEN и WEBAPP_URL
.venv/bin/python run.py
```
Перед этим поставь HTTPS-домен (Caddy или nginx + certbot) — Telegram принимает только HTTPS.

## Дальше по плану
1. Telegram Stars: оплата косметики (сейчас заглушка 501).
2. Редкие мемы с ограниченным тиражом и сеты.
3. Обмен мемами между игроками.
4. Сезоны и ачивки.
