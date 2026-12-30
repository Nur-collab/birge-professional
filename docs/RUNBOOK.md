# Staging, backups and restore drill

## 0. Текущий production-деплой

Срез: **2026-12-22** (Sprint 7): Git HEAD до коммита Спринта 7 — `b3d7ee0`
(`origin/main`; CI/Security/Android Build green, Render `dep-dcl9ni142hec739l4io0`
live на `b3d7ee0`, `https://birge-professional.vercel.app` → HTTP 200).
Предыдущие срезы сохранены в истории git.

| Компонент | Фактическое значение |
| --- | --- |
| Frontend | https://birge-professional.vercel.app |
| Backend | https://birge-api.onrender.com |
| Render web service | `birge-api` (`srv-dbs1hjrl550s73f6np5g`), free, Oregon, root `birge-backend` |
| Postgres | `birge-postgres` (`dpg-dbs1f6afngtc73bfaju0-a`), PostgreSQL **18.6**, paid `0.1c-256mb`, 1 GB disk; default credential `birge_app_20261127` |
| Postgres expiry | нет; `expiresAt=None` (paid, проверено 2026-12-11) |
| Credential rotation | 2026-11-27; старый default деактивирован; подробности §10 |
| Key Value | `birge-redis`, free 25 MB, persistence off |
| Alembic revision | `f1a2b3c4d5e6` (Sprint 7 repo head; production `e9c1a4f7b2d8` до деплоя Sprint 7) |
| Health / readiness | `https://birge-api.onrender.com/health`, `https://birge-api.onrender.com/ready` (2026-12-17: оба 200) |
| Health check path в Render | `/health` (переключено с `/ready` 2026-11-27); `/ready` проверять после deploy и вручную |
| CORS | `ALLOWED_ORIGINS=https://birge-professional.vercel.app` |
| Telegram | `TELEGRAM_BOT_TOKEN` и `TELEGRAM_WEBHOOK_SECRET` заданы; webhook зарегистрирован |
| Sentry | backend `SENTRY_DSN` задан, в логах `sentry.initialized`; frontend `VITE_SENTRY_DSN` и `SENTRY_AUTH_TOKEN` заданы |
| Backup | ежедневный CI dump в R2: **7 дней подряд green (2026-12-16…2026-12-22)**; первый плановый weekly restore drill **2026-12-20** (run `50608198315`) — success; последний ручной дамп `.backups` — 2026-12-11 |

> Не запускать второй web service `birge-backend` (`srv-d6jjoq9aae7s73botid0`):
> старый MVP с теми же Telegram-переменными при старте перерегистрирует
> webhook на `https://birge-backend.onrender.com/bot/webhook`. Приостановлен
> 2026-11-28; при необходимости включать только после удаления его
> Telegram-переменных.

Web service и Key Value остаются на free. Postgres с 2026-12-11 на paid
`0.1c-256mb` ($6/мес; 1 GB storage included; PITR 3 дня по плану Hobby;
Recovery проверен 2026-12-16: AVAILABLE с 2026-12-12T23:11:46Z).
`expiresAt` снят, free-база больше не удаляется. Pre-Deploy Command всё ещё
недоступен, поэтому start command:
`alembic upgrade head && uvicorn main:app --host 0.0.0.0 --port $PORT`.
Free Key Value имеет 25 MB и не сохраняет данные при рестарте; web-сервис
засыпает после простоя (замерено 2026-11-28: первый запрос — 48 с,
следующий — 0.6 с).
Переезд на другую managed-БД не планируется; подробности — §11.

Runbook for the manual Render setup. Render Blueprints/IaC are intentionally not
used in this repository; the backend, Postgres and Key Value resources are
created in the Render Dashboard.

## 1. Environment map

| Environment | Branch | Web service | Database | Redis | Frontend |
| --- | --- | --- | --- | --- | --- |
| Production | `main` | `birge-api` | `birge-postgres` | `birge-redis` | Vercel production |
| Staging | `staging` | `birge-api-staging` | `birge-postgres-staging` | `birge-redis-staging` | Vercel preview/staging |

Production and staging must never share `DATABASE_URL`, `REDIS_URL`,
`SECRET_KEY`, Telegram bot tokens or Sentry projects.

## 2. First Render setup

1. Push the repository to GitHub and protect `main`.
2. Create the production **Web Service** in Render:
   - repository: this repo; branch: `main`;
   - root directory: `birge-backend`;
   - runtime: Python 3;
   - build command: `pip install -r requirements.txt`;
   - start command (free): `alembic upgrade head && uvicorn main:app --host 0.0.0.0 --port $PORT`;
   - plan: free for the current deployment; paid (`starter` or higher) if
     Pre-Deploy and zero-downtime deploys are required;
   - health check path: пустой (TCP) или `/health`; не `/ready`;
   - pre-deploy command: unavailable on free; migrations run in the start command.
3. Create **Postgres**:
   - name: `birge-postgres`;
   - database: `birge_production`; user: generated default credential (e.g. `birgepostgres_2mdy_user`);
   - region: same as the web service;
   - plan: paid `0.1c-256mb` ($6/мес; 1 GB storage; PITR 3 дня) — current production;
   - networking: clear the external IP allow list so only Render's private
     network can connect.
4. Create **Key Value**:
   - name: `birge-redis`;
   - region: same as the web service;
   - plan: free `25mb` for the current deployment; `256mb` for production;
   - eviction policy: `volatile-lru`;
   - persistence: off (rate limits and Pub/Sub are ephemeral);
   - networking: internal connections only.
5. Add the web-service environment variables:

   ```text
   ENVIRONMENT=production
   PYTHON_VERSION=3.12
   SECRET_KEY=<generate a long random value>
   DATABASE_URL=<Postgres internal connection string>
   REDIS_URL=<Key Value internal connection string>
   ALLOWED_ORIGINS=https://<frontend-origin>
   AUTH_COOKIE_PATH=/api/auth
   AUTH_PROXY_SECRET=<random; must equal Vercel ORIGIN_SECRET; production startup fails without it>
   TELEGRAM_BOT_TOKEN=<production bot token>
   TELEGRAM_WEBHOOK_SECRET=<random webhook secret>
   TELEGRAM_ADMIN_CHAT_ID=<optional>
   ADMIN_PHONES=<comma-separated admin phones>
   IMGBB_API_KEY=<optional; photo upload is disabled without it>
   SENTRY_DSN=<set; enables Sentry; empty logs CRITICAL in production>
   SENTRY_ENVIRONMENT=production
   SENTRY_TRACES_SAMPLE_RATE=0.05
   LOG_LEVEL=INFO
   INTERNAL_SYNC_ENABLED=false
   RETENTION_ENABLED=false
   RETENTION_CHAT_DAYS=90
   RETENTION_GEODATA_DAYS=30
   RETENTION_REVIEW_DAYS=365
   ```

   `RETENTION_ENABLED` оставлен `false`: автоматическая очистка не работает.
   Политика (`privacy.html` §5) описывает фактическое хранение: профиль
   удалённого аккаунта очищается сразу, чат и написанные отзывы обезличиваются
   сразу, история завершённых поездок и полученные отзывы остаются; отменённые
   поездки без чата и отзывов удаляются через 14 дней. Окна 90/365/30 дней
   применяются только после включения флага; это отдельное продуктовое
   решение.

   Generate `SECRET_KEY` locally with:

   ```bash
   python -c "import secrets; print(secrets.token_hex(32))"
   ```

   Do not put these values in `.env.example`, the repository or chat.

   В текущем деплое `TELEGRAM_BOT_TOKEN` задан, webhook зарегистрирован на
   `https://birge-api.onrender.com/bot/webhook`; `TELEGRAM_WEBHOOK_SECRET`
   также задан. Повторная настройка и проверка описаны в §3.
