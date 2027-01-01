# Birge — handoff

Дата среза: **2026-12-30**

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
| Git HEAD | `e357355` (`origin/main`; Stage 2 logic/security/push/desktop + gitleaks fix; Render `dep-dcinjrqjnfac73au3v8g` live on `226a3be`) + 2026-12-19 smartphone UI/perf optimization |
| Vercel production | `https://birge-professional.vercel.app` → 200; live bundle содержит `VITE_GOOGLE_CLIENT_ID` (`apps.googleusercontent.com`) |
| Render web | `birge-api` (`srv-dbs1hjrl550s73f6np5g`), free, Oregon, root `birge-backend` |
| Последний подтверждённый backend-деплой | `dep-dcinjrqjnfac73au3v8g` — `live`, commit `226a3be` (2026-12-18) |
| Postgres | `birge-postgres` (`dpg-dbs1f6afngtc73bfaju0-a`), PostgreSQL **18.6**, paid `0.1c-256mb`, 1 GB disk; default credential `birge_app_20261127` |
| Postgres expiry | нет; `expiresAt=None` (paid, проверено 2026-12-11) |
| Postgres plan | paid `0.1c-256mb` с 2026-12-11; $6/мес; 1 GB storage included |
| Credential rotation | 2026-11-27; старый default деактивирован; подробности RUNBOOK §10 |
| Backup | ежедневный CI dump в R2; последний — `birge-20261216-0915.dump.gpg` (revision `d4a7e1f9b2c3`, 18 таблиц, restore в CI 2026-12-16); ключи в `$HOME/birge-keys` вне git; R2 SHA-256 проверен |
| Key Value | `birge-redis`, free 25 MB, persistence off |
| Alembic revision | repo head & production — `e9c1a4f7b2d8` (F-09; применена деплоем `dep-dcieuqu8bjmc738jidrg` 2026-12-18 по логам успешного `alembic upgrade head`; прямой SELECT из `alembic_version` не выполнен — IP не в allowlist `birge-postgres`); backup/restore — `d4a7e1f9b2c3` (2026-12-16) |
| Health / readiness | `/health` — 200, `/ready` — 200 после прогрева |
| Health check path в Render | `/health` (liveness; переключено с `/ready` 2026-11-27); `/ready` проверяется после deploy и вручную |
| Sentry backend | `SENTRY_DSN` задан; в логах `sentry.initialized`, environment `production` |
| Sentry frontend | `VITE_SENTRY_DSN` задан в Vercel Production/Preview; `SENTRY_AUTH_TOKEN` — Production |
| CORS | `ALLOWED_ORIGINS=https://birge-professional.vercel.app` |
| Telegram | `TELEGRAM_BOT_TOKEN` и `TELEGRAM_WEBHOOK_SECRET` заданы; webhook зарегистрирован |

Web service и Key Value остаются на free: web засыпает после простоя (замерено
2026-11-28: первый `/health` занял 48 с, следующий `/ready` — 0.6 с),
Pre-Deploy недоступен, миграции выполняются в start command. Postgres с
2026-12-11 на paid `0.1c-256mb` ($6/мес, 1 GB included); `expiresAt=None`.
PITR 3 дня по плану Hobby; проверено 2026-12-16: Recovery AVAILABLE с 2026-12-12T23:11:46Z. Переезд на Neon
отменён — RUNBOOK §11.

Второй web service `birge-backend` (`srv-d6jjoq9aae7s73botid0`, старый MVP из
`Nur-collab/birge-backend`) **приостановлен 2026-11-28**: у него те же
Telegram-переменные, и при каждом старте он перерегистрировал webhook бота на
свой URL (`https://birge-backend.onrender.com/bot/webhook`), уводя его у
production. Не включать; удалять только после отдельного подтверждения.

### Engineering baseline

