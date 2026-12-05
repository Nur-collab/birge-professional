# Birge — handoff

Дата среза: **2026-12-05**

Этот документ описывает текущее состояние рабочей копии, проверки и следующие
шаги. Он предназначен для продолжения работы с другого аккаунта или компьютера.

## 1. Где лежит проект

```text
C:\Users\User\.gemini\antigravity\scratch\birge-professional\
├── birge\              # React + Vite PWA
├── birge-backend\      # FastAPI + SQLAlchemy + Alembic
├── .backups\           # локальные зашифрованные дампы; в git не попадают
├── docs\
│   ├── HANDOFF.md      # этот файл
│   ├── RUNBOOK.md      # staging, backup and restore
│   ├── MIGRATIONS.md
│   └── ROADMAP.md
└── .github\workflows\ci.yml
```

Оригиналы `..\birge\` и `..\birge-backend\` не изменяются. Рабочая копия —
отдельный репозиторий `Nur-collab/birge-professional`, ветка `main`.

Локальные `venv`, `node_modules`, `.env*`, `dist`, `*.db` и `.backups` при
переносе не копируются в git; их нужно пересоздать или перенести отдельно.

## 2. С чего продолжить

> Прочитай `birge-professional/docs/HANDOFF.md`, `docs/RUNBOOK.md` и
> `docs/ROADMAP.md`. Продолжай с незакрытых пунктов, не меняя API без
> необходимости и не коммитя секреты.

Дальше работайте только в `birge-professional`.

## 3. Текущий статус

### Production

| Компонент | Фактическое значение |
| --- | --- |
| Frontend | https://birge-professional.vercel.app |
| Backend | https://birge-api.onrender.com |
| Git HEAD | `0ee8211` (`fix(deps): restore @emnapi lockfile entries for npm ci`, 2026-12-04); локально добавлены доработки `AUD-030`..`AUD-033` (ожидают commit) |
| Vercel production | `https://birge-professional.vercel.app` → 200; ветка `main` (`0ee8211`) — commit status `success` |
| Render web | `birge-api` (`srv-dbs1hjrl550s73f6np5g`), free, Oregon, root `birge-backend` |
| Последний backend-деплой | `dep-dc8rogojo6nc73fgqmog` — `live`, commit `ae9f226` (2026-12-03 19:01 UTC; проверено через Render CLI) |
| Postgres | `birge-postgres` (`dpg-dbs1f6afngtc73bfaju0-a`), PostgreSQL **18.6**, free, 8894 kB; default credential `birge_app_20261127` |
| Postgres expiry | **2026-12-14 08:11 UTC** — free-база будет удалена |
| Postgres plan | free; до 13.12 upgrade до paid `0.1c-256mb` ($6/мес), in-place |
| Credential rotation | 2026-11-27; старый default деактивирован; подробности RUNBOOK §10 |
| Backup | `.backups/birge-20261128-0646.dump.gpg` (revision `c2d5e8f1a3b4`, 14 таблиц) + checksum + manifest; ключи в `$HOME/birge-keys` вне git (off-site Yandex verify → `403 DiskUnsupportedUserAccountTypeError`, нужен рабочий off-site/S3 и свежий дамп) |
| Key Value | `birge-redis`, free 25 MB, persistence off |
| Alembic revision | repo head — `b8d4f0a2c7e1` (рабочая копия); в production на `ae9f226` применена `f3a9d2e8c1b0` |
| Health / readiness | `/health` — 200, `/ready` — 200 после прогрева |
| Health check path в Render | `/health` (liveness; переключено с `/ready` 2026-11-27); `/ready` проверяется после deploy и вручную |
| Sentry backend | `SENTRY_DSN` задан; в логах `sentry.initialized`, environment `production` |
| Sentry frontend | `VITE_SENTRY_DSN` задан в Vercel Production/Preview; `SENTRY_AUTH_TOKEN` — Production |
| CORS | `ALLOWED_ORIGINS=https://birge-professional.vercel.app` |
| Telegram | `TELEGRAM_BOT_TOKEN` и `TELEGRAM_WEBHOOK_SECRET` заданы; webhook зарегистрирован |

Free-план: web засыпает после простоя (замерено 2026-11-28: первый `/health`
занял 48 с, следующий `/ready` — 0.6 с),
Pre-Deploy недоступен, миграции выполняются в start command. У Postgres нет
PITR/автобэкапов, база удаляется 14.12.2026. Решение: поднять существующую
`birge-postgres` in-place до paid `0.1c-256mb` ($6/мес) до 13.12; переезд
на Neon отменён — RUNBOOK §11.

Второй web service `birge-backend` (`srv-d6jjoq9aae7s73botid0`, старый MVP из
`Nur-collab/birge-backend`) **приостановлен 2026-11-28**: у него те же
Telegram-переменные, и при каждом старте он перерегистрировал webhook бота на
свой URL (`https://birge-backend.onrender.com/bot/webhook`), уводя его у
production. Не включать; удалять только после отдельного подтверждения.