6. Confirm both probes:

   ```bash
   curl -fsS https://<backend-host>/health
   curl -fsS https://<backend-host>/ready
   ```

   `/ready` checks Postgres and, when configured, Redis. В текущем Render
   `healthCheckPath` пустой — оставить TCP/`/health`; не ставить `/ready`
   в Render health check; проверять его после deploy и вручную (§11).
7. Set the frontend API URL to the backend host and add the exact frontend
   origin to `ALLOWED_ORIGINS`. Redeploy the backend after changing CORS.
   Auth uses a same-origin proxy: keep the Vercel rewrite
   `/api/auth/:path*` → `https://birge-api.onrender.com/auth/:path*` before the
   SPA catch-all, and leave `AUTH_COOKIE_PATH=/api/auth` in production. This
   makes the refresh cookie first-party; do not replace it with a direct
   cross-site `SameSite=None` cookie. Vite proxies the same `/api/auth` path in
   development, so local and production exercise one cookie path. Vercel
   Preview builds are fail-closed until a staging API/auth proxy/CSP exists;
   do not set Preview to the production values to bypass the build guard.

   The same `vercel.json` must inject a signed proxy header on that rewrite
   (`routes` + `transforms`, `x-auth-proxy-secret` from `ORIGIN_SECRET`).
   Set `ORIGIN_SECRET` in Vercel (Preview and Production) and the identical
   value as `AUTH_PROXY_SECRET` on Render. Production calls
   `require_auth_proxy_secret()` at import: an empty value logs CRITICAL and
   raises `RuntimeError`, so the deploy fails instead of silently putting all
   visitors into one shared Cloudflare rate-limit bucket.

   Per-IP auth limits read `x-auth-client-ip` only when the request carries
   that secret. Vercel Routing Middleware (`proxy.js`) sets it from the
   edge-sanitized visitor address; do not read `X-Forwarded-For`, because
   Vercel forwards a caller-supplied value on external rewrites. A direct
   request to Render cannot forge the header: it has no secret, so the backend
   keys it by the Cloudflare-set `CF-Connecting-IP`. CGNAT addresses
   (`100.64.0.0/10`, common for mobile operators) are kept as valid visitor
   buckets. Do not key these limits on `CF-Connecting-IP` alone: behind the
   Vercel proxy it is the shared edge address.

   The first unsigned proxied request in a process also sends a Sentry event
   (`level=error`, fingerprint `auth-proxy-missing-origin-secret`, tag
   `auth.proxy=unsigned`), so a missing `ORIGIN_SECRET` is not visible only in
   Render logs. Configure a Sentry alert rule on that tag (or on error-level
   issues) if the project does not already notify on new issues. Without
   `SENTRY_DSN` the event is a no-op, so production `init_sentry()` logs
   CRITICAL at startup: a disabled alert is visible in Render logs instead of
   failing silently.
8. Webhook обычно регистрируется автоматически при старте backend. Ручная
   регистрация и полная проверка Telegram-входа описаны в §3.

   ```bash
   curl -fsS "https://api.telegram.org/bot<token>/setWebhook" \
     --data-urlencode "url=https://<backend-host>/bot/webhook" \
     --data-urlencode "secret_token=<TELEGRAM_WEBHOOK_SECRET>"
   ```

## 3. Вход через Telegram

Вход по коду и Telegram-first challenge работают только после привязки номера
к Telegram-боту. Токен бота — секрет; не коммитьте его и не вставляйте в чат.

В текущем деплое `TELEGRAM_BOT_TOKEN` задан, webhook зарегистрирован на
`https://birge-api.onrender.com/bot/webhook`, `TELEGRAM_WEBHOOK_SECRET` задан.
Успешная доставка требует привязки номера через `@BirgeAuthBot`.

### 3.1 Привязка номера

1. Получите токен у @BotFather, если настраиваете нового бота.
2. Render Dashboard → `birge-api` → **Environment** → добавьте
   `TELEGRAM_BOT_TOKEN` и `TELEGRAM_WEBHOOK_SECRET` (секрет можно сгенерировать
   кнопкой **Generate**).
3. Нажмите **Save, rebuild, and deploy**. При старте backend сам вызывает
   `setWebhook` для `https://birge-api.onrender.com/bot/webhook`.
4. Откройте `@BirgeAuthBot` → `/start` → **«Поделиться номером»**. Бот
   подтверждает привязку; `/status` показывает номер и профиль.

### 3.2 Telegram-first вход

1. Браузер создаёт challenge:

   ```bash
   curl -sS -X POST https://birge-professional.vercel.app/api/auth/telegram-challenge \
     -H 'Content-Type: application/json' \
     -H 'Origin: https://birge-professional.vercel.app'
   ```

   Ответ содержит `challenge_id`, `verifier`, `telegram_url`, `expires_in`.
2. Пользователь открывает `telegram_url` и подтверждает контакт в боте.
3. Браузер опрашивает статус:

   ```bash
   curl -sS -X POST https://birge-professional.vercel.app/api/auth/telegram-challenge/status \
     -H 'Content-Type: application/json' \
     --data '{"challenge_id":"...","verifier":"..."}'
   ```

   Статусы: `pending`, `bot_started`, `verified`, `expired`.
4. После `verified` браузер завершает вход:

   ```bash
   curl -sS -X POST https://birge-professional.vercel.app/api/auth/telegram-challenge/complete \
     -H 'Content-Type: application/json' \
     -H 'Origin: https://birge-professional.vercel.app' \
     --data '{"challenge_id":"...","verifier":"...","name":"Имя"}'
   ```

   Успешный ответ содержит `access_token` и `csrf_token`; refresh-токен
   приходит только в `HttpOnly` cookie `birge_refresh`.

### 3.3 Legacy-флоу по коду

Для уже привязанного номера сохранён старый вход:

```bash
curl -i -X POST https://birge-professional.vercel.app/api/auth/send-code \
  -H 'Content-Type: application/json' \
  -H 'Origin: https://birge-professional.vercel.app' \
  --data '{"phone":"+996700000000"}'
```

Ожидаем 200 и нейтральный ответ; код приходит в Telegram. Наличие привязки
проверяйте по сообщению в боте, а не по ответу API: production намеренно не
раскрывает `tg_linked` и канал доставки.

```bash
curl -i -X POST https://birge-professional.vercel.app/api/auth/verify-code \
  -H 'Content-Type: application/json' \
  --data '{"phone":"+996700000000","code":"123456"}'
```

Успешный ответ содержит `access_token` и `csrf_token`; refresh остаётся в
`HttpOnly` cookie. `POST /api/auth/refresh` требует `X-CSRF-Token`, совпадающий
с cookie `birge_csrf`.

### 3.4 Webhook

Проверка без вывода токена:

