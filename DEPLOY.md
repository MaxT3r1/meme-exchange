# Деплой на Render (бесплатно)

Render бесплатно даёт HTTPS-ссылку вида `https://meme-exchange-xxxx.onrender.com`.
Бот и сайт будут работать из одного процесса.

## 1. Залей код на GitHub
1. Зарегистрируйся на github.com (если ещё нет аккаунта).
2. Создай пустой репозиторий, например `meme-exchange` (можно приватный).
3. В папке проекта выполни (подставь свой логин):
```bash
git init
git add .
git commit -m "meme exchange"
git branch -M main
git remote add origin https://github.com/ТВОЙ_ЛОГИН/meme-exchange.git
git push -u origin main
```
`.env` в репозиторий не попадает — там токен бота, это правильно.

## 2. Подключи Render
1. Зайди на render.com → Sign up → войди через GitHub.
2. New → **Blueprint** → выбери свой репозиторий → Apply.
3. Render сам прочитает `render.yaml` и создаст веб-сервис.

## 3. Переменные
В настройках сервиса → Environment:
- `BOT_TOKEN` — токен от @BotFather;
- `WEBAPP_URL` — пока поставь заглушку `https://example.com`, потом заменишь;
- `DEV_MODE` уже `0`;
- `TELEGRAM_API_IP` не нужен (оставь пустым).

Нажми **Deploy**.

## 4. После первого деплоя
1. Скопируй адрес сервиса (сверху, вида `https://....onrender.com`).
2. Замени `WEBAPP_URL` на этот адрес и нажми **Manual Deploy → Deploy latest commit**.
3. Пропиши кнопку меню бота (локально, из папки проекта):
```bash
.\.venv\Scripts\python.exe -X utf8 tools\set_menu.py https://ТВОЙ-АДРЕС.onrender.com
```
4. Открой `@MemeBidBot` → кнопка «Мем-биржа».

## 5. Чтобы сервис не засыпал
Бесплатный Render засыпает через ~15 минут без запросов. В проекте лежит
`.github/workflows/keepalive.yml` — он пингует сайт каждые 10 минут.

Включи это так: GitHub → репозиторий → Settings → Secrets and variables → **Actions** →
вкладка **Variables** → New repository variable:
- Name: `APP_URL`
- Value: `https://ТВОЙ-АДРЕС.onrender.com`

## Важно про данные
На бесплатном Render диск временный: при перезапуске/деплое база `data/app.db`
обнулится вместе с балансами. Для игры на старте это терпимо. Когда захочешь сохранять
прогресс — нужен платный диск или внешняя база (Postgres).