### Engineering baseline

| Пункт | Статус |
| --- | --- |
| CI backend lint/tests + frontend build | готово; на `0ee8211` jobs Backend, Browser E2E, Frontend, Secret scan — success (run `47181554026`); ночной load-soak — success (2026-12-04) |
| Backend tests | **215 passed, 12 skipped**, `ruff` чист (2026-12-05); PG-тесты требуют `TEST_POSTGRES_URL` |
| Frontend tests | **119 passed** (31 файл) + **10 E2E**; `lint` — 0 warnings, `typecheck` — passed, `build` проходит |
| Локализация & A11y | Полное `ru`/`ky` покрытие (`i18n.js` + `<html lang>` sync) и контраст/ARIA-метки без нарушений |
| OpenAPI | 66 paths (74 операции); `openapi.json` и `src/types/api.d.ts` без drift |
| Dependency audit | `npm audit --omit=dev` — 0; `pip-audit` — без известных уязвимостей |
| Secret scan | gitleaks чисто; в git только `.env.example`/`.env.production.example`; CI отклоняет tracked `*.key/*.pem/*.p12/*.pfx/*.dump` |
| Access/refresh JWT | готово; refresh — HttpOnly cookie, CSRF, rotation/replay detection |
| WebSocket/SSE tickets | готово; revocation через `token_version` |
| Redis rate limiting/PubSub | готово; без `REDIS_URL` — in-process fallback |
| DB constraints/audit log | готово |
| Разделение `main.py` | `main.py` — 264 строки; routers вынесены |
| Backup/restore | дамп и restore drill на PostgreSQL 18.6 — 2026-11-27; clean-machine drill для AUD-030 ещё не выполнен |

### Auth flow

Основной вход — Telegram-first:

```text
POST /auth/telegram-challenge        -> challenge_id, verifier, telegram_url
POST /auth/telegram-challenge/status -> pending | bot_started | verified | expired
POST /auth/telegram-challenge/complete -> access token + refresh cookie
```

Legacy-флоу по коду сохранён для привязанных номеров:

```text
POST /auth/send-code   -> нейтральный ответ, код доставляется Telegram-ботом
POST /auth/verify-code -> access token + refresh cookie
```

`send-code` не раскрывает, привязан ли номер, и удаляет код, если доставка
невозможна. Оба флоу используют per-IP лимиты; IP берётся из
`x-auth-client-ip` только при валидной подписи Vercel-прокси.

### Структура backend

```text
routers/auth.py           # /auth/*, cookies, CSRF, Telegram challenge
routers/users.py          # /users/*
routers/trips.py          # /trips/*
routers/trip_requests.py  # /trip-requests/*, SSE
routers/chat.py           # WebSocket-чат
routers/reviews.py        # /reviews/
routers/bot.py            # /bot/webhook, /internal/get-binding
routers/admin.py          # /admin/cleanup-trips
trip_maintenance.py       # cleanup_stale_trips, reminder_loop
realtime.py               # WebSocket/SSE state
sentry_config.py          # init_sentry, auth-proxy alert
rate_limit.py             # Redis/in-process limiter
```

## 4. Проверки, которые проходят

Последний зафиксированный прогон (**2026-12-05**). CI на `0ee8211`
проверен через GitHub Actions API.

```text
backend:
  ruff check .                 -> passed
  pytest -q                    -> 215 passed, 12 skipped
frontend:
  npm test                     -> 119 passed (31 files)
  npm run lint                 -> 0 errors, 0 warnings
  npm run typecheck            -> passed
  npm run build                -> passed (index-*.js 279.94 kB)
  npm run build:mobile         -> passed (без SW, VITE_NATIVE_APP=true)
  npm run e2e                  -> 10 passed (включая a11y.spec.js на PG 16.2)
  npm run api:types            -> без diff
database:
  alembic heads                -> b8d4f0a2c7e1
  OpenAPI export               -> без diff (66 paths, 74 операции)
ci (GitHub Actions, 0ee8211):
  Backend                      -> success (postgres:18-alpine)
  Browser E2E                  -> success
  Frontend                     -> success
  Secret scan                  -> success
  Mobile Build (Android & iOS) -> success (run 47181554255: Android APK/AAB + iOS xcarchive)
  Nightly load soak            -> success (2026-12-04)
live:
  GET https://birge-professional.vercel.app -> 200 (Ready)
  GET https://birge-api.onrender.com/health -> 200
  GET https://birge-api.onrender.com/ready  -> 200
  /openapi.json                             -> 404 by design (docs disabled in production)
sentry:
  Render logs                               -> sentry.initialized, environment=production
```