| Пункт | Статус |
| --- | --- |
| CI backend lint/tests + frontend build | готово; на `edb5256` (2026-12-18) CI (Frontend, Backend, Browser E2E) — success (run `50263058251`), Security — success (`50263058304`), Mobile Build — success на `4129838` (run `50257597842`) |
| Backend tests | локально 2026-12-30: `ruff check .` clean, **391 passed, 18 skipped**, `export_openapi.py --check` clean; PostgreSQL-concurrency **18 passed**, миграция `b7d4e9f2a6c1` и её бэкфилл проверены на временном PostgreSQL (`pgserver`) |
| Frontend tests | **259 passed** (53 файла) локально 2026-12-30; `lint` — 0 warnings, `typecheck` — passed, `build` проходит; Browser E2E в CI |
| Локализация & A11y | Полное `ru`/`ky` покрытие (`i18n.js` + `<html lang>` sync) и контраст/ARIA-метки без нарушений |
| OpenAPI | 67 paths (76 операций); `openapi.json` и `src/types/api.d.ts` без drift (проверено `export_openapi.py --check`, 2026-12-18) |
| Аудит (`docs/AUDIT.md`) | **60 находок**: 54 `[x]`, 6 `[~]` (`AUD-010`, `AUD-016`, `AUD-017`, `AUD-022`, `AUD-031`, `AUD-033`), **0 открытых** (`AUD-058`–`AUD-060` найдены и закрыты 2027-01-01; `AUD-053`–`AUD-057` закрыты 2026-12-30) |
| P2 F-06…F-10 | закрыто в `4129838` (backend, frontend, миграция `e9c1a4f7b2d8`, регрессионные тесты); PostgreSQL-тест конкурентности F-09 добавлен в `edb5256`; код F-06…F-10 уже live в production (`dep-dcieuqu8bjmc738jidrg`), тест и docs после `4129838` не деплоились |
| Dependency audit | `npm audit --omit=dev` — 0; `pip-audit` — без известных уязвимостей |
| Secret scan | gitleaks чисто; в git только `.env.example`/`.env.production.example`; CI отклоняет tracked `*.key/*.pem/*.p12/*.pfx/*.dump` |
| Access/refresh JWT | готово; refresh — HttpOnly cookie, CSRF, rotation/replay detection |
| WebSocket/SSE tickets | готово; revocation через `token_version` |
| Redis rate limiting/PubSub | готово; без `REDIS_URL` — in-process fallback; чувствительные лимиты (auth/OAuth/телефон/бот/fallback OTP) fail-closed 503 при недоступном Redis (AUD-038) |
| DB constraints/audit log | готово |
| Разделение `main.py` | `main.py` — 470 строк; routers вынесены |
| Backup/restore | ежедневный CI dump в R2 (2026-12-16: `birge-20261216-0915`, 18 таблиц) и restore на чистом GitHub runner — `restore ok`; PITR AVAILABLE; escrow-копия парольной фразы подтверждена расшифровкой 2026-12-16; AUD-030 и AUD-045 закрыты |
| Legacy-аватары (AUD-034) | 2026-12-16 очищены 2 старых профиля с телефоном в URL (`?u=...` → `https://i.pravatar.cc/150`); dry-run до — 2, после — 0; allow-list снова `[]`; AUD-034 закрыт |

Итоги P2 F-06…F-10 (коммит `4129838`, 2026-12-18):