```bash
curl -fsS "https://api.telegram.org/bot$TELEGRAM_BOT_TOKEN/getWebhookInfo" | python -m json.tool
```

Ожидаем URL нового backend, `pending_update_count: 0` и отсутствие
`last_error_message`. Запрос без `X-Telegram-Bot-Api-Secret-Token` должен
вернуть 403:

```bash
curl -i -X POST https://birge-api.onrender.com/bot/webhook \
  -H 'Content-Type: application/json' --data '{}'
```

Если webhook не зарегистрировался автоматически:

```bash
curl -fsS "https://api.telegram.org/bot$TELEGRAM_BOT_TOKEN/setWebhook" \
  --data-urlencode "url=https://birge-api.onrender.com/bot/webhook" \
  --data-urlencode "secret_token=$TELEGRAM_WEBHOOK_SECRET"
```

Если использовать тот же токен, что у старого `birge-backend`, webhook
переедет на новый сервис. Для параллельной работы нужен отдельный бот/токен.

## 4. Staging

Create a second web service, Postgres and Key Value using the same steps, but:

- connect the web service to the `staging` branch;
- use `birge-api-staging`, `birge-postgres-staging` and
  `birge-redis-staging`;
- use a separate `SECRET_KEY`, database, Redis instance and Telegram bot;
- set `ENVIRONMENT=staging`, `SENTRY_ENVIRONMENT=staging`;
- point `ALLOWED_ORIGINS` at the staging frontend;
- keep `INTERNAL_SYNC_ENABLED=false` unless a test explicitly needs it.

Do not point staging at production data. A staging restore drill may use a
temporary copy, but production credentials must not be copied into staging.

## 5. Backup policy

### 5.1 Текущий план и доступ

`birge-postgres` с 2026-12-11 на paid `0.1c-256mb`: $6/мес, 1 GB storage
included, `expiresAt=None`. Free-база больше не удаляется. Paid-план даёт PITR
3 дня (Hobby); Recovery проверен 2026-12-16: `recoveryStatus=AVAILABLE`,
`startsAt=2026-12-12T23:11:46Z`. Off-site encrypted dump всё равно нужен.
У базы пустой IP allow-list (внешний доступ выключен). Workflow на время
дампа сам добавляет IP раннера через Render API и возвращает прежний список
(§5.6).

Render continuously backs up **paid** Postgres instances for point-in-time
recovery (PITR):

- Hobby workspace: 3-day recovery window.
- Pro or higher: 7-day recovery window.
- PITR cannot restore to within 10 minutes of the current time.
- A restore creates a new database; the original is untouched.

### 5.2 Фактические бэкапы

**Актуальный проверенный бэкап (2026-12-22):**
Ежедневный `Database backup` зелёный 7 дней подряд (2026-12-16…2026-12-22, run
`51016038638` за 2026-12-22); плановый `Weekly restore drill` 2026-12-20 (run
`50608198315`) — **success**. Исходный базовый артефакт `birge-20261216-0915.dump.gpg`
(55 762 байта, revision `d4a7e1f9b2c3`, 18 таблиц), SHA-256 зашифрованного файла
`d07f856d90d566055f14e25cc91cbe49cc2d40331c546ff27e9d225cf7d5ebfb`, plaintext —
`b6ac037ce723b84afc1a4f1dbcfc8a9b1239b7e3091989ff8a50dfc3253429ad`.

Локальный бэкап 2026-12-11:

| Поле | Значение |
| --- | --- |
| Файл | `.backups/birge-20261211-0849.dump.gpg` |
| Формат | PostgreSQL custom dump, `pg_dump` 18.7 |
| Источник | `birge_production`, PostgreSQL 18 (Render) |
| Размер | 108 KB plaintext; 54 KB encrypted |
| Alembic revision | `b8d4f0a2c7e1` |
| Plaintext SHA-256 | `2b2ed92d82ba1b748b444c4b9b87cce8987dca42c8900029846d523336f27b66` |
| Encrypted SHA-256 | `7bc767c246491b2ce282eaee0bd4b3219f46d3f752130040b1c67f94fffb7efd` |
| Шифрование | GPG symmetric AES256, passphrase вне репозитория: `$HOME/birge-keys/birge-20261115-1103.key` + escrow (§5.5) |
| Restore | clean local PostgreSQL 18.7, `pg_restore` exit 0; 17/17 counts matched; revision matched; `/ready` 200; `/health` 200 |
| Внешняя копия | Cloudflare R2 `s3://birge-backups/birge/backups/birge-20261211-0849.dump.gpg`; SHA-256 verified 2026-12-11 |

Counts (17 таблиц): `abuse_reports=0, alembic_version=1, audit_logs=74,
chat_messages=8, funnel_events=3119, login_codes=2, oauth_identities=5,
push_subscriptions=1, refresh_sessions=39, reviews=21, sms_codes=3,
telegram_auth_challenges=1, telegram_bindings=3, trip_inquiries=9,
trip_requests=18, trips=45, users=9`.

Plaintext-дамп после шифрования, restore и проверки расшифровки удалён. Ключ
хранится отдельно от зашифрованного дампа; не коммитьте ни дамп, ни ключ.
Restore выполнен в новом пустом локальном кластере PostgreSQL 18.7, не на
отдельной машине. На 2026-12-16 clean-host restore выполнен в CI (§5.5.2),
escrow check подтверждён (§5.5.1). Временный IP `92.62.77.247/32` добавлен только на время дампа;
allow-list снова `[]`. Артефакт `2026-11-28` заменён.

### 5.3 Как сделать следующий внешний дамп

1. Убедитесь, что установлен клиент PostgreSQL **не старше** сервера (сейчас
   сервер PostgreSQL 18 на Render; подойдёт `pg_dump` 18.x, проверено на 18.7).
   Встроенный `pgserver` 16.2 для дампа с сервера 18 не подходит.
2. Получите external connection string через CLI, не печатая его:

   ```bash
   umask 077
   render pg get birge-postgres --include-sensitive-connection-info -o json      > /tmp/birge-pg.json
   # извлеките connectionInfo.externalConnectionString в защищённый файл;
   # не выводите JSON/URL на экран и удалите /tmp/birge-pg.json после
   ```

   Не запускайте `render pg get` без redirect: флаг
   `--include-sensitive-connection-info` печатает пароль в stdout.
3. Временно добавьте текущий IP:

   ```bash
   IP=$(curl -sS https://api.ipify.org)
   render pg update birge-postgres \
     --ip-allow-list "cidr=$IP/32,description=temp-backup-$(date -u +%Y%m%d)" \
     --confirm
   ```

4. Снимите дамп и сразу закройте доступ (даже при ошибке):

   ```bash
   pg_dump "$DATABASE_URL" \
     --format=custom --no-owner --no-acl --lock-wait-timeout=30s \
     --file "birge-$(date -u +%Y%m%d-%H%M).dump"
   render pg update birge-postgres --clear-ip-allow-list --confirm
   ```

   Проверьте, что `ipAllowList` снова пуст.