`/openapi.json` в production намеренно отключён; контракт экспортируется
скриптом `birge-backend/scripts/export_openapi.py` и проверяется в CI.

## 5. API и OpenAPI

`birge/openapi.json` — закоммиченный контракт (63 paths, 70 операций). После изменения
backend-схем:

```bash
cd birge-backend
./venv/Scripts/python.exe scripts/export_openapi.py
cd ../birge
npm run api:types
```

Основные группы:

```text
/auth/*        send-code, verify-code, telegram-challenge, status, complete,
               login-code, exchange-code, refresh, logout
/users/*       me (GET/PATCH/DELETE), me/export, me/photo, me/verify, me/trips,
               me/active-trip, me/scheduled-trips, {user_id}
/trips/*       create, feed, matches, detail, delete, status, passengers, payment,
               messages, panic, ws-ticket
/geo/places    curated Bishkek/Chuy place catalog for address input and hubs
/trip-requests/* create, incoming, update, status, SSE, sse-ticket
/reviews/      create/list
/health        liveness
/ready         readiness (DB + optional Redis)
```

WebSocket `/ws/chat/{trip_id}/{user_id}` в OpenAPI не попадает.

## 6. Backup и restore

Актуальный артефакт — **2026-11-28**, revision `c2d5e8f1a3b4`:
`.backups/birge-20261128-0646.dump.gpg` + `.dump.gpg.sha256` + `.manifest.txt`
(14 таблиц, 9310 kB; decrypt + `cmp` OK, `pg_restore --list` OK; полный restore
drill для этого артефакта не запускался). Ниже — история дампа и drill от
2026-11-27.

Ключи в `.backups` больше не лежат (2026-12-04): passphrase и
`pii_encryption.key` перенесены в `$HOME/birge-keys` вне репозитория, escrow —
password manager + второй носитель. Порядок и чек-листы — RUNBOOK §5.5.

### Дамп и restore drill 2026-11-27

Артефакт:

```text
.backups/birge-20261127-1255.dump.gpg          # 8.5 KB, GPG AES256
.backups/birge-20261127-1255.dump.gpg.sha256   # 95932ff4...
.backups/birge-20261127-1255.manifest.txt
```

Параметры:

- источник: `birge_production`, PostgreSQL 18.6, 8894 kB;
- plaintext SHA-256: `9fd9f46e22f6c9845c863b82b0916796c55da9d338f2f0604111f625ecb958cb`;
- encrypted SHA-256: `95932ff4958a6355271b92132d6063bd3c219f4711593d515b75032f9f0e7369`;
- revision: `a7f1c3e8b9d2`;
- counts: `users=2, trips=2, trip_requests=1, chat_messages=3, reviews=2,
  telegram_bindings=2, refresh_sessions=7, audit_logs=7, sms_codes=2,
  login_codes=0, telegram_auth_challenges=0`, остальные таблицы пустые;
- пароль шифрования: `birge-20261115-1103.key` (baseline key, escrow в Google
  Password Manager);
- plaintext-дамп после шифрования и проверки расшифровки удалён.

Restore drill:

- выполнен в отдельной временной базе PostgreSQL 18.6 (официальные EDB
  binaries), `pg_restore`/`psql` 18.6;
- фильтрация `transaction_timeout` не понадобилась: source и target — PG18.6;
- `pg_restore` exit 0; `alembic current` = `a7f1c3e8b9d2` (head),
  `alembic check` — `No new upgrade operations detected`; все counts совпали;
  `/ready` вернул `{"status":"ready"}`;
- production не изменялся.

Доступ к production БД был открыт только на время дампа: временный IP добавлен
и сразу удалён; `ipAllowList` снова пуст. После upgrade Render Postgres до
paid-плана повторить restore в отдельную временную базу — RUNBOOK §11.

Внешняя копия (Google Drive/другое private storage) с этой машины не
загружалась. Нужно скопировать `.gpg`, `.sha256` и manifest в private storage,
а ключ хранить отдельно.

## 7. Безопасность и конфигурация

Production-секреты задаются только в Render/Vercel, не в git и не в чате.
Обязательные/важные переменные:

```text
ENVIRONMENT=production
SECRET_KEY=<long random>
PII_ENCRYPTION_KEY=<long random; не ротировать без re-encryption>
OTP_HASH_KEY=<optional separate random key>
DATABASE_URL=<Render Postgres internal DSN; при upgrade не меняется>
ALLOWED_ORIGINS=https://birge-professional.vercel.app
AUTH_COOKIE_PATH=/api/auth
AUTH_PROXY_SECRET=<same value as Vercel ORIGIN_SECRET>
TELEGRAM_BOT_TOKEN=<production bot token>
TELEGRAM_WEBHOOK_SECRET=<random webhook secret>
ADMIN_PHONES=<comma-separated admin phones>
REDIS_URL=<Render Key Value>
SENTRY_DSN=<set; enables backend Sentry>
SENTRY_ENVIRONMENT=production
SENTRY_TRACES_SAMPLE_RATE=0.05
LOG_LEVEL=INFO
INTERNAL_SYNC_ENABLED=false
```