- F-06: убран `isOwner`-гейт из mark-read в `TripInquiryModal`; кнопка вопросов видна водителю или владельцу пассажирской поездки (`trip.user_id ?? trip.userId`).
- F-07: API-клиент повторяет поздний 401 один раз, если `authEpoch` изменился и токен есть; повторный 401 очищает сессию.
- F-08: публичный профиль считает отзывы через `COUNT(*)` и загружает только последние 5 без `selectinload`.
- F-09: partial unique indexes `uq_reviews_user_author_trip` и `uq_reviews_user_author_legacy`; миграция `e9c1a4f7b2d8` схлопывает дубли и пересчитывает `trust_rating`; `create_review` отвечает 409 на дубль; retention блокирует оцениваемых пользователей через `lock_user_rows` до удаления отзывов и пересчёта.
- F-10: лимиты 120 запросов / 60 секунд добавлены на `trip_request.status`, `trip.detail.read`, `trip.messages.read`, `trip.passengers.read`.
- Новый PostgreSQL-тест F-09 `test_concurrent_review_and_retention_keep_trust_rating_consistent` (`edb5256`) проверяет одновременные создание отзыва и retention-удаление; локально пропускается без `TEST_POSTGRES_URL`, в CI шаг `PostgreSQL concurrency tests` — 13 passed (2026-12-18).
- 2026-12-18 (AUD-047/AUD-048, коммит `09b10d3`): user-lock добавлен в WS/REST чат, пред-чат, отзыв и загрузку фото; добавлены 5 PostgreSQL-тестов гонки с удалением аккаунта (`tests/test_postgres_concurrency.py`). Локально: `ruff check .` clean, `pytest -q` — **330 passed, 18 skipped**, `test_postgres_concurrency.py` — **18 passed** на одноразовом PostgreSQL (`pgserver`). CI run `50273177366` и Security run `50273177679` — **success** (2026-12-18).
- 2026-12-18 (AUD-049/AUD-050): `send_panic_alert` снимает `user_id`/`user_name`/`user_phone` до `db.close()`; `WebhookFallbackDeliveryProvider.send_code` проверяет phone и global бюджеты атомарно через `RateLimiter.hit_many` (Redis Lua и in-memory), отказ не расходует другой счётчик. Регрессионные тесты в `tests/test_api.py`; локально `ruff` clean, **333 passed, 18 skipped**.
- 2026-12-30 (AUD-053/AUD-054): legacy `TelegramBinding` удаляется по правилам поиска, миграция `b7d4e9f2a6c1` заполняет `phone_normalized`; retention включает `passenger_cancelled` и удаляет legacy-отзывы без `trip_id`, новые отзывы получают `trip_id` из завершённой заявки. Локально `ruff` clean, **389 passed, 18 skipped**, Alembic upgrade/check/downgrade/upgrade на временной SQLite — passed; на временном PostgreSQL бэкфилл и **18 passed** PostgreSQL-concurrency.
- 2026-12-30 (AUD-055/AUD-056): legacy-кеш активной поездки без `storageUserId` отклоняется и удаляется, `/trips/:id` ждёт серверной гидратации; `BodySizeLimitMiddleware` перенесён внутрь security/request-id, ответы 500 получают security headers и `X-Request-ID`. Локально `ruff` clean, **390 passed, 18 skipped**; frontend **53 files / 259 passed**, `lint`, `typecheck`, `build` — passed.
- 2026-12-30 (AUD-057): ответы 500 сохраняют CORS-заголовки для разрешённого `Origin` (совпадение с обычным 200 проверено регрессионным тестом). Локально `ruff` clean, **391 passed, 18 skipped**.
- 2027-01-01: полный анализ кода бэкенда и ключевых файлов фронтенда; зарегистрированы и в тот же день исправлены 3 находки: AUD-058 (retention коммитит очистку фото удалённых аккаунтов), AUD-059 (`_singleflight` удаляет ключ после завершения задачи), AUD-060 (бот не верифицирует заблокированный аккаунт). Регрессионные тесты `test_audit058`/`059`/`060`; `ruff` clean, новые тесты — 4 passed, связанные тесты API — 11 passed.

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

Last verified **2026-12-18** (AUD-051/052 + аудит-sweep):

```text
backend:
  ruff check .                 -> passed
  pytest -q                    -> 340 passed, 18 skipped (PostgreSQL tests run in CI)
  alembic upgrade head & check -> passed (head e9c1a4f7b2d8)
  export_openapi.py --check    -> passed (no drift)
frontend:
  npm test -- --run            -> 196 passed (36 files)
  npm run lint                 -> 0 errors, 0 warnings
  npm run typecheck            -> passed
  npm run build                -> passed
  npx cap sync android         -> passed
```
  npm run e2e                  -> не запускалось локально 2026-12-18 (в CI Browser E2E — success на edb5256)
  npm run api:types            -> не запускалось локально; OpenAPI snapshot в CI — success
database:
  alembic heads                -> e9c1a4f7b2d8 (repo; production — e9c1a4f7b2d8 по логам deploy dep-dcieuqu8bjmc738jidrg; прямой SELECT из alembic_version не выполнен из-за allowlist; backup — d4a7e1f9b2c3)
  OpenAPI (openapi.json)       -> 67 paths, 76 операций
ci (GitHub Actions, edb5256, 2026-12-18):
  Backend                      -> success (postgres:18-alpine, run 50263058251; Tests 330 passed/13 skipped, PostgreSQL concurrency tests 13 passed)
  Browser E2E                  -> success (run 50263058251)
  Frontend                     -> success (run 50263058251; 194 passed)
  Security                     -> success (run 50263058304)
  Mobile Build (Android & iOS) -> success на 4129838 (run 50257597842: Android APK/AAB + iOS xcarchive)
  Nightly load soak (schedule) -> success (2026-12-17, run 50021407042 на 4299425)
live:
  GET https://birge-professional.vercel.app -> 200 (Ready)
  GET https://birge-api.onrender.com/health -> 200
  GET https://birge-api.onrender.com/ready  -> 200
  Render deploy                -> dep-dcieuqu8bjmc738jidrg live на 4129838 (2026-12-18 08:32 UTC); HEAD d4f7fdc не деплоился (build filter: tests/docs), runtime-код совпадает
  /openapi.json                             -> 404 by design (docs disabled in production)
sentry (ранее, не перепроверялось 2026-12-17):
  Render logs                               -> sentry.initialized, environment=production