5. Зафиксируйте plaintext SHA-256, зашифруйте и проверьте расшифровку:

   ```bash
   export BIRGE_BACKUP_KEY="$HOME/birge-keys/birge-20261115-1103.key"
   sha256sum birge-YYYYMMDD-HHMM.dump
   gpg --batch --pinentry-mode loopback --symmetric --cipher-algo AES256 --s2k-digest-algo SHA512 \
     --passphrase-file "$BIRGE_BACKUP_KEY" \
     --output birge-YYYYMMDD-HHMM.dump.gpg birge-YYYYMMDD-HHMM.dump
   sha256sum birge-YYYYMMDD-HHMM.dump.gpg
   gpg --batch --pinentry-mode loopback --decrypt --passphrase-file "$BIRGE_BACKUP_KEY" \
     --output /tmp/verify.dump birge-YYYYMMDD-HHMM.dump.gpg
   cmp birge-YYYYMMDD-HHMM.dump /tmp/verify.dump
   ```

6. Удалите plaintext и `/tmp/verify.dump`, создайте manifest с counts,
   revision, checksums и результатом restore drill.
7. Выгрузите `.gpg`, `.sha256` и manifest в private off-site storage; ключ
   храните вне репозитория (`$HOME/birge-keys`) и в escrow (password manager +
   второй носитель), никогда рядом с дампом. В `.backups` ключей быть не должно.
   Готовый помощник — `scripts/backup_upload.py` (Yandex Disk или S3):

   ```bash
   cp scripts/backup_upload.env.example .backups/.upload.env  # заполнить локально
   python scripts/backup_upload.py yandex --stamp YYYYMMDD-HHMM --dry-run
   python scripts/backup_upload.py yandex --stamp YYYYMMDD-HHMM
   python scripts/backup_upload.py verify --target yandex --stamp YYYYMMDD-HHMM
   ```

   Скрипт отказывается загружать `*.key`, `.env` и plaintext-дампы, сверяет
   локальный SHA-256 перед загрузкой и после неё.

### 5.4 Перед миграцией или рисковой операцией

1. Render Dashboard → Postgres → **Recovery** (для paid) → создать on-demand
   backup.
2. Записать timestamp и Alembic revision в deployment notes.
3. Для paid-базы — дополнительно сделать внешний encrypted dump по §5.3.

### 5.5 Key custody и escrow

Ключи вынесены из `.backups` 2026-12-04. На рабочей машине они лежат в
`$HOME/birge-keys` (вне git, ACL только для текущего пользователя), резервные
копии — в password manager и у второго держателя. В репозитории и в папке с
дампами ключей нет; CI отклоняет коммит с tracked `*.key`, `*.pem`, `*.p12`,
`*.pfx` или plaintext `*.dump`.

Правила:

- парольная фраза бэкапа и `PII_ENCRYPTION_KEY` — разные секреты с разной
  процедурой ротации;
- ключ никогда не загружается в Yandex Disk/S3 вместе с дампом: `backup_upload.py`
  это запрещает, не ослабляйте проверку;
- `PII_ENCRYPTION_KEY` нельзя менять простой заменой env: сначала двухключевой
  decrypt + перешифрование данных, потом переключение (§5.5.3);
- доступ к ключу должен быть отзываемым; при увольнении/смене машины ротация
  обязательна.

#### 5.5.1 Чек-лист escrow

- [ ] passphrase бэкапа лежит в password manager (запись с датой создания);
- [ ] вторая копия — у второго держателя или на аппаратно зашифрованном
      носителе в другом физическом месте;
- [ ] обе копии проверены **расшифровкой** последнего дампа, а не чтением
      значения: `gpg --decrypt` + `pg_restore --list`;
- [ ] `pii_encryption.key` и `PII_ENCRYPTION_KEY` из Render сверены между собой
      вне чата и вне репозитория;
- [ ] в `.backups` и в рабочей копии нет `*.key`:
      `find . -name '*.key' -not -path './.git/*' -not -path '*/venv/*'` пуст;
- [ ] в git нет ключей: `git ls-files '*.key' '*.pem' '*.p12' '*.pfx' '*.dump'`
      пуст, CI-шаг `Reject tracked key material` зелёный;
- [ ] запись в RUNBOOK содержит только место хранения, без значения ключа.

**Проверка 2026-12-16.** Копия парольной фразы в Google Password Manager
(`BASELINE_BACKUP_KEY`) расшифровала `birge-20261216-0915.dump.gpg`; SHA-256
plaintext `b6ac037ce723b84afc1a4f1dbcfc8a9b1239b7e3091989ff8a50dfc3253429ad`
совпал с manifest. Локальный ключ даёт тот же хэш. Вторая копия у второго
держателя проверяется отдельно по этому чек-листу.

#### 5.5.2 Чек-лист restore drill на чистой машине

Цель — доказать, что дамп восстанавливается без рабочей копии, без `.backups` и
без локальных ключей.

- [ ] чистая VM/контейнер: нет репозитория, нет `.backups`, нет ключей, нет
      истории shell;
- [ ] установлены PostgreSQL-клиент 18.x (`pg_restore`, `psql`) и `gpg`;
      клиент не старше сервера. EDB binaries 18.7 уже стоят на рабочей машине
      (drill 2026-12-11); clean-machine drill всё равно выполняйте на отдельной VM;
- [ ] скачаны `.dump.gpg`, `.dump.gpg.sha256`, `.manifest.txt` из private
      storage;
- [ ] checksum зашифрованного файла совпал: `sha256sum -c`;
- [ ] passphrase введён вручную из escrow, не из файла в репозитории;
- [ ] расшифровка прошла, `pg_restore --list` читает архив;
- [ ] restore в отдельную базу прошёл с exit 0 (production не трогали);
- [ ] `alembic_version` совпал с manifest, counts основных таблиц совпали;
- [ ] read-only запросы по восстановленной БД проходят (`psql` по `users` и
      `trips`); backend и `/ready` в этом drill не проверяются: для них нужен
      checkout и env, это отдельная проверка на рабочей машине;
- [ ] в RUNBOOK записаны дата, машина, stamp, SHA-256, длительность, результат
      и расхождения;
- [ ] временная база и plaintext-дамп удалены.

**Проверка 2026-12-16 (CI, чистый хост).** Job `restore` в
`.github/workflows/backup.yml` (run `49761950340`, runner `ubuntu-latest`)
скачал из R2 `birge-20261216-0915.dump.gpg`, `.sha256` и manifest, сверил
SHA-256 `d07f856d90d566055f14e25cc91cbe49cc2d40331c546ff27e9d225cf7d5ebfb`,
расшифровал парольной фразой из GitHub secret и восстановил дамп в
одноразовый PostgreSQL 18. В runner не было рабочей копии, `.backups` и
локальных ключей. Результат: `restore ok: 18 tables, revision d4a7e1f9b2c3,
dump 20261216-0915`. Это доказывает restore без рабочей машины; escrow-копия
парольной фразы из password manager проверена 2026-12-16 расшифровкой (§5.5.1).

**Проверка 2026-12-13.** На рабочей машине SHA-256
`birge-20261211-0849.dump.gpg` совпал с `.sha256`, `gpg --decrypt` прошёл без
ошибок, копия в R2 сверена (`scripts/backup_upload.py verify --target s3
--stamp 20261211-0849`) и совпала с локальным файлом. Drill на чистой машине
**не выполнен**: чистого хоста нет (нет Docker, WSL, Windows Sandbox и VM),
passphrase из escrow недоступна, а `backup.yml` ещё не на GitHub и секретов
`BACKUP_DATABASE_URL`, `BIRGE_BACKUP_PASSPHRASE`, `S3_*` нет. Локальный
`pg_restore` 16.2 не читает дамп 18.7 (`unsupported version (0.1)`), поэтому
на чистом хосте нужен клиент 18.x. Для продолжения нужны чистый хост с `gpg`
и клиентом 18.x, passphrase из escrow и доступ к R2 (или три файла на
носителе).