Vercel:

```text
VITE_API_URL=https://birge-api.onrender.com
VITE_SENTRY_DSN=<public DSN>
VITE_SENTRY_ENVIRONMENT=production
SENTRY_AUTH_TOKEN=<secret, source map upload>
ORIGIN_SECRET=<same as AUTH_PROXY_SECRET>
```

`AUTH_PROXY_SECRET` обязателен в production: без него backend падает на старте.
Пустой `SENTRY_DSN` даёт CRITICAL в логах, но не роняет деплой.

Ключи бэкапов и `pii_encryption.key` хранятся вне репозитория: `$HOME/birge-keys`
на рабочей машине + escrow (RUNBOOK §5.5). В `.backups` и в git ключей нет.

- **Credential rotation 2026-11-27:** default `birge_app_20261127`; старый
  `birgepostgres_csld_user` удалён/деактивирован; `DATABASE_URL` обновлён,
  deploy `dep-dc4irdei0phs73ad4df0` live, `/ready` 200, allowlist `[]`.
  Пароли и connection strings в репозиторий/доки не попадали.

## 8. Риски и следующие шаги

P0:

1. **Postgres удаляется 14.12.2026.** До 13.12 поднять существующую
   `birge-postgres` in-place до paid `0.1c-256mb` ($6/мес); переезд на Neon
   отменён. Свежий encrypted dump и restore drill на PG18.6 уже есть;
   после upgrade проверить `/ready`, counts и PITR — RUNBOOK §11.
2. Для Render `healthCheckPath` оставлять `/health` (переключено с `/ready` 2026-11-27); `/ready` проверять после deploy и вручную.
3. **AUD-030:** ключи вынесены из `.backups`, CI-проверка добавлена. Осталось:
   проверить escrow второй копией, выполнить restore на чистой машине и
   зафиксировать evidence — RUNBOOK §5.5.
4. Проверить в Sentry alert rule на `auth.proxy=unsigned` и на новые issues;
   подтвердить доставку тестового уведомления.

P1:

- AUD-031: SLO/алерты/on-call, `is_verified`, native Keychain и push; AUD-033:
  нативный Google/Apple OAuth — см. `docs/AUDIT.md`;
- задать `VITE_SENTRY_RELEASE`/release из `VERCEL_GIT_COMMIT_SHA`, чтобы source
  maps совпадали с событиями;
- для SLO нужен внешний uptime-монитор; частоту (1–5 мин) выбрать осознанно,
  чтобы не создавать лишний трафик и шум;
- решить, нужен ли fallback входа для пользователей без Telegram;
- staging с отдельными БД/Redis/секретами;
- разбить крупные модули: **выполнено 2026-11-27** (`Login.jsx` 1723→163 строки в `screens/login/*`; `api.js` 790→30 строк фасад над `utils/api/{client,auth,users,trips,chat}.js`; все 19 JSX `<style>`-блоков вынесены в `.css`);
- Build Filters на Render настроены (`paths: birge-backend/**`, `ignoredPaths`: `tests/**`, `scripts/**`, `requirements-dev.txt`, `requirements-e2e.txt`, `**/*.md`) в дополнение к `rootDir: birge-backend`.

P2 (остаток из `docs/ROADMAP.md`; базовый WCAG audit, полное `ru`/`ky` i18n и экспорт/удаление аккаунта закрыты):

- воронка поиск → заявка → принятие → поездка → отзыв;
- ETA/коридоры, повторяющиеся поездки, политика отмен;
- модерация/жалобы/support.

## 9. Полезные команды

```bash
# backend
cd birge-backend
./venv/Scripts/python.exe -m pytest -q
./venv/Scripts/python.exe -m ruff check .
./venv/Scripts/python.exe -m alembic current
./venv/Scripts/python.exe -m alembic heads

# frontend
cd birge
npm run lint
npm run typecheck
npm test
npm run build
npm run e2e
npm run api:types

# key custody (must print nothing)
cd ..
git ls-files '*.key' '*.pem' '*.p12' '*.pfx' '*.dump'

# production probes
curl -fsS https://birge-api.onrender.com/health
curl -fsS https://birge-api.onrender.com/ready

# Render CLI
render whoami
render services
render deploys list srv-dbs1hjrl550s73f6np5g -o json
render logs --resources srv-dbs1hjrl550s73f6np5g --limit 200
```

Перед изменением API сначала добавьте/обновите HTTP-регрессионный тест, затем
проверьте `ruff`, `pytest`, OpenAPI и production frontend build.
