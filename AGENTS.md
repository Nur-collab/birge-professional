# Birge — правила для агента

Коротко: сначала прочитай документы, потом меняй код. Работай только в рабочей копии `birge-professional`.

## Сначала прочитай

- `.agents/MEMORY.md` — текущее состояние, инварианты и грабли.
- `docs/HANDOFF.md` — что где лежит, прод и следующие шаги.
- `docs/AUDIT.md` — реестр находок и остаточных рисков.
- `docs/ROADMAP.md` — приоритеты. Деплой и бэкапы — по `docs/RUNBOOK.md`.

## Границы

- Меняй только то, что нужно для задачи. Не откатывай чужие правки в рабочем дереве.
- Не трогай оригиналы `../birge`, `../birge-backend` и `../.agents/MEMORY.md`.
- Не делай коммит и не пушь без явной просьбы.
- Не меняй прод, Render, Vercel, рабочую БД и Redis без явной просьбы.
- Отвечай по-русски, коротко и по делу.

## Секреты и данные

- Не коммить и не выводи в чат и логи `.env`, `*.db`, ключи, `google-services.json`, `GoogleService-Info.plist`, токены и пароли.
- Секреты живут только в Render, Vercel, GitHub Secrets и в `$HOME/birge-keys`.
- Не пиши в логи и аудит телефоны и платёжные реквизиты. Платёжные данные шифруются (`enc:v1:`), OTP хранятся только как HMAC.
- CI проверяет дифф на секреты (gitleaks) и зависимости (pip-audit).

## Правила кода

- Бэкенд: роутеры отвечают за HTTP, сервисы — за бизнес-правила, модели — за хранение. Схема БД — только Alembic, без `create_all`.
- Каждый новый или изменённый эндпоинт: проверка прав и регрессионный тест. Каждый исправленный баг — с регрессионным тестом.
- Синхронные вызовы БД и Redis не должны блокировать асинхронный цикл.
- Не правь `birge/openapi.json` и `birge/src/types/api.d.ts` руками. Перегенерируй их после изменения API.
- Фронтенд: новые тексты — на русском и кыргызском в `birge/src/i18n.js`. Соблюдай доступность и мобильные правила из MEMORY (без эмодзи, зоны 44px, `100dvh`, CSS-переменные).
- Новую зависимость добавляй только при явной нужде и с фиксированной версией.
- Новая находка — запись в `docs/AUDIT.md` со следующим `AUD-xxx`. Если изменение меняет статус, обнови `docs/HANDOFF.md` и `.agents/MEMORY.md`.

## Команды проверок

Бэкенд (Windows, Git Bash, из корня репозитория):

```bash
cd birge-backend
./venv/Scripts/ruff.exe check .
./venv/Scripts/python.exe -m pytest -q
```

Один файл тестов: `./venv/Scripts/python.exe -m pytest tests/test_<имя>.py -q`.
Тесты PostgreSQL и Redis требуют `TEST_POSTGRES_URL` и `TEST_REDIS_URL`. Без них часть тестов пропускается.

Фронтенд:

```bash
cd birge
npm run lint
npm run typecheck
npm test
npm run build
```

E2E: `npm run e2e` (нужен PostgreSQL, локально поднимается сам).

После изменения API:

```bash
cd birge-backend
./venv/Scripts/python.exe scripts/export_openapi.py
cd ../birge
npm run api:types
```

Миграции (из `birge-backend`): `./venv/Scripts/python.exe -m alembic upgrade head`, затем `./venv/Scripts/python.exe -m alembic check`.

## Формат ответа

- Что изменено и зачем.
- Какие проверки запущены и их результат.
- Что не проверено и какие риски остались.