#### 5.5.3 Ротация `PII_ENCRYPTION_KEY`

Реализовано в `pii_crypto.py` и `birge-backend/scripts/rotate_pii_key.py` (`AUD-030`):

1. Выставить в Render env `PII_ENCRYPTION_FALLBACK_KEYS=<текущий старый ключ>` и новый
   `PII_ENCRYPTION_KEY=<новый ключ>` (деплой 1: новые записи шифруются новым ключом,
   существующие строки расшифровываются через fallback).
2. Проверить план перешифрования и применить батчево без чтения в память всей таблицы:
   `python scripts/rotate_pii_key.py` (`--dry-run` по умолчанию), затем
   `python scripts/rotate_pii_key.py --apply --batch-size 100`.
3. Повторно запустить `python scripts/rotate_pii_key.py` и убедиться, что `users_updated == 0`,
   после чего убрать `PII_ENCRYPTION_FALLBACK_KEYS` из Render env.
4. Покрыто тестами в `birge-backend/tests/test_aud030_keys_and_backups.py`.

Без шагов 1–2 замена `PII_ENCRYPTION_KEY` делает существующие значения
нечитаемыми.

### 5.6 Автоматический dump и weekly restore (обновлено 2026-12-30)

Ежедневный dump и еженедельный restore выполняет `.github/workflows/backup.yml`
через `scripts/db_backup.py`; загрузка и скачивание — `scripts/backup_upload.py`.

Расписание:

- **каждый день 02:20 UTC** — `pg_dump` custom, SHA-256 plaintext, GPG AES256
  (SHA-512 S2K), проверка расшифровкой и `pg_restore --list`, manifest с
  counts и Alembic revision, загрузка `.gpg`, `.sha256` и manifest в R2, затем
  сверка удалённого SHA-256. Plaintext удаляется до загрузки;
- **каждое воскресенье 03:20 UTC** — скачивает последний дамп из R2, сверяет
  checksum, расшифровывает и восстанавливает в одноразовый PostgreSQL 18
  внутри job, затем сверяет набор таблиц и Alembic revision с manifest.
  Scratch-база удаляется вместе с job; данные в логи не печатаются.

Секреты репозитория (Settings → Secrets and variables → Actions):

| Имя | Назначение |
| --- | --- |
| `BACKUP_DATABASE_URL` | external connection string production |
| `BIRGE_BACKUP_PASSPHRASE` | парольная фраза GPG (та же, что в escrow) |
| `S3_ENDPOINT_URL`, `S3_BUCKET` | адрес и имя бакета R2 |
| `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY` | ключ R2 с правом записи и чтения |
| `RENDER_API_KEY` | Render API key с доступом Postgres read & write: открыть и вернуть IP allow-list |

Repository variable: `RENDER_POSTGRES_ID=dpg-dbs1f6afngtc73bfaju0-a`.

Сеть: у production Postgres пустой allow-list, поэтому job `dump` перед
дампом добавляет публичный IP раннера (`/32`) через Render API
(`GET`/`PATCH /v1/postgres/{id}`), сохраняет прежний список и в шаге
`if: always()` возвращает его и сверяет. Если job жёстко прерван между
шагами, проверьте `ipAllowList` вручную. Для self-hosted runner с
фиксированным IP можно задать repository variable `BACKUP_RUNNER`.

Ручной запуск (workflow в `origin/main` с 2026-12-16):

```bash
gh workflow run "Database backup" -R Nur-collab/birge-professional -f mode=dump
gh workflow run "Database backup" -R Nur-collab/birge-professional -f mode=restore
```

Также Actions → **Database backup** → Run workflow, режим `dump` или
`restore`. Локально:

```bash
export DATABASE_URL="postgresql://..."        # не печатать в логи
export BIRGE_BACKUP_PASSPHRASE_FILE="$HOME/birge-keys/birge-20261115-1103.key"
python scripts/db_backup.py dump             # .backups/birge-<stamp>.dump.gpg
python scripts/db_backup.py dump --upload s3
python scripts/db_backup.py latest
python scripts/db_backup.py verify --stamp <stamp>
python scripts/backup_upload.py download --target s3
python scripts/db_backup.py restore --stamp <stamp> --database-url "$SCRATCH_URL"
```

Скрипт не печатает пароль БД (`Source: host:port/db`), удаляет plaintext после
проверки, запрещает restore поверх источника и проверяет, что расшифрованный
файл совпадает с manifest по SHA-256.

Граница counts: counts в manifest снимаются сразу после dump. Если production
пишет в это время, точное сравнение даст ложный сигнал, поэтому weekly job
сверяет набор таблиц и revision, а counts проверяет только с флагом
`--strict-counts` во время ручного drill.

**Проверка 2026-12-16.** `mode=dump` (run `49761756891`): allow-list открыт
(`entries: 1`), создан `birge-20261216-0915.dump.gpg` (55 762 байта,
revision `d4a7e1f9b2c3`, 18 таблиц), SHA-256
`d07f856d90d566055f14e25cc91cbe49cc2d40331c546ff27e9d225cf7d5ebfb`,
загружен в R2, manifest сохранён артефактом `backup-manifest`; allow-list
возвращён (`entries: 0`), после job — `[]`. `mode=restore` (run
`49761950340`): `restore ok: 18 tables, revision d4a7e1f9b2c3, dump
20261216-0915` на чистом GitHub runner. Первый прогон dump 2026-12-16
упал из-за пустого allow-list (run `49754019828`), после коммита `7a4cc77`
прошёл. PITR: `recoveryStatus=AVAILABLE`, `startsAt=2026-12-12T23:11:46Z`.

Escrow-копия парольной фразы проверена 2026-12-16 (§5.5.1). **Проверка
2026-12-22:** ежедневный `Database backup` зелёный 7 дней подряд (2026-12-16…2026-12-22),
первый плановый weekly restore 2026-12-20 (run `50608198315`) — **success**.
**Проверка 2026-12-30:** GitHub Secrets `TELEGRAM_BOT_TOKEN` и
`TELEGRAM_ADMIN_CHAT_ID` заданы. Тестовая доставка Telegram-алерта проверена
тем же способом, что в `backup.yml` / `load-soak.yml`: `sendMessage` вернул
HTTP 200 (`ok: true`, `message_id: 231`, чат `8862600586`).

### 5.7 Очистка legacy-аватаров с телефоном (AUD-034)

Порядок для production (выполнен 2026-12-16):

1. Убедиться, что есть свежий проверенный бэкап (§5.6); apply без бэкапа не
   запускать.
2. Временно открыть свой IP в Render allow-list (как в §5.3) и получить
   external connection string без вывода на экран.
3. Запустить dry-run из `birge-backend`; примеры печатаются с маской `?u=***`:

   ```bash
   python scripts/cleanup_legacy_avatars.py --database-url "$DATABASE_URL"
   ```