```

`/openapi.json` в production намеренно отключён; контракт экспортируется
скриптом `birge-backend/scripts/export_openapi.py` и проверяется в CI.

## 5. API и OpenAPI

`birge/openapi.json` — закоммиченный контракт (67 paths, 76 операций). После изменения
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

Актуальный артефакт — **2026-12-16 09:15 UTC**, revision `d4a7e1f9b2c3`,
`birge-20261216-0915.dump.gpg` (55 762 байта; 18 таблиц) в R2
`s3://birge-backups/birge/backups/`; encrypted SHA-256
`d07f856d90d566055f14e25cc91cbe49cc2d40331c546ff27e9d225cf7d5ebfb`;
manifest — в R2 и артефакте `backup-manifest` (run `49761756891`). Создан
ежедневным workflow. В локальных `.backups` остаётся дамп 2026-12-11
(`b8d4f0a2c7e1`). GPG AES256; passphrase in
`$HOME/birge-keys/birge-20261115-1103.key` вне git.

Ключи в `.backups` не лежат (2026-12-04): escrow — password manager + второй
носитель. Порядок и чек-листы — RUNBOOK §5.5.

Off-site: Cloudflare R2; ежедневный workflow загружает dump, checksum и
manifest и сверяет SHA-256. Restore drill 2026-12-16 (run `49761950340`) на
чистом GitHub-hosted runner: скачал `birge-20261216-0915` из R2, сверил
checksum, расшифровал и восстановил в одноразовый PostgreSQL 18 —
`restore ok: 18 tables, revision d4a7e1f9b2c3`. Dump job открывает
Render allow-list для IP раннера и возвращает `[]`. Escrow-копия в Google
Password Manager (`BASELINE_BACKUP_KEY`) расшифровала
`birge-20261216-0915.dump.gpg` 2026-12-16; SHA-256 совпал.

### Restore drill 2026-12-11

- new empty local PostgreSQL 18.7 cluster (official EDB binaries),
  `pg_restore`/`psql` 18.7;
- `pg_restore` exit 0; all 17 public table counts matched production;
  `alembic current` = `b8d4f0a2c7e1` (head); `alembic check` —
  `No new upgrade operations detected`;
- backend against the restored DB: `/ready` = 200, `/health` = 200;
- production data unchanged; temporary IP removed; `ipAllowList` = `[]`;
- this was a clean local cluster, not a separate clean machine. Clean-host
  restore ran in CI on 2026-12-16; escrow check passed on 2026-12-16.

History: dump/restore drills on 2026-11-27 (`a7f1c3e8b9d2`) and 2026-11-28
(`c2d5e8f1a3b4`) passed; the 2026-11-28 artifact was uploaded to R2 on
2026-12-05. The 2026-12-11 artifact replaces them.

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

1. **Postgres на paid-плане с 2026-12-11.** `expiresAt=None`, $6/мес. PITR
   проверен 2026-12-16 (`AVAILABLE`); ежедневный CI dump в R2 и weekly restore
   работают (runs `49761756891`, `49761950340`).
2. Для Render `healthCheckPath` оставлять `/health` (переключено с `/ready` 2026-11-27); `/ready` проверять после deploy и вручную.
3. **AUD-030 закрыт 2026-12-16:** ключи вынесены из `.backups`, CI-проверка
   добавлена, restore на чистом GitHub runner и escrow-копия парольной фразы
   подтверждены — RUNBOOK §5.5.
4. Проверить в Sentry alert rule на `auth.proxy=unsigned` и на новые issues;
   подтвердить доставку тестового уведомления.

P1:

- Миграция `e9c1a4f7b2d8` (F-09) применена на production деплоем `dep-dcieuqu8bjmc738jidrg` (`4129838`, 2026-12-18) по логам; прямой `SELECT version_num FROM alembic_version` не выполнен (IP не в allowlist `birge-postgres`, SSH-ключ не привязан). Подтвердить ревизию при следующем backup/restore и обновить backup (последний — `birge-20261216-0915`, ревизия `d4a7e1f9b2c3`);
- Остаются 6 частичных пунктов AUDIT: AUD-010 (staging, paid web/Redis, панели), AUD-016 (cold start free web), AUD-017 (внешний SMS/WhatsApp), AUD-022 (Apple OAuth), AUD-031 (`is_verified`, iOS Keychain, iOS APNs, SLO-алерты, staging), AUD-033 (iOS Keychain, нативный OAuth, iOS APNs);
  Android Keystore, Web Push и Android FCM уже готовы — подробности в `docs/AUDIT.md`;
- Находки анализа 2027-01-01 закрыты: AUD-058 (retention коммитит очистку фото удалённых аккаунтов), AUD-059 (`_singleflight`), AUD-060 (бот не верифицирует заблокированный аккаунт);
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