4. Если число совпадает с ожидаемым, выполнить запись и повторить dry-run:

   ```bash
   python scripts/cleanup_legacy_avatars.py --database-url "$DATABASE_URL" --apply --confirm
   python scripts/cleanup_legacy_avatars.py --database-url "$DATABASE_URL"
   ```

   Ожидаемый результат после apply: `Matched legacy phone avatars: 0`.
   Скрипт меняет только URL вида `https://i.pravatar.cc/150?u=<цифры>` на
   `https://i.pravatar.cc/150`; остальные фото не трогает.
5. Сразу вернуть allow-list (`render pg update birge-postgres
   --clear-ip-allow-list --confirm`) и проверить `ipAllowList: []`; удалить
   временные файлы с connection string.

**Проверка 2026-12-16:** dry-run — 2 (`user_id=1`, `user_id=2`), apply —
`Updated rows: 2`, повторный dry-run — 0; allow-list до и после — `[]`.

## 6. Restore drill

Never test a restore against production. Use a temporary database or a recovery
instance and point only staging at it.

### 6.1 Выполнено 2026-12-11

- fresh dump `birge-20261211-0849` (revision `b8d4f0a2c7e1`);
- new empty local PostgreSQL 18.7 cluster (official EDB binaries), `pg_restore`
  and `psql` 18.7;
- `pg_restore` exit 0; all 17 table counts matched production; `alembic current`
  = `b8d4f0a2c7e1` (head); `alembic check` — `No new upgrade operations detected`;
- backend started against the restored DB: `/ready` = 200, `/health` = 200;
- production data was not changed; temporary IP was removed and allow-list is
  `[]`;
- this was a clean local cluster, not a separate clean machine. A clean-host
  restore ran in CI on 2026-12-16 (§5.5.2); the escrow check passed (§5.5.1).

### 6.2 Повтор drill на свободной БД

Перед началом нужен чистый хост и ключ из escrow — чек-лист в §5.5.2.

1. Создайте временную базу (локально или отдельный Render instance). Не
   указывайте на production.
2. Восстановите дамп:

   ```bash
   pg_restore --no-owner --no-acl --clean --if-exists \
     -d "$RESTORE_DATABASE_URL" birge-YYYYMMDD-HHMM.dump
   ```

   Для PG16 и дампа PG18 удалите только строку `SET transaction_timeout = 0;`
   либо используйте сервер 18.
3. Проверьте:

   ```bash
   cd birge-backend
   DATABASE_URL="$RESTORE_DATABASE_URL" alembic current
   DATABASE_URL="$RESTORE_DATABASE_URL" alembic check
   ```

4. Сравните counts основных таблиц с production snapshot и проверьте
   `audit_logs`, `alembic_version`.
5. Запустите backend против восстановленной БД с `ENVIRONMENT=test`, пустыми
   `REDIS_URL`/Telegram/Sentry и проверьте `/ready` и read-only запрос
   (`/users/me` после логина или `/health` + `/ready`).
6. Запишите timestamp, длительность, checksum и любые расхождения. Удалите
   временную БД.

### 6.3 Paid PITR

1. В Render Postgres → **Recovery** запустить PITR на timestamp до инцидента;
   новый instance назвать `birge-restore-YYYYMMDD`.
2. Дождаться available и взять internal connection string.
3. Направить временный staging/one-off job на recovery DB; production не
   менять.
4. Проверить `/ready`, login, read-only trips, counts и `audit_logs`.
5. При реальном восстановлении обновить production `DATABASE_URL`, redeploy,
   повторить smoke checks, старый instance держать до приёмки.

## 7. Migration and rollback rules

- Migrations run through Render **Pre-Deploy Command** on paid; on the current free deployment they run in the start command:
  `alembic upgrade head`.
- Do not run migrations concurrently from multiple web instances.
- Roll back application code through Render's deploy history; do not edit an
  applied Alembic revision.
- If a migration caused data loss, stop writes, take a logical backup if
  possible, and use PITR to a timestamp before the migration. Reconcile the
  Alembic revision after restoring.
- A staging restore drill must pass before a production migration that changes
  or drops existing data.

## 8. Verification checklist

- [x] Production использует отдельные БД, Redis и секреты; staging ещё не поднят.
- [ ] Staging создан с отдельными БД/Redis/секретами.
- [x] Внешний доступ к Postgres закрыт; временный IP для дампа удалён,
      `ipAllowList` пуст.
- [x] В `.backups` нет ключей; CI отклоняет tracked `*.key`/`*.pem`/`*.p12`/
      `*.pfx`/`*.dump`; ключи в `$HOME/birge-keys` вне git.
- [x] Clean-host restore drill (CI, §5.5.2) и escrow-копия (§5.5.1) выполнены
      и записаны 2026-12-16 (AUD-030).
- [x] Legacy-аватары с телефоном в URL очищены в production 2026-12-16
      (2 строки, повторная проверка — 0; §5.7, AUD-034).
- [x] `/health` проходит; Render `healthCheckPath` переключён на `/health`; `/ready` проверяется после deploy и вручную.
- [ ] Telegram `getWebhookInfo` без `last_error_message`; `/bot/webhook` без
      secret возвращает 403.
- [ ] Привязанный номер получает код; `/auth/send-code` возвращает 200 с
      нейтральным ответом без `tg_linked`/канала доставки.
- [ ] Telegram-first: `/auth/telegram-challenge` → `status=verified` →
      `/complete` выдаёт сессию; expired/consumed challenge отклоняется.
- [ ] В login response нет `refresh_token`; `birge_refresh` — `HttpOnly`,
      `Secure`, `SameSite=Lax`, `Path=/api/auth`.
- [ ] `Set-Cookie` доходит через Vercel `/api/auth` без изменений.
- [ ] `POST /api/auth/refresh` без `X-CSRF-Token` — 403; с валидным — 200 и
      ротация cookie.
- [ ] Перезагрузка SPA восстанавливает сессию через refresh без доступа JS к
      refresh token.
- [ ] Vercel `ORIGIN_SECRET` = Render `AUTH_PROXY_SECRET`; поддельный
      `X-Forwarded-For` не сбрасывает лимит; direct Render с поддельным
      `x-auth-client-ip` без подписи не сбрасывает bucket.
- [ ] Два клиента за одним Vercel edge имеют независимые лимиты.
- [ ] CGNAT (`100.64.0.0/10`) лимитируется по адресу.
- [x] Postgres переведён на paid `0.1c-256mb`; `expiresAt=None` проверен 2026-12-11.
- [x] Логический бэкап снят, зашифрован, checksum записан (2026-12-16, revision `d4a7e1f9b2c3`; §5.6).
- [x] Restore проверен: локально на PostgreSQL 18.7 (2026-12-11) и в CI на чистом runner (2026-12-16, 18 таблиц, revision `d4a7e1f9b2c3`).
- [x] Внешняя копия `.gpg` + checksum + manifest загружена в private storage (Cloudflare R2; актуальный проверенный дамп — `birge-20261216-0915.dump.gpg`, ранее `birge-20261211-0849.dump.gpg`).
- [ ] Sentry alert на `auth.proxy=unsigned` и на новые issues проверен
      тестовым уведомлением.
- [ ] Задан `VITE_SENTRY_RELEASE`/release из commit SHA для source maps.
- [ ] `ALLOWED_ORIGINS` совпадает с production frontend.

Render setup, secret entry и paid PITR restore требуют dashboard access и
остаются ручными шагами.

## 9. Postgres paid plan — completed 2026-12-11

`birge-postgres` переведён in-place на paid `0.1c-256mb` — **$6/мес**;
`expiresAt=None`. Hobby workspace остаётся бесплатным; Render Pro не требуется.
PITR 3 дня по плану Hobby; Recovery проверен 2026-12-16: `recoveryStatus=AVAILABLE`
с `2026-12-12T23:11:46Z`.

### Статус на 2026-12-17

- [x] Paid plan `0.1c-256mb` включён; `expiresAt=None`; status `available`.
- [x] `/health` и `/ready` — 200 (2026-12-17); counts и `alembic current` совпали с restore.
- [x] Свежий encrypted dump и off-site copy есть; SHA-256 проверен.
- [x] Restore проверен: PostgreSQL 18.7 (2026-12-11) и clean-host CI (2026-12-16, 18 таблиц, revision `d4a7e1f9b2c3`).
- [x] PITR 3 дня подтверждён в Render Recovery (2026-12-16: AVAILABLE с `2026-12-12T23:11:46Z`).
- [x] Daily encrypted dump и weekly restore автоматизированы (`backup.yml`, §5.6); плановый dump 2026-12-17 — success, первый плановый weekly restore — 2026-12-20.
- [x] Production больше не зависит от free-базы: expiry снят.

### Параметры paid-плана

- план: `0.1c-256mb`, **$6/мес**, 0.1 CPU / 256 MB RAM, 100 connections;
- включён 1 GB SSD; дополнительное storage — $0.30/GB/мес;
- **PITR 3 дня** на Hobby; logical exports хранятся 7 дней;
- database, hostname и `DATABASE_URL` не меняются;
- при смене compute plan Render кратко останавливает БД — окно на несколько
  минут; данные сохраняются;
- 256 MB RAM — тот же размер, что у free; для текущей нагрузки этого
  достаточно, при росте — `0.5c-1g` ($19/мес).

### Timeline

| Date | Action |
| --- | --- |
| 2026-11-27 | Baseline dump, restore drill на PG18.6 и credential rotation — **выполнено**. |
| 2026-12-11 | Paid plan `0.1c-256mb` включён; свежий dump, restore на PG18.7 и R2 copy проверены; `/health` и `/ready` — 200. |
| 2026-12-14 | Free expiry больше не применяется; paid-база остаётся. |
| 2026-12-16 | Daily dump и clean-host restore в CI прошли; escrow проверен; плановый dump 2026-12-17 — success. |

Targets: **RPO ≤ 24 часа** для off-site dump; PITR даёт восстановление на
точку внутри 3 дней. **RTO ≤ 2 часа** (restore + smoke).

### Baseline dump and restore

Актуальный артефакт и команды — §5.2–§5.3. Кратко:

```bash
# 1. temporary IP in Render allow-list
# 2. pg_dump 18.7
pg_dump "$DATABASE_URL" --format=custom --no-owner --no-acl \
  --file "birge-$(date -u +%Y%m%d-%H%M).dump"

# 3. remove IP immediately
render pg update birge-postgres --clear-ip-allow-list --confirm

# 4. checksum + encrypt
export BIRGE_BACKUP_KEY="$HOME/birge-keys/birge-20261115-1103.key"
sha256sum birge-YYYYMMDD-HHMM.dump
gpg --batch --pinentry-mode loopback --symmetric --cipher-algo AES256 --s2k-digest-algo SHA512 \
  --passphrase-file "$BIRGE_BACKUP_KEY" \
  --output birge-YYYYMMDD-HHMM.dump.gpg birge-YYYYMMDD-HHMM.dump
```

Verify: restore exits 0, `alembic_version` matches production, core tables have
the same counts, `/ready` passes against the restored database, and a read-only
trip/login query succeeds. Record dump timestamp, SHA-256, counts and duration in
the manifest.

### Security rules

- Encrypt dumps before storing them off Render; restrict backup location; never
  commit dumps, checksums, manifests or keys.
- Keep Postgres external access blocked outside the short dump window.
- Do not run migrations concurrently from multiple instances.
- Alert on backup failure, `/ready` failure and Sentry error spikes.
- Restore path tested 2026-12-11; repeat before risky migrations.
- Do not put Render DSNs/passwords in docs, git, chat or shell history.

## 10. Credential rotation — 2026-11-27

Ротация выполнена после того, как старый default DSN попал в диагностический
вывод. Пароли и connection strings в этом документе не хранятся.

| Поле | Значение |
| --- | --- |
| Причина | старый default credential считался скомпрометированным |
| Новый default | `birge_app_20261127` |
| Старый default | `birgepostgres_csld_user` удалён из Render; original user деактивирован, его объекты сохранены |
| `DATABASE_URL` | обновлён на нового пользователя, internal host Render |
| Deploy | `dep-dc4irdei0phs73ad4df0` — `live`, commit `1255702` (на момент ротации; текущий деплой — §0) |
| Проверка | `/ready` → 200; новый пользователь входит как `birge`, 12/12 таблиц имеют SELECT/INSERT/UPDATE/DELETE, 11/11 sequences — USAGE |
| IP allowlist | `[]`; временный доступ закрыт |
| Секреты | новые credentials только в Render; в git/доки/чат не попадали |

Порядок будущей ротации:

1. Render Dashboard → Postgres → Info → Credential Rotation → **+ New default
   credential**.
2. До переключения проверить новым подключением `SELECT 1`, доступ к таблицам и
   последовательностям; не менять `DATABASE_URL` вслепую.
3. Обновить `DATABASE_URL` у `birge-api`, выполнить deploy, проверить `/ready`
   и read-only запрос.
4. Убедиться, что у старого пользователя `openConnections = 0`, затем удалить
   его. Render деактивирует original user, но сохраняет принадлежащие ему
   объекты.
5. Не совмещать ротацию с изменением compute plan Postgres. Держать свежий
   encrypted dump до и после.

## 11. Render Postgres paid upgrade (in place)

**Статус: выполнено 2026-12-11.** `birge-postgres` переведён in-place на paid
`0.1c-256mb`; `expiresAt=None`. Переезд на Neon отменён. Раздел оставлен как
запись решения и процедуры.

### 11.1 Решение и стоимость

| Параметр | Значение |
| --- | --- |
| План | `0.1c-256mb` |
| Цена | **$6/мес** (+ налоги); Hobby workspace — $0 |
| Compute | 0.1 CPU, 256 MB RAM, 100 connections |
| Storage | 1 GB SSD включён; далее $0.30/GB/мес |
| PITR | 3 дня на Hobby; 7 дней только на Pro (+$25/мес) |
| Logical exports | 7 дней |
| Простой при upgrade | несколько минут; данные и DSN сохраняются |
| Free DB | больше не применяется; `expiresAt=None` |

Переезд не нужен: меняется только compute plan. `DATABASE_URL`, hostname,
пользователь и пароль остаются прежними; backend deploy не требуется.
PITR 3 дня — достаточный минимум; daily encrypted dump всё равно нужен для
off-site копии и защиты от потери аккаунта.

### 11.2 Порядок upgrade

1. **Preflight:** проверить, что в Render привязана карта и доступен billing;
   сверить цену `0.1c-256mb` в Dashboard.
2. Снять свежий encrypted dump по §5.3; проверить checksum и manifest.
3. Render Dashboard → `birge-postgres` → **Plan** → **Compute** → выбрать
   `0.1c-256mb` → Review → **Update compute**.
4. Дождаться статуса `Available`; простой — несколько минут.
5. Проверить `/health` и `/ready`; counts, `alembic current`, login/refresh,
   read-only trips/users. Убедиться, что `DATABASE_URL` не изменился.
6. Открыть **Recovery** и убедиться, что PITR доступен (3 дня). Сделать
   on-demand logical export и скачать его.
7. Держать daily encrypted dump + weekly restore. Off-site copy и restore проверены 2026-12-11.

### 11.3 Acceptance criteria

- [x] В Render Plan показывает paid `0.1c-256mb`; expiry/free-ограничение ушло.
- [x] `/health` 200, `/ready` 200; counts и `alembic current` совпадают с restore.
- [ ] `DATABASE_URL` не менялся; backend deploy не потребовался — отдельно не проверяли; `/ready` работает.
- [x] PITR 3 дня доступен (2026-12-16: Recovery AVAILABLE с `2026-12-12T23:11:46Z`); daily dump/restore в CI проверены 2026-12-16.
- [x] Свежий encrypted dump и off-site copy есть; ключ хранится отдельно.
- [x] Free DB не удалена до подтверждения upgrade; `expiresAt=None`.

### 11.4 Риски

| Риск | Решение |
| --- | --- |
| Оплата $6/мес | карта привязана; следить за billing и storage |
| Краткий простой при upgrade | выполнить в низкий трафик; окно несколько минут |
| 256 MB RAM недостаточно | `0.5c-1g` $19/мес; текущей нагрузке хватает 256 MB |
| PITR только 3 дня | daily encrypted dump + off-site; при необходимости Pro 7 дней |
| Нет HA/SLA на $6 | принять для текущего этапа; критичный рост — отдельный paid-план |
| Ошибка после upgrade | вернуть compute plan/использовать dump; не удалять `birge-postgres` до проверки |

### 11.5 Что не делать

- Не создавать Neon project и не менять `DATABASE_URL`: переезд отменён.
- Не удалять `birge-postgres`: на нём production; paid-план подтверждён и проверен.
- Не включать Render Pro без необходимости: для PITR 3 дня достаточно Hobby.
- Не класть DSN/пароли в git, docs, issue или чат.
- Не ставить `/ready` в Render health check.

## 12. SLO, алерты и on-call (AUD-031)

### 12.1 Целевые SLI / SLO (скользящее окно 15 минут)

| SLI | Цель (SLO) | Порог `degraded` | Порог `breached` |
| --- | --- | --- | --- |
| Warm API Availability (`non-5xx / total`, без `/health`/`/ready`) | `>= 99.5%` | `< 99.5%` | `< 99.0%` |
| API Latency `p95` (без учёта cold-start free Render) | `< 800 ms` | `> 800 ms` | устойчиво `> 2000 ms` |
| Readiness (`/ready` DB + Redis) | `>= 99.9%` | однократный 503 | 2+ проверки подряд = 503 |

Текущие метрики и error budget доступны allowlisted-администратору на
`GET /admin/slo` (`slo_status`, `window`, `cumulative`, `dependencies`).

### 12.2 Правила оповещений (Alerting)

1. **Uptime / Availability:** внешний монитор (UptimeRobot / BetterStack) опрашивает `GET /health` каждые 5 минут (alert при 2 последовательных отказах); пост-деплой `/ready` обязателен.
2. **Sentry (Backend + Frontend):** alert rule на любое новое unhandled issue, всплеск HTTP `5xx`, и критическое предупреждение `auth.proxy=unsigned` (подписанный заголовок Vercel-прокси отсутствует).
3. **Render Dashboard / CLI:** уведомления на failed deploy, OOM (`512 MB` / `256 MB`), исчерпание соединений Postgres.
4. **PostgreSQL Backup / Expiry:** еженедельная проверка свежего `.dump.gpg`, `.sha256` и clean-machine restore (§5.5.2).

### 12.3 On-call инцидентный playbook

1. **Симптом 5xx / `breached` на `/admin/slo`:**
   - проверить `render logs --resources srv-dbs1hjrl550s73f6np5g --limit 200` (JSON field `request_id` и traceback) и Sentry;
   - проверить `/ready`: если `503` на DB — проверить Render Postgres connections/expiry/billing; если `503` на Redis — проверить `birge-redis`;
   - если деградация началась сразу после деплоя — выполнить **Rollback** в Render/Vercel к последнему рабочему deploy.
2. **Вынос фоновых циклов в отдельный воркер (при росте нагрузки / переходе на paid):**
   - запустить отдельный service `python -m worker` (с тем же `DATABASE_URL` / `REDIS_URL`);
   - выставить `WEB_BACKGROUND_LOOPS_ENABLED=false` на web-сервисах.

## 13. Self-hosted OSRM и геокодер для Бишкека / Кыргызстана

Публичные демо-серверы (`router.project-osrm.org`, `photon.komoot.io`, `nominatim.openstreetmap.org`) ограничены по RPS (Nominatim: `1 req/s`) и не подходят для пиков `1 000+ DAU`. Бэкенд поддерживает переключение через переменные окружения без изменения кода (`birge-backend/geo.py`):

- `OSRM_BASE_URL` (по умолчанию `https://router.project-osrm.org`)
- `PHOTON_BASE_URL` (по умолчанию `https://photon.komoot.io`)
- `NOMINATIM_BASE_URL` (по умолчанию `https://nominatim.openstreetmap.org`)
- `GEO_DISABLE_NOMINATIM_PACE=true` — отключает локальный лимит `1.1s` для собственного инстанса (включается автоматически, если `NOMINATIM_BASE_URL` не содержит `nominatim.openstreetmap.org`).

Выгрузка Кыргызстана (`kyrgyzstan-latest.osm.pbf`) с Geofabrik весит ~25–35 МБ:

1. **OSRM (Docker, MLD):**
   ```bash
   osrm-extract -p /opt/car.lua kyrgyzstan-latest.osm.pbf
   osrm-partition kyrgyzstan-latest.osrm
   osrm-customize kyrgyzstan-latest.osrm
   osrm-routed --algorithm mld kyrgyzstan-latest.osrm
   ```
   Обычно достаточно `512 MB–1 GB RAM` (дешёвый VPS $4–6/мес или отдельный private сервис).
2. **Photon (Elasticsearch/OpenSearch):** можно развернуть self-hosted с тем же дамп-файлом Кыргызстана (~1–2 GB RAM), либо подключить платный геокодер (Geoapify / LocationIQ / 2GIS).
3. Встроенная защита в `geo.py` работает и с публичными, и со своими эндпоинтами: **singleflight** объединяет одновременные одинаковые запросы в 1 внешний вызов, при HTTP `429` включается per-provider backoff (`Retry-After`, `30–300s`), фолбэки кэшируются на `60s`/`120s`, а `OSRM`-полилиния прореживается до `<=100` точек.
