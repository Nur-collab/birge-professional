# Birge — живой реестр аудита

Обновлено: **2027-01-01**.

Это единый журнал слабостей, багов, узких мест и выполненных исправлений.
Он не заменяет `docs/HANDOFF.md` и `docs/ROADMAP.md`: здесь хранится именно
аудиторский след — что нашли, что сделали, чем проверили и что осталось.

## Источники сверки

Реестр сверен 2026-11-30 с `.agents/MEMORY.md`, `docs/HANDOFF.md`,
`docs/ROADMAP.md`, `docs/CHAT_HISTORY.md`, `docs/MIGRATIONS.md`, текущими
тестами и историей `main` от `3cc590a` до `8805ac9`. Включены находки,
которые меняют безопасность, целостность данных, доступность или
пользовательский сценарий; декоративные правки и разовые chore-коммиты не
перечислены. Новая находка получает следующий `AUD-xxx`, старые записи не
переписываются задним числом.

## Как вести журнал

- Не удалять старые записи: менять только статус, добавлять дату, коммит,
  тесты и остаточный риск.
- Новые находки получают следующий свободный `AUD-xxx` и попадают в сводку.
- Если находка углубляется, дописывать в неё раздел `Углубление`, а не заводить
  дубликат без причины.
- Если исправление частичное, ставить `[~]` и явно перечислять, что именно
  осталось.
- Не записывать сюда секреты, токены, телефоны и платёжные реквизиты.

Статусы: `[x]` выполнено, `[~]` частично, `[ ]` открыто, `[!]` заблокировано,
`[?]` требует проверки.

## Сводка

| ID | Область | Severity | Статус | Кратко |
| --- | --- | --- | --- | --- |
| AUD-001 | Поездки / БД | critical | `[x]` | Гонки `seats_taken`, порядок блокировок, accept/complete/cancel/delete |
| AUD-002 | Realtime / SSE | high | `[x]` | SSE-сессии пинили соединения БД; отзыв и повторные 403 |
| AUD-003 | Платежи / приватность | high | `[x]` | Реквизиты водителя и чужие платёжные данные |
| AUD-004 | Backend / производительность | high | `[x]` | Таймауты/пул PostgreSQL, блокировки event loop, лишние запросы |
| AUD-005 | Гео / мобильный UX | medium | `[x]` | Точность reverse-geocode, клавиатура, загрузки, завершение поездки |
| AUD-006 | Тестовая инфраструктура | high | `[x]` | Не было реальных PostgreSQL-тестов конкурентности |
| AUD-007 | Удаление аккаунта / заявки | medium | `[x]` | Окно между снимком ID и блокировками закрыто user-локами |
| AUD-008 | Нагрузка | medium | `[x]` | Mixed-soak, p95, насыщение пула, 30-мин прогон, recycle и pre_ping; ночная job добавлена |
| AUD-009 | CI / проверка | medium | `[x]` | GitHub Actions проверен: CI, PG-тесты, frontend и ночной load-soak зелёные |
| AUD-010 | Эксплуатация | high | `[~]` | Staging, план платного Render, свежий backup и restore drill |
| AUD-011 | Обычный suite | medium | `[x]` | SQLite не проверяет row locks; добавлен отдельный PostgreSQL-модуль |
| AUD-012 | Auth / сессии / proxy | critical | `[x]` | Access token в URL, replay refresh, доверие proxy/IP, публичные профили |
| AUD-013 | Приватность / данные | high | `[x]` | PII/OTP, экспорт/удаление, EXIF и participant-only профили |
| AUD-014 | Production baseline | high | `[x]` | Constraints, shared limits/PubSub, probes/logs, supply chain |
| AUD-015 | Frontend / mobile | medium | `[x]` | Async search, seats/review, карты, a11y/i18n, WebView-баги |
| AUD-016 | Cold start / доступность | medium | `[~]` | Render cold start смягчён, но free instance всё ещё засыпает |
| AUD-017 | Вход без Telegram | medium | `[~]` | Уровень 2 (`phone + password`) и `CodeDeliveryProvider` реализованы; внешний SMS/WA-шлюз по решению |
| AUD-018 | Узкие места / блокировки | high | `[x]` | WS event-loop, reminder DB pinning, cleanup locks и обход `is_blocked` закрыты |
| AUD-019 | Масштабирование / модерация | medium | `[x]` | Redis-лимитер SSE, atomic reminder claim, сортировка `matches`, отмена при бане |
| AUD-020 | Мобильный UX / навигация | medium | `[x]` | Боковая панель профиля, вкладка «Активные», объединённый хаб «Мои поездки» |
| AUD-021 | Продукт / заявки | medium | `[x]` | Пассажир не указывал число людей и договорную цену; у водителя не было «договорной» |
| AUD-022 | Auth / вход | high | `[~]` | Google OAuth Web включён на проде (`GOOGLE_CLIENT_ID` / `VITE_GOOGLE_CLIENT_ID`); остаток: Apple OAuth (платный Developer account) |
| AUD-023 | UI / экран поездки | medium | `[x]` | Экран поездки перегружен: sticky-маршрут, одно действие, сворачиваемые блоки |
| AUD-024 | Навигация / состояние | high | `[x]` | `activeTrip` перезаписывался «заглушкой» из хаба «Мои поездки» и ломал вкладки |
| AUD-025 | Карта / пассажир | high | `[x]` | У попутчика карта рисовала прямую линию: заглушка без координат + fallback в центр города |
| AUD-026 | CI / безопасность | medium | `[x]` | Красный `gitleaks` по ложным срабатываниям в коммите `5e42447` и отсутствие кэша Gradle в `mobile-build.yml` |
| AUD-027 | Auth / OAuth | critical | `[x]` | Отозванный access token больше не привязывает OAuth-identity к чужому аккаунту |
| AUD-028 | Поездки / приватность | critical | `[x]` | `/trips/matches` и feed маскируют точные адреса и координаты до района |
| AUD-029 | Поездки / удаление | critical | `[x]` | Soft delete сохраняет поездку, чат и заявки; destructive delete закрыт |
| AUD-030 | Backups / ключи | critical | `[x]` | Ключи в `$HOME/birge-keys`; 2026-12-16 CI dump/upload и restore на чистом runner прошли (`birge-20261216-0915`, 18 таблиц, revision `d4a7e1f9b2c3`), escrow-копия парольной фразы расшифровала дамп и совпала по SHA-256 |
| AUD-031 | P1 backlog | high | `[~]` | Сводный список P1-находок (доработаны SLO `/admin/slo`, `worker.py`, Web Push VAPID, Android Keystore `refresh_token`, Android FCM push, retention отзывов и фото; остаются staging, iOS, KYC и внешние алерты) |
| AUD-032 | Backend / аудит 2026-12-03 | high | `[x]` | TOCTOU OTP, state-machine поездок, рекуррентное автозавершение, Lua/SSE/WS, N+1, индексы и безопасность |
| AUD-033 | Frontend / Mobile / PWA | high | `[~]` | Баг самоотзыва, поллинг/PWA, Web Push + Android Keystore `refresh_token`; остаток: iOS Keychain, нативный OAuth и iOS APNs/FCM |
| AUD-034 | Приватность / аватар | medium | `[x]` | Новые аккаунты без телефона в URL; 2026-12-16 очищены 2 старых URL, повторная проверка — 0 |
| AUD-035 | Поездки / state machine | medium | `[x]` | Будущую scheduled-поездку нельзя начать или завершить до её даты |
| AUD-036 | Заявки / даты | medium | `[x]` | Заявка и принятие сверяют дату поездки пассажира и водителя |
| AUD-037 | Поездки / валидация | low | `[x]` | Поездку с датой в прошлом нельзя создать |
| AUD-038 | Rate limit / Redis | high | `[x]` | Circuit breaker + fail-closed (503) для auth/OTP/OAuth/телефона; обычные лимиты — fallback на память |
| AUD-039 | Auth / производительность | medium | `[x]` | Поиск телефона сначала идёт по индексу; LIKE только для legacy |
| AUD-040 | CORS / конфигурация | medium | `[x]` | Legacy CORS-домены убраны; production fallback — только canonical origin |
| AUD-041 | Push / SSRF | low | `[x]` | Endpoint проверяется по DNS при подписке и перед отправкой |
| AUD-042 | Поиск / производительность | low | `[x]` | `/trips/matches` получил bbox/date prefilter и pagination; p95 снижен |
| AUD-043 | Удаление аккаунта / приватность | medium | `[x]` | Чат и автор отзывов обезличиваются; политика описывает фактическое хранение при выключенном retention |
| AUD-044 | Документация | low | `[x]` | AUD-030 и ROADMAP синхронизированы с paid Postgres и свежим бэкапом |
| AUD-045 | Эксплуатация / бэкапы | high | `[x]` | `backup.yml` на GitHub, секреты и `RENDER_POSTGRES_ID` заданы; dump run `49761756891` и restore run `49761950340` зелёные 2026-12-16; PITR AVAILABLE; первый плановый прогон 2026-12-20 проверить в Actions |
| AUD-046 | Realtime / UI | medium | `[x]` | Шторм уведомлений водителя, гонка polling `Matches`, потеря SSE-заявки |
| AUD-047 | Удаление аккаунта / запись | medium | `[x]` | Гонка удаления с чатом, вопросом и отзывом закрыта user-lock в путях записи |
| AUD-048 | Фото профиля / удаление | medium | `[x]` | Загрузка фото блокирует строку пользователя и не перезаписывает очищенный профиль |
| AUD-049 | Производительность / panic | low | `[x]` | Имя/телефон снимаются до `db.close()`; Telegram-запрос не обращается к ORM после закрытия сессии |
| AUD-050 | Auth / OTP-бюджет | low | `[x]` | Атомарная проверка phone+global бюджетов: отказ не расходует другой счётчик |
| AUD-051 | Отзывы / права | low | `[x]` | `create_review` требует прямой завершённый `TripRequest` даже для завершённой поездки (`AUD-051`) |
| AUD-052 | Публичные профили / приватность | low | `[x]` | Удалённые и заблокированные профили скрываются как 404 в `/users/{id}` и `/users/{id}/public` (`AUD-052`) |
| AUD-053 | Telegram / удаление аккаунта | medium | `[x]` | Legacy-привязки удаляются по правилам поиска; миграция `b7d4e9f2a6c1` заполняет `phone_normalized` |
| AUD-054 | Retention / отзывы | medium | `[x]` | `passenger_cancelled` входит в терминальные статусы; legacy-отзывы без `trip_id` удаляются, новые всегда получают `trip_id` |
| AUD-055 | Frontend / активная поездка | low | `[x]` | Legacy-кеш без `storageUserId` удаляется; `/trips/:id` не рендерится до серверной гидратации |
| AUD-056 | Backend / заголовки ошибок | low | `[x]` | 400/413/500 сохраняют security headers и `X-Request-ID` |
| AUD-057 | Backend / CORS ошибок | low | `[x]` | Ответы 500 сохраняют CORS-заголовки для разрешённого `Origin` |
| AUD-058 | Retention / удаление аккаунта | medium | `[x]` | `apply_data_retention` коммитит очистку фото удалённых аккаунтов |
| AUD-059 | Гео / singleflight | low | `[x]` | Ключ `_singleflight` удаляется после завершения задачи, а не при отмене ожидающего |
| AUD-060 | Telegram / модерация | low | `[x]` | Бот не верифицирует заблокированный аккаунт и отвечает об ограничении |

Итого: **60 находок**; 54 закрыто, 6 частично (`AUD-010`, `AUD-016`,
`AUD-017`, `AUD-022`, `AUD-031`, `AUD-033`),
0 открыто, 0 заблокировано.

## Закрытые находки

### AUD-001 — гонки мест и порядок блокировок

**Статус:** `[x]` закрыто.

**Что было:**

- accept делал read-modify-write `seats_taken = seats_taken + 1`;
- accept, complete/cancel и удаление поисковой поездки/аккаунта брали
  блокировки в разном порядке;
- удаление поисковой поездки учитывало только `accepted`-заявки, поэтому
  параллельный accept мог занять место после снимка;
- повторная отмена могла потерять decrement или оставить занятое место.

**Исправление:**

- добавлен `birge-backend/trip_locks.py` с единым порядком:
  **driver trip → passenger search trip → trip request**, внутри групп по `id`;
- accept/complete/cancel/delete и удаление аккаунта приведены к этому порядку;
- accept и decrement мест переведены на условные атомарные `UPDATE`;
- удаление аккаунта и поисковой поездки блокируют `pending + accepted`;
- заявки в multi-row операциях упорядочены по `trip_requests.id`;
- добавлены SQLite-регрессии на stale-сессии и PostgreSQL-тесты на реальные
  блокировки.

**Проверки:**

- `tests/test_flows.py`: `test_parallel_search_trip_deletions_do_not_lose_seat_decrement`,
  `test_account_deletion_does_not_lose_parallel_seat_release`,
  `test_accept_locks_driver_then_passenger_then_request`, stale-accept сценарии;
- `tests/test_postgres_concurrency.py` — 5 сценариев;
- локальный реальный PostgreSQL (`pgserver`) — **5 passed**;
- SQLite suite — **135 passed, 5 skipped**.

**Коммиты:** `a47b1b6`, `4704e9b`, `8805ac9`.

**Остаток:** см. AUD-007 и AUD-008.

### AUD-002 — SSE и соединения БД / отзыв сессии

**Статус:** `[x]` закрыто.

**Что было:**

- request-scoped `Session` удерживался на всё время SSE-стрима, занимая
  соединение PostgreSQL;
- SSE-тикет мог продолжать использоваться после отзыва сессии;
- клиент повторял запрос тикета после терминального `403`, создавая цикл.

**Исправление:**

- проверка SSE-тикета вынесена в отдельную короткоживущую сессию;
- добавлена проверка `token_version` и активной роли поездки;
- requester-стрим выдаётся только при наличии подходящей поездки;
- клиент прекращает retry после терминального `403`.

**Проверки:** тесты в `tests/test_api.py`, frontend-тесты `Matches`/`useIncomingRequests`.

**Коммиты:** `70bc547`, `8c9640d`.

### AUD-003 — платёжные реквизиты и приватность

**Статус:** `[x]` закрыто.

**Что было:** существовал риск раскрытия платёжных реквизитов не участнику
поездки; модель была завязана на конкретный банк; платёжные поля хранились
в открытом виде.

**Исправление:**

- доступ к реквизитам ограничен участниками поездки;
- добавлена поддержка общих банковских реквизитов и миграция;
- Fernet `enc:v1:` для payment details и HMAC-SHA256 для OTP; старые
  plaintext-коды инвалидированы;
- платёжные значения не попадают в audit `details`;
- OpenAPI/типы и UI обновлены.

**Проверки:** `tests/test_api.py`, `tests/test_users_http.py`,
`tests/test_profiles_and_inquiries.py`; OpenAPI drift check.

**Коммит:** `679d752`.

### AUD-004 — узкие места backend

**Статус:** `[x]` закрыто.

**Что было:**

- PostgreSQL без statement/connect timeout и с недостаточным пулом;
- синхронные Redis-операции и проверка сессии тормозили event loop;
- SSE-проверка сессии блокировала worker;
- live locations делали N+1 Redis-запросы;
- reverse-geocode в pickup planner выполнялся последовательно;
- загрузки JPEG/PNG сохраняли EXIF;
- дневной лимит водителя и поиск совпадений имели окна гонок/устаревшие даты;
- `routers/trips.py` разросся.

**Исправление:**

- PostgreSQL: `connect_timeout`, `statement_timeout`, пул 5+10;
- SSE session check через `asyncio.to_thread`;
- `mget` для live locations;
- параллельный reverse-geocode через `asyncio.gather`;
- очистка EXIF для JPEG/PNG;
- `FOR UPDATE` для дневного лимита водителя;
- актуальный date-фильтр в `find_matches`;
- realtime-часть вынесена в `routers/trips_realtime.py`.

**Проверки:** `tests/test_live_and_pickup.py`,
`tests/test_profiles_and_inquiries.py`, backend suite, ruff.

**Коммит:** `37d8b4d`.

### AUD-005 — гео и мобильные ошибки

**Статус:** `[x]` закрыто.

**Что было:** неточный reverse-geocode, клавиатура перекрывала ввод,
загрузки фото/аватара на мобильных, рассинхронизация завершения поездки,
потеря координат в feed и небезопасное поведение WebGL-карты.

**Исправление:** Photon fallback и более точный Nominatim, защита от
устаревших GPS-ответов, non-WebGL fallback, очистка/сжатие изображений,
синхронизация `useAuth`/`useTripActions`/`Trip`, корректные координаты в
`Feed`, мобильная клавиатура и upload labels.

**Проверки:** `test_geo_and_corridor.py`, frontend-тесты карты/поездки/feed,
`npm run build`.

**Коммит:** `1eed2b8`, `a3dd366` (плюс связанные frontend-коммиты).

### AUD-006 — не было реальных PostgreSQL-тестов конкурентности

**Статус:** `[x]` закрыто.

**Что было:** обычный suite использовал SQLite, который игнорирует
`SELECT ... FOR UPDATE`; проверялся только порядок вызовов и stale-сессии, но
не реальные блокировки PostgreSQL.

**Исправление:**

- добавлен `tests/test_postgres_concurrency.py`;
- тесты используют несколько соединений, `threading.Barrier`, удержание
  driver-lock, `statement_timeout` и timeout на join;
- проверяются accept/accept, accept/delete search, cancel/account delete,
  complete/passenger cancel;
- в CI добавлен шаг `PostgreSQL concurrency tests` с существующим
  `postgres:16-alpine` service container.

**Проверки:** локальный ephemeral PostgreSQL — **5 passed**; без
`TEST_POSTGRES_URL` — **5 skipped**, обычный suite остаётся зелёным.

**Коммит:** `8805ac9`.

### AUD-012 — auth-сессии, proxy и публичные профили

**Статус:** `[x]` закрыто.

**Что было:** access token мог попадать в URL и логи; refresh можно было
повторно использовать; Vercel-proxy и client IP не были достаточно привязаны
к секрету; публичный профиль отдавался шире, чем участникам поездки;
браузерная политика и security headers были неполными.

**Исправление:**

- одноразовые login codes вместо access token в URL (`b65b247`, `33f969c`);
- persisted refresh sessions, rotation и отзыв всей family при replay
  (`311955d`, `1bab747`, `076496e`, `f6dff29`);
- fail-fast `AUTH_PROXY_SECRET`, подписанный proxy fallback и доверие
  Cloudflare IP только в настроенном режиме
  (`218bda8`, `cc773d8`, `cd45a3c`, `a2b33cf`, `ba13d90`);
- `User.token_version`, logout и отзыв HTTP/SSE/WS-сессий (`2748929`);
- `GET /users/{id}/public` и `GET /trips/{id}` только участникам (`41a68dc`);
- baseline security headers и browser policy (`fdc2718`, `943b60d`).

**Проверки:** `tests/test_api.py`, `tests/test_users_http.py`,
`birge/e2e/login-code.spec.js`, `birge/e2e/sse-ticket.spec.js`,
frontend `api.test.js`; backend suite и production build зелёные.

**Коммиты:** `b65b247`, `311955d`, `1bab747`, `076496e`, `f6dff29`,
`a2b33cf`, `ba13d90`, `218bda8`, `41a68dc`, `fdc2718`, `943b60d`, `2748929`.

**Остаток:** входа без Telegram нет — см. AUD-017. Периодический аудит
proxy/headers и ротация секретов остаются эксплуатационной задачей.

### AUD-013 — PII, OTP и данные аккаунта

**Статус:** `[x]` закрыто.

**Что было:** платёжные реквизиты хранились в открытом виде; OTP можно было
восстановить из БД; не было пользовательского export/delete; публичные
профили могли раскрывать данные вне сделки; загрузки JPEG/PNG сохраняли EXIF.

**Исправление:**

- Fernet `enc:v1:` для payment details и data migration `5c8f1a2b9d4e`;
- HMAC-SHA256 для OTP; старые plaintext-коды инвалидированы;
- generic payment details (`e6a2b4d8c1f3`), номера карт не сохраняются;
- `GET /users/me/export` и `DELETE /users/me` (`4b6d2c2`);
- participant-only public profiles (`41a68dc`);
- очистка EXIF в загрузках (`37d8b4d`);
- audit `details` не содержат платёжных значений.

**Проверки:** `tests/test_api.py` (PII/OTP/export/delete),
`tests/test_users_http.py`, `tests/test_profiles_and_inquiries.py`,
миграции SQLite/PostgreSQL, `alembic check`.

**Коммиты:** `2748929`, `4b6d2c2`, `41a68dc`, `679d752`, `37d8b4d`.

**Остаток:** backup содержит зашифрованные PII; внешняя копия и escrow ключа —
в AUD-010.

### AUD-014 — production baseline: constraints, limits, observability

**Статус:** `[x]` закрыто.

**Что было:** не было CHECK-ограничений и partial unique index для активных
заявок; rate limit был process-local; SSE/WS не расходились между воркерами;
не было readiness, request ID, structured logs и Sentry; supply chain не
проверялся.

**Исправление:**

- миграция `3b8e4c1d9f2a`: нормализация legacy-данных, CHECK constraints,
  `uq_trip_requests_active`, `audit_logs`;
- Redis rate limiting для auth/write и Redis Pub/Sub для SSE/WS;
- `/ready`, `X-Request-ID`, JSON-логи, опциональный Sentry без PII;
- Dependabot, `pip-audit`, gitleaks, security workflow и Redis compose;
- E2E на ephemeral PostgreSQL и проверка OpenAPI drift.

**Проверки:** `tests/test_redis_multiprocess.py`, `tests/test_logging.py`,
`tests/test_sentry.py`, CI workflows `ci.yml`/`security.yml`,
`alembic check` на SQLite и PostgreSQL, `pip-audit` и `npm audit`.

**Коммиты:** `4c15af0`, `2748929`, `943b60d`, `dbd159d`.

**Остаток:** проверить Sentry alert rules; staging и backup — AUD-010.

### AUD-015 — frontend/mobile quality, maps и accessibility

**Статус:** `[x]` закрыто.

**Что было:** ошибки async-поиска не показывались, счётчик мест мог быть
устаревшим, ReviewModal застревал в состоянии, verify bot URL был неверным,
история поездок показывала неверную цену, batch-запросы не обновлялись;
мобильный вход, клавиатура, загрузка аватара и завершение поездки ломались;
карта зависела от API-ключа/Carto и worker-файла; не хватало a11y и i18n.

**Исправление:**

- `b4a0ff7` — async search errors, seats display, review modal state;
- `6d67f37` — verify bot URL, trip history pricing, batch polling, modal;
- `1eed2b8`, `a3dd366`, `c208985` — мобильный вход, клавиатура, загрузки,
  завершение поездки, координаты feed и dashboard;
- `8eea4cd`, `7dbf6e1` — OSM/HOT tiles, worker bundle и тёмная тема карты;
- `1255702` — axe WCAG 2.1 AA, контраст и полный RU/KY i18n;
- `dd28d72` — декомпозиция `Login.jsx`/`api.js`;
- `3dbd9f2`, `36c295c` — Capacitor WebView auth/storage/notifications
  hardening и mobile CI.

**Проверки:** frontend Vitest (81 тест в 21 файле), `npm run build`,
Playwright E2E (9 сценариев, включая axe и SSE ticket), mobile build/sync.

**Коммиты:** `b4a0ff7`, `6d67f37`, `1eed2b8`, `a3dd366`, `c208985`,
`8eea4cd`, `7dbf6e1`, `1255702`, `dd28d72`, `3dbd9f2`, `36c295c`.

**Остаток:** подпись нативных сборок и публикация в сторах в этот аудит не
входят; проверять отдельно перед релизом.

## Открытые и частичные находки

### AUD-007 — остаточное окно снимка при удалении аккаунта/поездки

**Статус:** `[x]` закрыто.

**Что было:** `cancel_trip` и `delete_current_user_account` собирали ID
поездок/заявок до захвата блокировок. Новая `pending`/`accepted` заявка,
появившаяся после снимка, могла не попасть в `locked_trips`; fallback-запрос
к driver trip уже после passenger-lock нарушал порядок и оставлял окно гонки.

**Исправление:**

- в `trip_locks.py` добавлены `lock_user_rows` и `lock_current_user`; общий
  порядок стал **user → driver trip → passenger trip → trip request**;
- `send_trip_request` блокирует requester и driver user rows, затем обе
  поездки, и повторно валидирует их после блокировки; после удаления аккаунта
  возвращается `401`, после удаления поездки — `404`;
- `respond_to_request` блокирует участников до поездок, поэтому accept не
  может «воскресить» заявку, отменённую удалением;
- `cancel_trip`, `delete_current_user_account`, `create_trip` и
  `update_trip_status` берут user row до снимка/поездки и проверяют
  `token_version`/`deleted_` после ожидания;
- user-локи используют `FOR NO KEY UPDATE`: это совместимо с PostgreSQL
  `KEY SHARE`, который берётся для FK `trips.user_id` при обновлении поездки;
  первый прогон без этого дал реальный deadlock;
- при повторном ревью удалены fallback-запросы к поездкам после
  `lock_trip_rows`: все нужные ID уже входят в снимок под user-lock, а
  дополнительный запрос мог обойти единый порядок блокировок.

**Проверки:**

- `tests/test_postgres_concurrency.py`:
  `test_new_request_after_account_delete_snapshot_is_rejected`,
  `test_new_request_after_search_trip_delete_snapshot_is_rejected`,
  `test_new_request_after_trip_delete_snapshot_is_rejected`;
- PostgreSQL: **8 passed** (5 старых + 3 новых), три повторных прогона
  подряд — все зелёные;
- обычный suite: **135 passed, 8 skipped** (PostgreSQL-модуль пропускается
  без `TEST_POSTGRES_URL`); `ruff check .` — passed.

**Коммиты:** `7d1365c`, `787f353`.

**Остаток:** известного окна больше нет; soak/load-проверка остаётся в
AUD-008, а фактический GitHub Actions run — в AUD-009.

### AUD-008 — нет soak/load-теста

**Статус:** `[x]` закрыто.

**Что было:** PostgreSQL-тесты проверяли детерминированные гонки, но не
смешанную нагрузку: accept, отмены, удаления и новые заявки одновременно.

**Исправление:** добавлен
`test_soak_mixed_flow_keeps_seats_and_avoids_deadlocks` в
`tests/test_postgres_concurrency.py`:

- 8 потоков (3 пассажира × 18 итераций, 4 водителя × 25 попыток accept,
  maintenance-поток) одновременно создают заявки, принимают их, отменяют
  участие в поездке, удаляют поисковую поездку и удаляют аккаунт;
- удаляемый аккаунт держит принятую бронь, поэтому удаление обязано
  освободить реальное место во время чужой нагрузки; результат проверяется
  по `released_bookings == 1`;
- пассажир после каждой отправки ограниченно ждёт accept и отменяет бронь,
  чтобы отмена под нагрузкой была покрыта, а не зависела от одного броска;
- ожидаемые доменные отказы (мест нет, поездка удалена, сессия отозвана)
  считаются частью гонки; deadlock, lock timeout и любая другая ошибка БД
  валят тест;
- после нагрузки проверяются инварианты: `0 <= seats_taken <= seats`,
  `seats_taken == число accepted-заявок` и `status == "matched"` ⇔
  `seats_taken == seats` для каждой поездки водителя, отсутствие заявок на
  удалённые поисковые поездки, удалённая поездка, отменённые бронь и
  поисковая поездка удалённого аккаунта, scrubbed-аккаунт;
- фиксированный seed делает набор операций воспроизводимым, порядок
  выполнения остаётся конкурентным.

Отдельно добавлен измерительный harness `scripts/load_soak_postgres.py`:
он поднимает ephemeral PostgreSQL (или берёт `--database-url`), крутит тот же
смешанный поток по времени и печатает p50/p95/p99 по каждой операции, пики
`pg_stat_activity` (всего / active / idle in transaction) и пула приложения,
число deadlock’ов. Порогов латентности нет: медленная машина даёт медленные
числа, а не падение. Ненулевой exit code только при deadlock, неожиданной
ошибке или зависшем воркере; `--json` пишет отчёт для ночного прогона.
Процентили включают первый холодный вызов и доменные отказы (`ok/rejected`
печатаются отдельно), соединения сэмплируются раз в 50 мс, а total включает
idle-соединения пула. Проверка seats-инвариантов остаётся в soak-тесте;
harness не входит в pytest.

**Проверки:** ephemeral PostgreSQL — **11 passed** (8 старых + soak +
recycle + pre_ping), 12.29s; первые прогоны девяти тестов — 12.44s, 12.17s,
12.51s. `ruff check` — passed; обычный suite — 135 passed, 9 skipped.

Harness, два прогона по 6s: overall p95 **127.9ms** и **122.7ms**; send p95
122.4/117.4ms, accept 119.5/126.7ms, cancel 124.7/106.6ms; пик соединений
**8** (active 3–5, idle in transaction 6–7), пик пула 7–8 checked out / 3
overflow; deadlock’ов 0.

**Насыщение пула (эксперимент, не гейт).** Разовый прогон того же harness
с числом воркеров за потолком пула (`pool_size=5 + max_overflow=10 = 15`,
воркеров `3 + drivers + 1`): 18 пассажиров, 30s на уровень, ephemeral
PostgreSQL на этой же машине; для 15 и 34 воркеров по три прогона,
все — с барьером (проверка ступенчатого старта — ниже).

| Воркеров | Пул checked_out / overflow | PG connections peak (active / idle-in-tx) | ops за 30s | p50 | p95 | p99 |
|---|---|---|---|---|---|---|
| 8 | 8 / 3 | 8 (3 / 6) | 753 | 69ms | 110ms | 164ms |
| 15 | 14–15 / 10 | 14–15 (8–11 / 8–9) | 401–403 | 300–308ms | 498–518ms | 628–644ms |
| 34 | 15 / 10 | 15 (3–7 / 11–12) | 435–599 | 194–238ms | 361–665ms | 521–1035ms |
| 94 | 15 / 10 | 15 (4 / 12) | 544 | 195ms | 491ms | 677ms |

Что видно:

- до потолка (8 воркеров) занято 8 соединений из 15, p95 ~110ms;
- ровно на потолке (15 воркеров) все соединения заняты, `overflow` выбран
  до 10/10, p50 и p95 растут примерно в 4.5 раза, а число завершённых
  операций за 30s падает почти вдвое (753 → ~400). Это не чистый throughput:
  набор операций между уровнями разный, и сами операции неравноценны;
  ошибок и deadlock’ов при этом нет;
- выше потолка (34 и 94 воркера) `connections` упирается в 15: воркеры сверх
  пула ждут слот, не занимая соединение. Из 15 занятых `active` — 3–7, а
  `idle in transaction` — 11–12. Последнее значит только то, что сессия
  держит открытую транзакцию между запросами (SQLAlchemy не закрывает её до
  конца сессии); `wait_event` не сэмплируется, поэтому это не доказательство
  ожидания на блокировках. p50 держится ~200ms, но p95 уходит в 360–665ms,
  p99 — до 1s;
- `pool_timeout=30s` не срабатывает ни разу: операция держит соединение
  ~200–300ms, поэтому ожидание слота заметно меньше таймаута — деградация
  проявляется как рост задержки и падение числа операций, а не как ошибки
  или зависание;
- провал ровно на 15 воркерах воспроизводится: с барьером 401/403/403 ops,
  p50 300–308ms; со ступенчатым стартом — 375/399/382 ops, p50 314–334ms.
  То есть это не артефакт одновременного старта (см. ниже).

**Проверка барьера.** В harness добавлен `--stagger SECONDS`: воркеры
стартуют не одновременно, а с задержкой (по умолчанию 0 — прежний барьер).
15 воркеров со `--stagger 0.025`: три прогона 375/399/382 ops, p50
314–334ms, p95 535–584ms — провал не исчез и не ослаб. Контроль: 8
воркеров со ступенчатым стартом дали 751 ops, p50 70ms, p95 119ms, то есть
сам приём картину не меняет; 34 воркера — 616 ops, p50 191ms, p95 397ms.
Значит, дело не в одновременном входе 15 сессий в транзакции, а в самом
потолке: при ровно 15 воркерах соединения заняты постоянно, и больше
транзакций одновременно находится в работе (пик `active` 7–8 против 3
при 34 воркерах). Почему p50 на потолке хуже, чем при переподписке, —
по-прежнему гипотеза: `wait_event` harness не пишет, отдельного замера
ожиданий нет.

**Длительный прогон, 30 минут (наблюдение, не гейт).** Тот же harness:
`--duration 1800`, 90 пассажиров, 4 водителя, `--send-interval 31.6`
(19 отправок на пассажира за 600 s), `--bucket-seconds 30`, 8 воркеров.
В отчёт добавлены 30-секундные бакеты: операции, ok/rejected/errors,
p50/p95/p99 и пики соединений/пула на бакет; операция относится к бакету
по времени старта, а бакет без операций остаётся в отчёте с пустыми
процентами, чтобы провал в работе был виден, а не исчезал. Бюджеты лимитов
скользящие: не больше 19 отправок за любые 600 s на пассажира и 55 accept
за любые 60 s на водителя, поэтому прогон пересекает окна, а не упирается
в общий cap.

- 15156 операций за 1800.02s: send 5066 (0 отказов), accept 5061 (34
  доменных отказа из-за мест), cancel 5027; ошибок 0, deadlock’ов 0;
- overall p50 42.9ms, p95 103.1ms, p99 188.8ms; по 60 бакетам p50
  32.6–56.1ms, p95 58.4–166.6ms (медиана 97.8ms), p99 87.4–467.8ms,
  операций 195–275 на бакет. Тренда нет: худший бакет единичный (≈870s),
  соседние бакеты в норме;
- соединения не растут: пик 8 всего, пул 6–7 checked out / 2 overflow,
  `active` ≤4, `idle in transaction` ≤5 на всех 60 бакетах;
- окно 600 s пересечено по существу: 5066 отправок больше одной квоты
  (90×19 = 1710), значит скользящий бюджет освобождался дважды и лимитер
  снова допускал отправки; 5061 accept больше минутной квоты (4×55 = 220),
  значит минутные окна тоже прокрутились. Отказов по лимиту нет;
- `pool_recycle=300s` за прогон срабатывает шесть раз по времени;
  соединения остаются в тех же пределах, ошибок и всплесков нет. Прямого
  лога пересоздания соединений harness не пишет, поэтому это косвенное
  наблюдение, а не доказательство конкретных recycle-событий.

Оговорки: harness вызывает роутеры в процессе, без HTTP/uvicorn, поэтому
числа — «эндпоинт + БД», а не latency пользователя; пики соединений — сэмпл
раз в 50ms; состав операций между прогонами разный (accept зависит от
наличия pending-заявок), а операции неравноценны, поэтому число операций за
30s — не чистый throughput, а лишь грубая мера полезной работы.
Разброс p95 между прогонами на одном уровне достигает ~1.8× (361 vs 665ms
при 34 воркерах). Поэтому порогов латентности нет и в CI эксперимент не
входит: это наблюдение, а не гейт. Прогон сделан до ревью harness: тогда
простаивающие воркеры опрашивали БД чаще (сон 0.01 s у водителя), поэтому
его числа включают больше фоновой нагрузки harness, чем текущая версия;
заново 30 минут не переснимались.

**Коммиты:** `941eb97`, `5ef9f1b`, `88ea4a7`, `ad223c0`, `79e8ebb`, `00e540a`,
`caabe55`, `9025354`, `e1387a7`.

**Проверки после ревью:** `test_pool_recycle_replaces_expired_backend`
(engine с `pool_recycle=1`: после паузы 1.2 s следующий checkout получает
новый backend pid) и `test_pool_pre_ping_recovers_after_terminated_backend`
(backend убит `pg_terminate_backend` между checkout’ами, следующий запрос
проходит на новом pid). Ephemeral PostgreSQL — **11 passed**, 12.29s;
`ruff` passed. Прямое подтверждение recycle теперь есть, учёт pid в
сэмплере не нужен.

**Ночная job:** `.github/workflows/load-soak.yml` — 900 s против
PostgreSQL 16 service container, 90 пассажиров, 4 водителя,
`--send-interval 31.6`, `--bucket-seconds 30`, JSON-отчёт уходит
артефактом; запуск ежедневно в 03:00 UTC и вручную. Первый прогон
(run `46673373573`, `e1387a7`) — успех: 7584 операции, send 2532
(3 доменных отказа), accept 2525, cancel 2525; overall p50 9.0ms,
p95 11.9ms, p99 14.2ms; пик соединений 6 (active 2, idle in transaction 4),
пул 4 checked out / 1 overflow; 0 ошибок и deadlock’ов. Латентность ниже
локальной, потому что runner быстрее этой машины: числа зависят от
окружения, порогов нет.

**Остаток:** нет: recycle и pre_ping закрыты тестами, ночная job
отработала; порогов латентности by design нет.

### AUD-009 — CI-прогон не подтверждён на GitHub

**Статус:** `[x]` закрыто.

**Проверка после push (2026-12-01).** Run `46674965236` на `546d041`:
Backend (lint, pip-audit, 135 unit, 11 PostgreSQL, миграции SQLite и
PostgreSQL, OpenAPI snapshot), Frontend (`npm audit --omit=dev`, 84 tests,
build, generated API types) и Browser E2E — все зелёные. Ночной load-soak —
run `46673373573`, успех (см. AUD-008).

По пути CI дважды падал, оба раза не на backend: `e1387a7` —
`npm audit --omit=dev` нашёл critical в `cross-spawn 7.0.6`
(GHSA-ghv9-86vm-4v8m; в прод приходит через `@vercel/functions`);
`ced0821` — после `npm audit fix` npm 11.6.2 вырезал из lockfile
optional-peer записи `@emnapi/core` и `@emnapi/runtime`, и `npm ci` на
Linux отказался ставить пакеты. Lockfile восстановлен из `ced0821^` и
изменён только блок `cross-spawn` (`546d041`); `npm ci --dry-run` и
production-аудит локально прошли.

**Коммиты:** `e1387a7`, `546d041`.

### AUD-010 — эксплуатационные долги

**Статус:** `[~]` частично.

- staging с отдельными БД/Redis/секретами;
- свежий backup после миграции `e6a2b4d8c1f3` и полный restore drill;
- внешняя private-копия backup и процедура escrow ключа;
- проверка актуальности Render/Vercel production-конфигурации и алертов Sentry;
- перевод инфраструктуры на платную версию Render (план работ ниже).

**Что уже сделано:** encrypted dump от 2026-11-28 (revision
`c2d5e8f1a3b4`, 14 таблиц) расшифрован, `cmp` и `pg_restore --list` прошли;
restore drill от 2026-11-27 на PostgreSQL 18.6 завершился успешно — `alembic
current`/`check` и counts совпали. 2026-11-27 также ротированы credentials
PostgreSQL, `/ready` после deploy вернул 200.

**План при подключении платной версии Render:**

1. **Render Web Service (`Starter`+):**
   - перенести `alembic upgrade head` из `startCommand` в **Pre-Deploy Command**
     и включить **zero-downtime deploys**, чтобы миграция выполнялась до
     переключения трафика;
   - проверить health check (`/health` для liveness + пост-деплой `/ready`);
   - при масштабировании выше одного процесса/инстанса проверить `WEB_CONCURRENCY`
     (лимитер `SSEStreamLimiter` и `reminder_loop`/`stale_cleanup_loop` уже
     защищены для multi-worker работы при настроенном `REDIS_URL`).
2. **Render Postgres (paid `0.1c-256mb`+):**
   - активировать и проверить **PITR (3 дня)** и **7-day logical exports**;
   - сразу после переключения проверить `/health`, `/ready`, `alembic current`,
     counts, login/refresh и убедиться, что `DATABASE_URL` остался рабочим;
   - снять свежий encrypted dump после `e6a2b4d8c1f3`, загрузить внешнюю
     private-копию (`.gpg` + `.sha256` + manifest) с отдельным escrow ключа
     и прогнать restore drill во временную БД + тест PITR.
3. **Render Key Value / Redis (paid `256mb`+):**
   - переключить shared rate limits и SSE/WS Pub/Sub на стабильный paid
     инстанс без вытеснения ключей при рестартах и нехватке памяти.
4. **Staging и проверка прод-конфига:**
   - поднять изолированный staging (`birge-api-staging`,
     `birge-postgres-staging`, `birge-redis-staging`, отдельный Telegram-бот и
     проект Sentry);
   - сверить `ORIGIN_SECRET` (Vercel) == `AUTH_PROXY_SECRET` (Render),
     `VITE_SENTRY_RELEASE` и срабатывание Sentry alerts (`auth.proxy=unsigned`
     и new error issues).

**Остаток:** staging, внешняя private-копия последнего дампа и задачи
перевода на платную версию Render выполняются в панелях Render/Vercel/Sentry.

### AUD-011 — обычный suite не использует PostgreSQL

**Статус:** `[x]` смягчено.

Обычные быстрые тесты остаются на SQLite ради скорости; PostgreSQL-специфичные
блокировки вынесены в отдельный модуль и CI-шаг. Не переносить весь suite на
PostgreSQL без необходимости; для изменений блокировок запускать оба слоя.

### AUD-016 — холодный старт Render и таймауты входа

**Статус:** `[~]` частично.

**Что было:** free web service на Render засыпает; первый запрос входа мог
ждать десятки секунд и получить `502/504`, после чего UI показывал ошибку без
retry.

**Исправление:** `a6b9e55` добавлен prewarm `/health`, увеличены client
timeouts и retry для `502/504`/abort; Render `healthCheckPath` оставлен
`/health`, `/ready` проверяется после deploy вручную; frontend использует
безопасный production API URL.

**Проверки:** `birge/src/utils/api.test.js`, production build; отдельного
измерения cold-start p95 нет.

**Остаток:** free instance всё равно засыпает. Нужно перейти на paid web
instance либо принять cold start как продуктовое ограничение и измерять его
после изменений.

### AUD-017 — нет fallback-входа без Telegram

**Статус:** `[~]` частично (Уровень 2 и каркас Уровня 1 реализованы; внешний SMS/WhatsApp шлюз ждёт ключа провайдера).

**Что было/осталось:** вход был полностью завязан на Telegram. Пользователь без
Telegram на текущем устройстве не мог войти, даже если уже регистрировался ранее.

**Что сделано (Уровень 2 + каркас Уровня 1):**

- **Уровень 2 (`phone + password` без Telegram/SMS):**
  - миграция `f7b3c9e1d2a4` добавила `users.password_hash`; поле никогда не
    отдаётся в API и `/users/me/export` и очищается при `DELETE /users/me`;
  - в `auth.py` реализовано хэширование PBKDF2-HMAC-SHA256 (`600_000`
    итераций, случайная 16-байтная соль, `validate_password_strength`) и
    constant-time `verify_password` (с dummy-проверкой при отсутствии хэша);
  - добавлены `POST /auth/login-password`, `POST /auth/password` (только для
    верифицированных пользователей, при смене требуется `current_password`) и
    `POST /auth/password/remove`; добавлены per-IP и per-phone rate limits;
  - в `PhoneStep.jsx` добавлен переключатель `Код в Telegram` / `По паролю`,
    в `Settings.jsx` — управление резервным паролем (RU/KY i18n).
- **Каркас Уровня 1 (`auth_delivery.py`):**
  - `CodeDeliveryProvider` абстрагирует доставку OTP (`TelegramBotDeliveryProvider`
    -> опциональный `WebhookFallbackDeliveryProvider` через
    `CODE_DELIVERY_WEBHOOK_URL` с жёстким суточным бюджетом на номер и глобально).

**Проверки:** `test_backup_password_setup_login_change_remove_and_export_privacy`,
`test_unverified_user_cannot_enable_backup_password`,
`test_delivery_provider_webhook_fallback_respects_budget_caps` в `tests/test_api.py`;
`Login.test.jsx`, `Settings.test.jsx`; миграция `f7b3c9e1d2a4` на SQLite и
PostgreSQL 16.

**Остаток:** для первичной регистрации пользователей, у которых нет Telegram ни
на одном устройстве, остаётся подключение внешнего SMS/WhatsApp шлюза через
`CODE_DELIVERY_WEBHOOK_URL` (Уровень 1).

### AUD-018 — глубокий аудит проекта (WS event loop, reminder DB pinning, cleanup locks, обход `is_blocked`)

**Статус:** `[x]` закрыто.

**Что нашли:**

- `routers/chat.py`: `websocket_endpoint` (`async def`) вызывал синхронные
  проверки БД (`_session_revoked`, проверку WS-тикета, вставку `ChatMessage`)
  напрямую в asyncio event loop;
- `trip_maintenance.py`: `reminder_loop` держал открытую транзакцию БД поверх
  внешних `await auth.send_telegram_message(...)`, а `cleanup_stale_trips`
  менял статусы без `lock_trip_rows`;
- `routers/bot.py`: `_send_login_link` (`async def`) вызывал `hit_sync` вместо
  `await hit(...)`;
- заблокированный (`is_blocked=True`) пользователь мог переавторизоваться через
  `verify-code`, `telegram-challenge/complete`, `exchange-code`, `refresh`,
  `login-password` или бота и продолжать использовать SSE/WS/поиск/ленту/inquiries.

**Исправление:**

- `routers/chat.py`, `realtime.py`: синхронная работа с БД в WS перенесена в
  `asyncio.to_thread(...)`, `disconnect` защищён от отсутствующего сокета;
- `trip_maintenance.py`: `reminder_loop` собирает уведомления в короткой
  read-сессии, закрывает БД до HTTP-отправки и помечает `reminder_sent` в
  короткой write-сессии; `cleanup_stale_trips` берёт `lock_trip_rows`;
- `routers/auth.py`, `routers/bot.py`, `routers/trip_requests.py`,
  `routers/trips_realtime.py`, `routers/trips.py`: единая проверка
  `is_blocked` на входе, refresh, боте, SSE, WS, inquiries, поиске и ленте;
- `birge/src/utils/api/chat.js`, `birge/src/hooks/useAuth.js`: точный regex
  протокола `^https:`/`^http:` и очистка `authError`/`orphanedTrip` при входе.

**Проверки:** `test_suspended_user_rejected_across_auth_sse_ws_and_password_login`,
`ruff check .`, `pytest -q`, `vitest`, `npm run build`.

### AUD-019 — multi-worker масштабирование, сортировка поиска и каскад при блокировке

**Статус:** `[x]` закрыто.

**Что нашли:**

- `SSEStreamLimiter` в `realtime.py` был process-local и умножал лимит на
  число воркеров при `WEB_CONCURRENCY > 1`;
- `reminder_loop` и `stale_cleanup_loop` при >1 процессе могли параллельно
  обрабатывать одни и те же поездки;
- `find_matches` выбирал `limit(200)` только по `id.desc()` — будущие поездки
  следующих недель могли вытеснить сегодняшние;
- `moderate_abuse_report(..., block_target=True)` блокировал аккаунт, но не
  отменял открытые поездки/брони нарушителя и не освобождал места водителей.

**Исправление:**

- `realtime.py`, `routers/trip_requests.py`, `tests/redis_stub.py`: `SSEStreamLimiter`
  переведён на общие Redis-счётчики (`INCR`/`DECR`/`EXPIRE` + `refresh` на
  keepalive) с безопасным in-process fallback без Redis;
- `trip_maintenance.py`: `_collect_due_reminders` атомарно забирает поездку
  через условный `UPDATE ... WHERE reminder_sent = FALSE` до отправки;
  `stale_cleanup_loop` использует Redis lease `birge:maint:stale_cleanup_lock`;
- `routers/trips.py`: `find_matches` отсортирован по
  `date.asc().nulls_last(), id.desc()` с окном `limit(500)`;
- `trip_locks.py`, `routers/users_privacy.py`, `routers/admin.py`: общая
  функция `cancel_user_open_trips_and_bookings` используется и при удалении
  аккаунта, и при админ-блокировке (`block_target=True`) с освобождением мест
  и SSE-уведомлением участников.

**Проверки:** `test_sse_stream_limiter_is_shared_across_processes`,
`test_admin_block_cancels_open_trips_releases_seats_and_hides_matches`,
`test_reminder_claim_is_atomic_across_collects`,
`test_find_matches_prioritizes_earlier_dates_over_later_future_trips`.

### AUD-020 — Боковая панель профиля, отдельная вкладка «Активные» и объединённый хаб «Мои поездки»

**Статус:** `[x]` выполнено.

**Что нашли:**

- Активные объявления по городу (`Feed.jsx`) были скрыты в свёрнутом аккордеоне
  внизу `Dashboard.jsx` и конкурировали за внимание с формой поиска;
- Вкладка «Профиль» занимала слот нижней панели (`bottom-nav`), хотя на узких
  экранах (`<= 380px`) `.header-user-badge` в шапке скрывался через `display: none`;
- В `App.jsx` при наличии `activeTrip` выполнялся принудительный редирект
  `/scheduled` → `/trips/:id`, полностью блокирующий доступ к списку
  запланированных поездок, пока не завершена текущая;
- В `ScheduledTrips.jsx` кнопка `+ Запланировать` была видна только при пустом
  списке; не было быстрого переключения между активной поездкой сейчас и
  предстоящими поездками, а экран детализации `Trip.jsx` не имел кнопки возврата
  обратно в список.

**Влияние:** Пользователь с активной поездкой не мог просматривать или отменять
свои будущие запланированные поездки и быстро добавлять новые из ленты/расписания,
а профиль занимал место в ключевой зоне большого пальца на смартфонах.

**Исправление:**

- **Боковая панель профиля (`ProfileDrawer.jsx`, `ProfileDrawer.css`, `App.jsx`,
  `index.css`):** `.header-user-badge` в шапке превращён в интерактивную кнопку
  открытия выезжающей боковой панели (`role="dialog"`, `aria-modal="true"`,
  `Escape` для интеграции с аппаратной кнопкой «Назад» Android в `mobileLifecycle.js`,
  focus trap, свайп вправо для закрытия, `overscroll-behavior: contain`, lock
  скролла и учёт `env(safe-area-inset-top/bottom)`). На узких экранах (`<= 380px`)
  кнопка меню профиля больше не скрывается; в `Profile.jsx` добавлена кнопка возврата
  `onBack`.
- **Отдельная вкладка «Активные» (`/feed`, `Feed.jsx`, `Feed.css`, `routes.js`,
  `mobileLifecycle.js`, `Dashboard.jsx`):** общая лента перенесена из аккордеона
  `Dashboard.jsx` на выделенную четвёртую вкладку (вместо ушедшего в Drawer профиля)
  с фильтрами по роли (`Все / Водители / Попутчики`), фильтрами по дате
  (`Все даты / Сегодня / Завтра`) и кнопкой `+ Добавить свою` (переходит на форму
  создания с автоподстановкой выбранной даты).
- **Объединённый хаб «Мои поездки» (`/scheduled`, `ScheduledTrips.jsx`,
  `ScheduledTrips.css`, `Trip.jsx`, `useTripActions.js`):** снят принудительный
  редирект с `/scheduled` на `/trips/:id`; экран объединяет активную поездку сейчас
  (закреплённая сверху карточка `LIVE · Сейчас` с пульсирующим индикатором,
  статусом, яркой рамкой и CTA «Открыть чат и детали») и запланированные поездки
  (спокойные карточки с цветной полосой роли, календарной пилюлей, обратным
  отсчётом и повтором дней), добавлен сегментированный переключатель
  `Все | Активные | По плану`, кнопка `+ Добавить` в шапке, дедупликация с
  `GET /users/me/active-trip` по `trip_id` и кнопка `← Все поездки` в `Trip.jsx`.
- **Мобильная оптимизация и a11y (`App.css`, `index.css`, `Feed.css`,
  `ScheduledTrips.css`, `i18n.js`):** тап-цели `>= 44px`, `touch-action: manipulation`,
  изоляция hover-эффектов под `@media (hover: hover)`, адаптивный шрифт таббара под
  RU/KY на 360–390px и соблюдение WCAG 2.5.3 (*Label in Name*) на кнопке меню
  профиля и вкладке «Мои».

**Проверки:** Vitest **24 files / 93 passed** (`ProfileDrawer.test.jsx`,
`ScheduledTrips.test.jsx`, `Feed.test.jsx`, `routes.test.js`, `mobileLifecycle.test.js`),
`vite build` + PWA, `npm run mobile:prepare` (Capacitor v7 sync Android/iOS),
`ruff` + `pytest` (`143 passed, 11 skipped` без `TEST_POSTGRES_URL`), Playwright E2E **9 passed**
(`a11y.spec.js` с `@axe-core/playwright` light/dark/mobile `390x844` + RU/KY,
`login-code.spec.js`, `sse-ticket.spec.js`).

**Углубление (повторное ревью + подготовка APK):**

- В `App.jsx` (`onOpenActiveTrip`) при переходе из хаба «Мои поездки» на поездку
  из `GET /users/me/active-trip` очищается неполный локальный объект, чтобы
  маршрут `/trips/:id` гидрировал полную модель через `GET /trips/{trip_id}`
  (координаты, данные водителя, реквизиты и статус);
- В `ProfileDrawer.jsx` добавлен фильтр горизонтального угла при touch-свайпе
  (`deltaX > 14 && deltaX > deltaY * 1.3`), чтобы вертикальная прокрутка меню на
  смартфоне не вызывала ложного сдвига панели;
- На локальной машине с Windows установлена только Java 8 (для Android Gradle
  Capacitor v7 требуется Java 21), поэтому сборка подписанного/debug APK
  выполняется через CI workflow `.github/workflows/mobile-build.yml` (`ubuntu-latest`,
  Temurin JDK 21) после `push` в `main`.

### AUD-021 — пассажир не мог указать число людей и договорную цену

**Статус:** `[x]` закрыто.

**Что нашли:**

- форма создания поездки для роли «Пассажир» не показывала параметры вовсе:
  `buildSearchPayload()` жёстко отправлял `seats: 1` и `price: 0`, поэтому
  пассажир не мог сказать, сколько человек едет и сколько готов платить;
- у водителя цена была только фиксированной — не было варианта «договорная»,
  хотя по факту стороны почти всегда договариваются в чате;
- `Trip.price_per_seat` не имел флага «договорная», поэтому UI не мог отличить
  «бесплатно» от «цена не фиксирована».

**Влияние:** водитель видел заявку «1 человек, 0 сом» и не понимал реальный
спрос; пассажир с компанией не мог найти машину на 2–3 человек; цена
«бесплатно» и «по договорённости» выглядели одинаково.

**Исправление:**

- `trips.price_negotiable` (Boolean, NOT NULL, default false), миграция
  `b8d4e2f6a1c3`;
- `schemas.TripBase.price_negotiable` + нормализация: при договорной цене
  `price_per_seat` принудительно 0, чтобы «договорная» и «бесплатно» не
  смешивались; `price_negotiable` добавлен в `schemas.Trip`;
- `DriverParameters.jsx` показывается для обеих ролей: у водителя — «свободных
  мест», у пассажира — «сколько вас едет», плюс переключатель «Договорная
  цена» (цена скрывается);
- `Dashboard.buildSearchPayload()` отправляет выбранные `seats` и
  `price_negotiable` для пассажира, `useTripSearch` пробрасывает поле в API;
- повторяющиеся поездки (`_schedule_next_recurring_trip`) наследуют флаг.

**Проверки:** `tests/test_api.py` (создание пассажирской поездки с `seats=2`
и `price_negotiable=true`, проверка нормализации цены), `pytest`, `vitest`,
`npm run build`, regenerated `openapi.json` + `api.d.ts`.

**Карточки:** признак выводится в `Matches` («по договорённости»),
`Feed` («по договорённости»), `Trip.jsx` (вместо суммы — «Договорная»).
В хабе `ScheduledTrips` цена не показывается вообще — это список своих
поездок, а не предложение, поэтому отдельный бейдж там не нужен.

**Углубление (повторный аудит 2026-12-02):** устранены пробелы в пробросе
параметров на фронтенде и учёте групповых заявок (`seats > 1`) на бэкенде:

- `birge/src/utils/api/trips.js`: `createTrip()` теперь отправляет
  `price_negotiable` (и обнуляет `price_per_seat` при `price_negotiable=true`),
  а `findMatches()` пробрасывает `seats` и сохраняет `price_negotiable` в
  нормализованном ответе;
- бэкенд (`trip_locks.py`, `routers/trips.py`, `routers/trip_requests.py`):
  `find_matches` фильтрует водительские поездки по
  `(seats - seats_taken) >= seats`, `create_trip_request` проверяет доступность
  всех `N` мест из `requester_trip.seats`, `respond_to_request` атомарно
  инкрементирует `seats_taken` на `seats_needed`, а `passenger_cancelled`,
  `delete_trip` и `cancel_user_open_trips_and_bookings` освобождают ровно
  `booking_seats_count(...)` мест (через `release_driver_seats` с защитой
  от ухода в минус);
- ролевой дефолт мест (`models.Trip.__init__`, `schemas.TripBase`): когда `seats`
  не передан явно, для `role="passenger"` используется `1` место (а не `3`, как
  для водителя), чтобы одиночные API/ORM-создания не требовали 3 места.
- **Проверки:** `test_multi_seat_passenger_filtering_booking_and_cancel_release`,
  `test_create_trip_defaults_seats_by_role`, `api.test.js`.

### AUD-022 — нет входа через Google и Sign in with Apple

**Статус:** `[~]` код реализован и покрыт тестами; включение ждёт внешних ключей.

**Что нашли:** единственные способы входа — код в Telegram и резервный пароль
по телефону. Пользователь без Telegram и без пароля войти не может; для iOS
нет штатного Sign in with Apple, которого требует App Store при наличии любых
других соцвходов (правило 4.8).

**Что сделано:**

1. `POST /auth/oauth/{google|apple}` (`routers/oauth.py`): клиент присылает
   `id_token`, `auth_oauth.verify_provider_token()` проверяет подпись через
   JWKS провайдера (`jwt.PyJWKClient`, RS256), `iss`/`aud`/`exp`;
2. проверка токена выполняет **сетевой** запрос за JWKS, поэтому она уведена
   с event loop: `await asyncio.to_thread(auth_oauth.verify_provider_token, ...)`.
   Раньше синхронный `PyJWKClient` вызывался прямо в `async def` и на холодном
   кэше ключей блокировал воркер для всех запросов;
3. идентичности живут в отдельной таблице `oauth_identities`
   (`user_id`, `provider`, `subject`, `email`, уникальный индекс
   `uq_oauth_identities_provider_subject`; миграция `d1f2a3b4c5d6`). Отдельная
   строка на провайдера позволяет привязать к одному профилю и Google, и Apple,
   а не перезаписывать единственную пару колонок;
4. **привязка к существующему аккаунту** (порядок разрешения входа):
   - найденная пара `(provider, subject)` → это аккаунт;
   - запрос с `Authorization: Bearer` (пользователь уже вошёл) → идентичность
     привязывается к его аккаунту, новый не создаётся;
   - тот же **подтверждённый провайдером** email (`users.email`) → привязка
     к существующему аккаунту;
   - только если ни одно условие не сработало — создаётся новый аккаунт.
   Непроверенный `email_verified=false` для привязки не используется (иначе
   можно было бы увести чужой аккаунт); гонка двух первых входов
   разрешается через `IntegrityError` → повторное чтение идентичности;
5. явное управление: `POST /auth/oauth/{provider}/link`,
   `DELETE /auth/oauth/{provider}/link`, `GET /auth/oauth/linked`. Отвязать
   последний способ входа нельзя (409), иначе аккаунт останется без входа.
   Отвязка очищает `users.email`, если он совпадает с email удаляемой
   идентичности: иначе следующий вход тем же провайдером снова нашёл бы
   аккаунт по email и молча привязал бы его обратно. Остальные привязанные
   провайдеры продолжают входить по `subject`. Удаление аккаунта стирает
   `oauth_identities` и `users.email`, чтобы человек мог зарегистрироваться
   заново;
6. сессия выдаётся тем же `_session_payload`, что и для телефона: access
   token + HttpOnly refresh/CSRF cookie + тот же per-IP rate limit;
7. `OAuthButtons.jsx` грузит Google Identity Services и Apple JS только при
   заданных `VITE_GOOGLE_CLIENT_ID` / `VITE_APPLE_CLIENT_ID`, иначе блок
   входа не показывается. В `mode="link"` те же кнопки привязывают провайдера
   к текущему профилю; в Settings появился блок «Связанные аккаунты» со
   списком привязанных провайдеров и отвязкой;
8. CSP в `vercel.json` разрешает `accounts.google.com`,
   `appleid.cdn-apple.com`, `appleid.apple.com`, `*.googleusercontent.com`.

**Остаточное ограничение:** у существующего телефонного аккаунта нет email,
поэтому автоматически связать его с Google невозможно — общего признака нет.
Такой пользователь привязывает провайдера из Settings, уже будучи в аккаунте
(это и есть явная привязка), либо после того, как в профиле появится
подтверждённый email. Молчаливое создание второго аккаунта с тем же человеком
исключено для всех случаев, где есть подтверждённый email или активная сессия.

**Телефон не обязателен:** отдельный тест `test_phone_less_oauth_account_can_drive_book_and_chat`
подтверждает полный сценарий для аккаунта с `phone = NULL`: создание
водительской поездки (`POST /trips/`), бронирование места у другого водителя
(`POST /trip-requests/`), принятие водителем, сообщение в чат через REST
(`POST /trips/{id}/messages`) и выдача WS-тикета (`POST /trips/{id}/ws-ticket`).
Проверок телефона нет ни в `create_trip`, ни в заявках, ни в чате: единственное
место — `get_telegram_chat_id`, который возвращает `None` для пустого номера,
поэтому Telegram-уведомления просто не отправляются. Публичный профиль и
экран поездки телефон не показывают вообще, так что его отсутствие не ломает
ни один шаг. Эти сценарии телефона не требуют, но для Telegram-уведомлений
и связи номер теперь можно привязать из Settings (см. ниже).

**Привязка телефона из Settings:** `POST /users/me/phone/send-code` и
`POST /users/me/phone/verify` (`routers/users.py`). Номер нормализуется той же
функцией, что при входе, и проверяется **до** отправки кода: чужой
зарегистрированный номер никогда не получит SMS от нашего аккаунта
(`find_user_by_phone` учитывает все форматы хранения). Код живёт в той же
таблице `SmsCode` (HMAC, TTL, 5 попыток), доставка — через существующий
`auth_delivery.deliver_otp_code`. Ответы: 409 — номер занят или у профиля уже
есть телефон, 400 — неверный/истёкший код, 429 — лимит 5 отправок в час.
Гонка двух подтверждений одного свободного номера ловится по уникальному
`users.phone` и тоже даёт 409. Блок в Settings показывается только когда у
профиля нет номера; после подтверждения профиль обновляется через `onUpdate`.

**Ревью после реализации:** найдено и исправлено:

- синхронный `hit_sync` (Redis) вызывался в `async`-ручке входа и блокировал
  event loop — заменён на `await get_rate_limiter().hit()`, добавлен
  per-user лимит на `/link` (20/5 мин);
- идентичность привязывалась к заблокированному аккаунту до проверки
  `is_blocked` и коммитилась — коммит перенесён после проверки, при 403 не
  сохраняется ничего;
- к одному профилю можно было привязать два аккаунта одного провайдера —
  добавлен уникальный индекс `(user_id, provider)` и явный 409;
- недоступность JWKS отдавалась как 401 (будто виноват пользователь) —
  выделен `OAuthUnavailableError` → 503;
- удаление идентичности удалённого аккаунта не гарантировало освобождение
  ключа `(provider, subject)` до вставки новой строки — добавлен `flush()`;
- в Settings кнопки показывались и для уже привязанного провайдера — теперь
  передаётся список непривязанных, у «Отвязать» есть `aria-label`.

**Визуальная проверка (390 px, локальный запуск):** Settings проверен вживую
на мобильной ширине с OAuth-аккаунтом без телефона. Найдено и исправлено:

- в шаге с кодом поле номера блокировалось, а вернуться к вводу было нечем —
  добавлена ссылка «Изменить номер», сбрасывающая шаг и код;
- «Код отправлен на номер» было тем же зелёным текстом, что и ссылки
  «Отправить ещё раз»/«Изменить номер», и читалось как третья ссылка —
  сообщение вынесено в отдельную плашку с фоном, действия собраны в ряд;
- в консоли GIS: `google.accounts.id.initialize()` вызывался при каждом
  монтировании `OAuthButtons` (логин → Settings), а GIS хранит только
  последний обработчик — инициализация вынесена в singleton в `utils/oauth.js`,
  обработчик подменяется без повторного `initialize()`.

Проверены состояния: телефон есть — блока нет; телефон пуст — блок показан;
код отправлен — шаг с кодом и ссылки; успешная привязка — блок исчезает,
номер в БД `+996700000002`; Google привязан — чип, кнопка Google скрыта;
отвязка — чип исчезает, кнопка Google возвращается (GIS повторно не
инициализируется, подменяется только активный обработчик).
Горизонтального скролла нет (390 px). Ограничение: client id были фиктивными,
поэтому реальный вход через Google/Apple не проверялся — только вёрстка и
состояния кнопок.

**Повторная проверка логин → Settings:** после выхода и повторного входа по
паролю открыт Settings. `google.accounts.id.initialize()` вызван один раз за
всю сессию; credential-callback с кнопки на логине уходит в
`POST /auth/oauth/google`, а с кнопки в Settings — в
`POST /auth/oauth/google/link` (проверено в браузере с инструментированным
GIS: реальный провайдер недоступен с фиктивным client id). GIS-предупреждений
в консоли нет. Найдено и исправлено: Settings монтировал `OAuthButtons` до
ответа `/auth/oauth/linked`, поэтому для уже привязанного Google успевал
создаться лишний GIS-iframe (запрос абортился); кнопки привязки теперь
рендерятся после загрузки списка привязанных провайдеров.

**Повторное frontend-ревью (2026-12-02):** исправлены найденные проблемы
восстановления после сбоя и состояния Settings:

- `utils/oauth.js` больше не кеширует rejected promise и не считает любой
  существующий `<script>` загруженным: упавший тег удаляется, успешный
  помечается `data-loaded`, а после загрузки проверяется наличие
  `window.google.accounts.id` / `window.AppleID.auth`. Повторный вызов после
  сбоя создаёт новый тег, поэтому вход и привязка восстанавливаются без
  перезагрузки страницы;
- `OAuthButtons.jsx` показывает `oauth_error`, если провайдерский global так и
  не появился, вместо пустого слота кнопки;
- `Settings.jsx` при ошибке `/auth/oauth/linked` больше не показывает кнопки
  привязки как при пустом списке: выводится alert с кнопкой «Повторить»,
  кнопки скрыты до успешной загрузки. Отвязка защищена ref-guard от повторного
  клика, а эффект зависит от `currentUser?.id`, поэтому сохранение профиля не
  вызывает лишний `/linked`;
- добавлен ключ `settings.linked_load_error` для ru/ky и стили `.linked-error`.

**Проверки:** `tests/test_oauth.py` (20 тестов) — создание аккаунта и
идентичности, повторный вход, Apple как отдельный провайдер, автопривязка по
подтверждённому email, отказ от привязки при `email_verified=false`, привязка
по активной сессии, `/link` и `/linked`, 409 при чужой идентичности,
409 при отвязке последнего способа входа, очистка email при отвязке (повторный
вход создаёт новый аккаунт, а не возвращает прежний), освобождение
идентичности удалённого
аккаунта, 503 без ключа, 401 на неверный токен, 403 для заблокированного,
отдельный тест, что проверка токена выполняется **не в главном потоке**, и
тест реального верификатора: локально подписанный RS256-токен принимается, а
чужой `aud`, чужой `iss` и истёкший `exp` отвергаются; отказ второго аккаунта
того же провайдера (409), отсутствие привязки для заблокированного (403) и
503 при недоступном провайдере. Сетевой JWKS в тестах
подменяется — без ключей провайдеров реальный поток не проверить.

Привязка телефона покрыта `tests/test_user_phone.py` (5 тестов): успешный
цикл код→номер, отказ на номер другого профиля до отправки SMS, повторная
проверка занятости при подтверждении, неверный код не меняет профиль, аккаунт
с телефоном не перепривязывается. Блок «Связанные аккаунты» покрыт
Vitest-тестом `Settings.linkedAccounts.test.jsx`: список привязанных
провайдеров, скрытие кнопки уже привязанного провайдера, отвязка, ошибка
загрузки с retry и защита от повторного unlink. Загрузчик GIS/Apple покрыт
`oauth.test.js` (Apple использует тот же `loadScript`). Итог прогона: 98
frontend-тестов в 26 файлах, `npm run build`
exit 0.

**Блокеры:** нужны `GOOGLE_CLIENT_ID`, `APPLE_CLIENT_ID` (Services ID),
`APPLE_TEAM_ID`, `APPLE_KEY_ID` и `.p8`-ключ Apple (Developer Program), а
также redirect-домены в консолях провайдеров. Без них поток невозможно
проверить end-to-end.

**Углубление (повторный аудит 2026-12-02):** закрыты 4 пограничных сценария
OAuth и привязки телефона:

- `POST /users/me/phone/send-code` (`routers/users.py`): в production-окружении
  (`IS_PRODUCTION=true`) при `delivered=false` удаляет созданный `SmsCode` и
  возвращает `503` вместо ложного `200`;
- резервный пароль (`POST /auth/password` в `routers/auth.py` и форма в
  `Settings.jsx`): запрещена установка пароля для OAuth-аккаунта без телефона
  (так как вход по паролю принимает только номер телефона); добавлен ключ
  `settings.password_need_phone` для `ru`/`ky`;
- нативный Capacitor WebView (`OAuthButtons.jsx`, `Settings.jsx`): web popup
  GIS/Apple скрыт при `isNativeApp()`, чтобы не блокировать экран внутри APK/IPA;
- GDPR-экспорт (`GET /users/me/export` в `routers/users_privacy.py`,
  `schemas.UserDataExport`): включено поле `linked_oauth_providers`.
- **Проверки:** `test_user_phone.py` (+2 теста), `OAuthButtons.retry.test.jsx`
  (native WebView guard), `npm test`, `pytest`.

### AUD-023 — перегруженный экран поездки

**Статус:** `[x]` закрыто; проверено по DOM-снимку в preview на `/trips/1`
(390×844). Отдельный скриншот от пользователя не потребовался.

**Что нашли:** `Trip.jsx` — 787 строк и ~30 inline-стилей на одном экране:
 hero-карточка маршрута, статус, кнопки «Завершить»/«Отменить»/«SOS»,
 сворачиваемая карта, участники, чат, платёжная карточка и модалки
 выстроены в один поток без явной визуальной иерархии. На мобильном первый
 экран занимают второстепенные блоки, а главное действие (связь с водителем,
 статус поездки) уезжает вниз.

**Направление редизайна:** sticky-заголовок со статусом и маршрутом, одно
основное действие, карта как отдельный блок, второстепенное — в сворачиваемые
секции; убрать inline-стили в `Trip.css`.

**Что сделали:**

- компактная sticky-строка показывает дату/время, маршрут `откуда → куда`,
  статус-pill и SOS; карточка водителя, счётчик и «Выезжаю» остаются в обычном
  потоке, поэтому шапка не съедает пол-экрана;
- у пассажира появилось основное действие «Написать водителю» — оно прокручивает
  к чату (`#trip-chat`), а не заставляет искать его в конце экрана; автоскролл
  самого чата ограничен `.chat-messages`, поэтому при открытии поездки страница
  не прыгает вниз;
- точки сбора и карта — сворачиваемые секции; карта по-прежнему lazy-load;
- inline-стили шапки, точек сбора, управления картой, заголовка чата и кнопки
  отмены вынесены в `Trip.css`;
- `Trip.test.jsx` проверяет маршрут в заголовке и CTA пассажира; targeted
  Trip/OAuth/Settings — 9 тестов, полный frontend — 99 тестов в 27 файлах,
  `npm run build` — exit 0.

### AUD-024 — вкладки «Попутчики / Активные / Мои» ломались после открытия запланированной поездки

**Статус:** `[x]` закрыто.

**Что нашли (объяснение «невоспроизводимого» бага):**

- в `App.jsx` обработчик `onOpenTrip` из хаба «Мои поездки» собирал вручную
  **частичный** объект поездки и писал его в `activeTrip`
  (`setActiveTrip(tripData)`), после чего открывал `/trips/:trip_id`;
- эффект гидратации deep-link'а имел условие
  `if (activeTrip?.id === routeTripId) return;` — то есть при совпадении id
  сервер **не опрашивался**, и экран поездки рендерился по заглушке;
- в заглушке не было `origin_lat/dest_lat`, `status`, `price_per_seat`,
  `payment`, полного `user`, поэтому экран поездки показывал пустую карту,
  пустые реквизиты и неверного собеседника;
- та же заглушка попадала в `activeTrip`, который используют вкладка «Мои»,
  баннер возобновления, `handleFinishTrip` и модалка отзыва — состояние
  вкладок рассинхронизировалось. Отсюда «работало как часы, потом странный
  баг»: зависит от того, открывали ли поездку из хаба или из матчей.

**Исправление:**

- `onOpenTrip` больше не пишет заглушку: только `navigate(/trips/:id)`;
- гидратация `/trips/:id` выполняется всегда, пока объект не помечен как
  серверный (`activeTrip.hydrated`), а не по совпадению id;
- результат `GET /trips/{id}` помечается `hydrated: true`, поэтому повторные
  переходы не делают лишних запросов;
- `onOpenActiveTrip` также не подменяет `activeTrip` вручную.

**Проверки:** `routes.test.js`, `ScheduledTrips.test.jsx`, `Trip.test.jsx`,
`vitest` (24 файла), `npm run build`.

### AUD-025 — в режиме попутчика карта в поездке рисовала прямую линию

**Статус:** `[x]` закрыто.

**Что нашли:**

- `Trip.jsx` передаёт в `RealMap` координаты из объекта поездки
  (`trip.origin_lat/dest_lat`). Для пассажира, открывшего поездку из хаба,
  это была заглушка без координат (см. AUD-024), поэтому `fromCoords`/`toCoords`
  были `null`;
- без координат `RealMap` брал текстовые адреса из офлайн-каталога и рисовал
  `estimateOfflineRoute()` — прямую линию `geometry: [a, b]`;
- если текст не находился в каталоге, запрос `/trips/route-preview` уходил с
  пустыми координатами, а бэкенд **молча** подставлял центр Бишкека
  (`or BISHKEK_CENTER`), поэтому вместо ошибки возвращался короткий отрезок
  «в центре»;
- у водителя координаты приходят из выбора точки на карте, поэтому маршрут
  строился корректно — отсюда асимметрия «у водителя норм, у пассажира линия».

**Исправление:**

- полная гидратация поездки по `/trips/:id` (AUD-024) — у пассажира теперь
  есть реальные координаты водительской поездки;
- `/trips/route-preview` больше не подставляет центр города вместо
  нераспознанного адреса: возвращается 422, поэтому клиент сохраняет свой
  офлайн-расчёт и не получает фальшивый маршрут «в центре»;
- офлайн-оценка в `RealMap` осталась как быстрый первый кадр, но после
  гидратации поездки её заменяет реальная геометрия OSRM (раньше замена не
  происходила из-за отсутствия координат в заглушке).

**Проверки:** `RealMap.test.jsx`, `Trip.test.jsx`, `test_geo_and_corridor.py`,
`vitest`, `pytest`, `npm run build`. Визуально в браузере не проверялось.

### AUD-026 — красный CI `Security` (`gitleaks`) и медленная сборка Android Gradle

**Статус:** `[x]` закрыто.

**Что нашли:**

- GitHub Actions workflow `.github/workflows/security.yml` падал в `gitleaks`:
  в истории коммита `5e42447` 5 фиктивных тестовых строк из
  `birge-backend/tests/test_api.py` (2 записи `AuthTokens`, 3 записи `Password`
  для HMAC/OTP/Bearer/тест-пароля) определялись как `generic-api-key` и
  `curl-auth-header`, а вывод без `--verbose` скрывал детали; кроме того,
  локальный фиктивный пароль `NewBirgePass456` заменён на нейтральный
  маркер `BirgePass2`;
- в `.github/workflows/mobile-build.yml` job `build-android` каждый раз
  скачивал Gradle и зависимости с нуля без кэширования.

**Исправление:**

- добавлен корневой `.gitleaksignore` для 5 подтверждённо тестовых
  false-positive фингерпринтов из исторического коммита `5e42447`;
- в `birge-backend/tests/test_api.py` строка `NewBirgePass456` заменена на
  тестовый пароль `BirgePass2`;
- в `.github/workflows/security.yml` добавлен `--verbose`;
- в `.github/workflows/mobile-build.yml` добавлен `gradle/actions/setup-gradle@v4`.

**Проверки:** локальный прогон `gitleaks detect --source . --redact --verbose`
по всей истории (`109 commits scanned`, `no leaks found`, exit 0).

### AUD-027 — OAuth и отозванный access token

**Статус:** `[x]` закрыто.

**Что было:** `_session_user()` проверял подпись access token, но не
`token_version`; старый токен после logout мог привязать новую OAuth-identity
к аккаунту жертвы.

**Исправление:** `_session_user()` сверяет `auth_service.get_token_version()`
с `User.token_version`; для явной привязки остаётся `/auth/oauth/{provider}/link`
через `get_current_user`. Regression-тест:
`test_revoked_access_token_cannot_link_provider`.

**Проверки:** `tests/test_oauth.py`; полный backend suite.

**Коммит:** `529b0eb`.

**Остаток:** при старом токене login-эндпоинт может создать/использовать
другой аккаунт и вернуть `200`, а не `401`; захват аккаунта закрыт, но
контракт ответа отличается от первоначального предложения.

### AUD-028 — точные адреса в поиске

**Статус:** `[x]` закрыто.

**Что было:** `/trips/matches` скрывал только номер автомобиля, оставляя
точные `origin`/`destination` и координаты любой авторизованной стороне.

**Исправление:** `_mask_public_trip_locations()` применяется в `/trips/matches`
и `/trips/feed`, заменяя endpoint на ближайший район и выставляя
`location_hidden=True`. Точный адрес доступен только участникам через
участнические эндпоинты. Тест: `test_matches_masks_exact_driver_locations`.

**Проверки:** backend suite, privacy-тесты матчинга и feed.

**Коммит:** `529b0eb`.

### AUD-029 — destructive delete поездки

**Статус:** `[x]` закрыто.

**Что было:** `DELETE /trips/{id}` физически удалял поездку, чат и заявки;
`Review.trip_id` уходил каскадом, включая историю завершённых поездок.

**Исправление:** guard возвращает `409` для `in_progress`, `completed`,
`active/matched` driver-поездок и scheduled driver-поездок с accepted
пассажирами. Для разрешённых случаев поездка переводится в `cancelled`,
pending/accepted заявки закрываются как `cancelled`, чат и история остаются
в БД. Повторная смена статуса отменённой поездки запрещена. `Review` больше
не уходит каскадом, потому что строка поездки сохраняется; старый retention
cleanup удаляет только давно отменённые поездки без чата и отзывов.

**Проверки:** `test_soft_delete_allows_scheduled_driver_without_accepted_passengers`
(чат и pending-заявка сохранены, реактивация — `409`), обновлённые
flow/concurrency-тесты; PostgreSQL concurrency — **11 passed**, полный backend
suite — **179 passed, 11 skipped**.

**Коммит:** `ae9f226`.

### AUD-030 — ключи рядом с backup-дампами

**Статус:** `[x]` закрыто (2026-12-16): автоматический dump, R2-копия, restore на чистом CI-runner и escrow-копия парольной фразы подтверждены.

**Что было:** `.backups/` содержал `.dump.gpg`, `.key` и
`pii_encryption.key` рядом друг с другом. Папка исключена из git, но ключ
рядом с дампом обесценивает шифрование при копировании папки или потере
рабочей машины.

**Что сделано 2026-12-04 / 2026-12-05:**

- passphrase бэкапа и `pii_encryption.key` перенесены из `.backups` в
  `$HOME/birge-keys` (вне репозитория, ACL только для текущего пользователя);
- passphrase проверена расшифровкой последнего дампа
  (`birge-20261128-0646.dump.gpg`, 57 227 байт plaintext);
- в `.backups` остались только `.gpg`, `.sha256` и `.manifest.txt`
  (плюс локальный `.upload.env`, не попадает в git);
- **настроен off-site в Cloudflare R2 (`S3`):** `birge-20261128-0646.dump.gpg`
  (включая `.sha256` и `.manifest.txt`) загружен и проверен командой
  `scripts/backup_upload.py verify --target s3 --stamp 20261128-0646` (SHA-256
  `32735bcd7fd6a36da26ca8ffdd6bdcbd78f9535184c60d987aff0f28b3b53670` совпал);
  Yandex Disk оставлен как нерабочий из-за `403 DiskUnsupportedUserAccountTypeError`;
- в `security.yml` добавлен шаг `Reject tracked key material`: CI падает на
  tracked `*.key`, `*.pem`, `*.p12`, `*.pfx`, `*.dump`;
- `docs/RUNBOOK.md` §5.5: правила custody, чек-листы escrow и restore drill,
  порядок ротации `PII_ENCRYPTION_KEY`; команды используют `$BIRGE_BACKUP_KEY`;
- в `birge-backend/pii_crypto.py` реализована двухключевая ротация
  (`PII_ENCRYPTION_FALLBACK_KEYS`, `needs_reencryption`, `reencrypt_to_primary`),
  добавлен идемпотентный CLI `birge-backend/scripts/rotate_pii_key.py` и тесты
  `tests/test_aud030_keys_and_backups.py` (включая preflight-тесты для
  `scripts/backup_upload.py`).

**Обновление 2026-12-11:** Postgres переведён на paid `0.1c-256mb`;
свежий `.backups/birge-20261211-0849.dump.gpg` (revision `b8d4f0a2c7e1`,
17 таблиц) загружен в R2 и проверен по SHA-256. Restore в новый локальный
кластер PostgreSQL 18.7 прошёл: 17/17 counts, revision, `/ready` и `/health`.
Это локальный кластер, не отдельная чистая машина.

**Обновление 2026-12-13:** SHA-256
`.backups/birge-20261211-0849.dump.gpg` совпал с `.sha256`, `gpg --decrypt`
прошёл без ошибок, копия в R2 сверена
(`backup_upload.py verify --target s3 --stamp 20261211-0849`) и совпала с
локальным файлом. Drill на чистой машине не выполнялся: нет чистого хоста,
escrow-копия недоступна, `backup.yml` ещё не на GitHub. Локальный
`pg_restore` 16.2 не читает дамп 18.7 (`unsupported version (0.1)`).
Что нужно для продолжения — RUNBOOK §5.5.2.

**Обновление 2026-12-16:** `backup.yml` в `origin/main`; добавлены шаги
Render API allow-list (коммит `7a4cc77`) и `include-hidden-files` для manifest
(`82ac551`). Secrets `BACKUP_DATABASE_URL`, `BIRGE_BACKUP_PASSPHRASE`,
`S3_ENDPOINT_URL`, `S3_BUCKET`, `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY`,
`RENDER_API_KEY` заданы; variable `RENDER_POSTGRES_ID=dpg-dbs1f6afngtc73bfaju0-a`.
Dump run `49761756891` создал `birge-20261216-0915.dump.gpg` (18 таблиц,
revision `d4a7e1f9b2c3`, encrypted SHA-256
`d07f856d90d566055f14e25cc91cbe49cc2d40331c546ff27e9d225cf7d5ebfb`),
загрузил в R2 и вернул allow-list в `[]`. Restore run `49761950340` на
чистом GitHub runner: `restore ok: 18 tables, revision d4a7e1f9b2c3, dump
20261216-0915`. PITR: `AVAILABLE` с `2026-12-12T23:11:46Z`. Escrow-копия
парольной фразы (Google Password Manager, запись `BASELINE_BACKUP_KEY`)
расшифровала `birge-20261216-0915.dump.gpg`; plaintext SHA-256
`b6ac037ce723b84afc1a4f1dbcfc8a9b1239b7e3091989ff8a50dfc3253429ad` совпал.

**Остаток после закрытия:** решить, нужен ли KMS/secret manager вместо файла
в `$HOME` (Уровень 2); вторую копию у второго держателя проверять
расшифровкой по чек-листу RUNBOOK §5.5.1.

P0.1 (free PostgreSQL) больше не применяется: база на paid-плане с 2026-12-11.

### AUD-031 — P1 backlog из аудита 2026-12-03

**Статус:** `[~]` частично: закрыто 9 из 15 пунктов; ещё 5 частично (Vercel Preview fail-closed, фоновые задачи, native refresh token, SLO/алерты, Web Push), 1 открыт (`is_verified` KYC). Vercel Preview ждёт staging API/auth proxy/CSP.

Сводный backlog; каждый пункт закрывается отдельно с тестами и проверками.

| Пункт | Статус | Остаток |
| --- | --- | --- |
| Vercel Preview смотрит в production API | `[~]` | Preview build теперь fail-closed: `assertPreviewBuildAllowed` валит `VERCEL_ENV=preview` (тест в `deployment.test.js`), пока `vercel.json`/CSP указывают production. Для включения нужен staging API + auth proxy + CSP |
| Нет pagination | `[x]` | Cursor `before_id` для сообщений + limit/offset для входящих и истории; UI «загрузить ещё» |
| Нет лимита WS | `[x]` | ws-ticket и счётчики соединений общие через Redis (Lua, lease 60s); при отказе Lua откатывает оба счётчика и удаляет нулевые ключи. Без Redis — process-local fallback. После падения воркера слоты истекают максимум за 60s |
| Фоновые задачи в web-процессе | `[~]` | Вынесена отдельная точка входа `worker.py` (`python -m worker`) и флаг `WEB_BACKGROUND_LOOPS_ENABLED` (`main.py`); reminder под DB-claim + `reminder_delivered_to`, cleanup/retention под Redis-lease. Остаток: отдельный paid worker/очередь в Render |
| Нет frontend typecheck/lint | `[x]` | Flat ESLint (`--max-warnings 0`) и `tsc --noEmit` с `checkJs` для app-кода в `npm run lint`/`typecheck` и CI; `src/sw.js` и тесты исключены. Prettier/pyright не добавлялись |
| Native refresh token в localStorage | `[~]` | На Android реализован нативный плагин `BirgeSecureStorage` (`SecureStoragePlugin.java`, Android Keystore AES/GCM + `MODE_PRIVATE`), сериализованная очередь записи/очистки и авто-миграция из `localStorage` в `client.js`. Остаток: iOS Keychain при наличии Xcode/macOS подписи |
| Неатомарный Redis rate limiter | `[x]` | Атомарный Lua `INCR`+`EXPIRE`, TTL не продлевается заблокированным |
| `SmsCode.phone` без unique | `[x]` | Unique index, дедупликация миграцией, retry на конкурентную вставку |
| CI PostgreSQL 16 vs production 18.6 | `[x]` | Backend, Playwright E2E и load-soak переведены на `postgres:18-alpine`; E2E получает внешний URL через `E2E_DATABASE_URL`, локально остаётся `pgserver` 16. Прогон `47181554026` на `0ee8211` (2026-12-03): Backend и Browser E2E — success |
| Нет SLO/алертов/on-call | `[~]` | Добавлены bounded rolling SLI/SLO (`slo.py`), admin-эндпоинт `GET /admin/slo` и playbook в RUNBOOK §12; внешние Sentry/Uptime alert rules настраиваются в панелях |
| Push-уведомления | `[~]` | Web Push (VAPID RFC 8291/8292): `push_subscriptions` (`b8d4f0a2c7e1`), `push_service.py`, `GET /push/vapid-public-key`, `POST`/`DELETE /push/subscribe`, `birge/src/utils/push.js`; **на прод Render добавлены `VAPID_*`** (`GET /push/vapid-public-key` → `enabled: true`). Android FCM готов (2026-12-12): `PushDeviceToken` (миграция `d4a7e1f9b2c3`), `fcm_service.py` (FCM HTTP v1), `POST`/`DELETE /push/device`, доставка через `push_service.py`, клиент `push.js` + `BirgePushBridgePlugin.java`, тесты `tests/test_push.py`. Остаток: iOS APNs/Firebase wiring (iOS-клиент намеренно не отправляет APNs-токен в FCM-only backend) и ключи для iOS |
| `is_verified` не проверяет личность | `[ ]` | Нужны phone/identity/vehicle verification |
| Нет data retention policy | `[x]` | Ежедневный job удаляет чат (`RETENTION_CHAT_DAYS`, 90), отзывы (`RETENTION_REVIEW_DAYS`, 365) и очищает координаты (`RETENTION_GEODATA_DAYS`, 30) терминальных поездок (`completed`, `cancelled`, `passenger_cancelled`); удаляет legacy-отзывы без `trip_id`; очищает `photo`/`car_photo` у обезличенных аккаунтов (`deleted_*`); под суточным Redis-lease; включается только `RETENTION_ENABLED=true` (по умолчанию выключен) |
| Clipboard UX | `[x]` | `await`, error-state и тест на отказ clipboard |
| Node version в документации | `[x]` | MEMORY приведён к Node 22+ |

**Ревью незакоммиченных P1 (2026-12-03):** исправлены два найденных
дефекта: `PATCH /trips/{id}/status` с `cancelled` теперь закрывает и pending
заявки, а `/trip-requests/incoming/` применяет фильтр активной/неполной
поездки до `limit/offset`, чтобы страницы не были пустыми при полном первой
страницы. `WSConnectionLimiter` при ошибке Redis reject-ит сокет, а не
смешивает Redis- и process-local счётчики; для чата добавлено продление
lease на heartbeat. Остаточный риск: Redis-счётчики не переживают
некорректный порядок release после истечения lease, поэтому окно
переполнения ограничено 60s; это зафиксировано в строке WS.

**Свежее ревью lint/typecheck (2026-12-03):** явный `sendDefaultPii: false`
возвращён в Sentry через локальный тип, а default no-op для `onRouteInfo`
вынесен на уровень модуля, чтобы не менять identity callback на каждом
рендере. В `Chat` исправлена гонка `hasOlder`: первое WS-сообщение до
initial history больше не скрывает кнопку загрузки навсегда — состояние
пересчитывается по длине истории и фиксируется только после исчерпания
старых страниц. Focus target в `ProfileDrawer` проверен: ref уже захвачен до
открытия, отдельной правки не потребовалось.

**Свежее ревью Chat/E2E (2026-12-03):** уведомления чата теперь считаются
по unseen `message.id`, а не по длине ограниченной страницы истории;
первый history batch помечается `initial` и не создаёт уведомлений. Это
закрывает пропуск уведомлений после 100 сообщений и защищает от ложных
уведомлений при initial history. E2E-харнесс принимает внешнюю БД только
с `E2E_ALLOW_EXTERNAL_DATABASE=1`, а `start-backend.mjs`/`global-teardown`
не останавливают и не удаляют локальный `pgserver`, если задан внешний URL.

**Vercel Preview fail-closed (2026-12-03):** добавлен
`src/utils/deployment.js` и вызов из `vite.config.js`; Preview-сборка падает
до использования production API/auth/CSP. Проверено вручную:
`VERCEL_ENV=preview npm run build` завершается с ошибкой, обычный build —
успешно. Для включения Preview нужны staging API, auth proxy и CSP.

**Повторное ревью Vercel guard/Chat/E2E (2026-12-03):** блокирующих дефектов
не найдено. Guard срабатывает только на `VERCEL_ENV=preview` и валит сборку
до вычисления production API URL; Chat отделяет initial history от новых
сообщений и не теряет уведомления после cap 100; E2E cleanup не запускает
и не удаляет локальный `pgserver` при внешней БД. Guard намеренно не имеет
opt-in: включать Preview только вместе со staging API/auth proxy/CSP.

**Фоновые задачи (2026-12-03):** reminder больше не помечает поездку
отправленной до доставки. `_collect_due_reminders` атомарно ставит
`reminder_claimed_at` и возвращает claim token; `_settle_reminder_claim`
ставит `reminder_sent` только после успешной доставки (или отсутствия
получателей), а при ошибке освобождает claim. Если процесс упал между claim
и settle, другой воркер повторит попытку через 15 минут. Cleanup использует
Redis-lease 900s и при ошибке Redis fail-closed, а стартовый cleanup больше
не выполняется каждым воркером без lease. При частичном сбое успешные
получатели пишутся в `Trip.reminder_delivered_to` под claim token
(`_record_reminder_delivery`), и retry уведомляет только тех, кому сообщение
ещё не ушло (миграция `c9e3b7f1a2d4`). Остаточный риск: доставка
at-least-once — падение после ответа Telegram, но до записи успешного
получателя, может повторить сообщение ему одному; отдельного durable
worker/queue и внешнего планировщика по-прежнему
нет.

**Code review доставки напоминаний (2026-12-03):** повторное ревью нашло
дефект в новом коде: после потери claim посреди отправки воркер продолжал
слать оставшимся получателям, хотя их уже отправлял новый владелец claim.
Отправка вынесена в `_deliver_reminder_messages`, которая останавливается
на первом неудачном `_record_reminder_delivery` и возвращает `False`.
Добавлен тест `test_reminder_sender_stops_when_claim_is_lost`; тест
частичного сбоя переведён на production-путь (подменённый
`auth.send_telegram_message`), а не только ручные record/settle. Остаточное
наблюдение вне изменения: поездка пассажира в статусе `scheduled`/`matched`
получает напоминание с ролью «Водитель»; это старое поведение, здесь не
исправлялось.

**Data retention (2026-12-03):** добавлены `apply_data_retention` и
`retention_loop` (проверка раз в час, Redis-lease 23h): для терминальных
поездок (`completed`/`cancelled`/`passenger_cancelled`) удаляются `ChatMessage` старше
`RETENTION_CHAT_DAYS` (по умолчанию 90) и очищаются
`origin_lat/lng`, `dest_lat/lng` старше `RETENTION_GEODATA_DAYS`
(по умолчанию 30). Поездки без `date` считаются по `created_at`, активные
поездки не трогаются. Остаток: отзывы, внешние фото/аватары и настройка
окон под требования продукта.

Retention — opt-in: без `RETENTION_ENABLED=true` `apply_data_retention`
возвращает нули, `run_retention_if_leader` не берёт Redis-lease, а
`startup_tasks` не создаёт `retention_loop`. Деплой по умолчанию данные не
удаляет; добавлен `test_data_retention_is_opt_in_by_default`.

**Роль напоминания пассажирской поездки (2026-12-03):** напоминание
владельцу больше не подписано жёстко «Роль: Водитель»: роль и эмодзи
берутся из `Trip.role`, поэтому `role="passenger"` получает
«Роль: Пассажир», а водительская поездка — прежний текст. Добавлен
`test_passenger_reminder_uses_passenger_role`; это закрывает наблюдение из
ревью доставки напоминаний выше.

**Проверки после закрытия семи пунктов:** `ruff check .` passed; backend
**201 passed, 12 skipped**; focused reminder/retention/lease **9 passed**; PostgreSQL
concurrency **12 passed**; Redis multiprocess **6 passed**; frontend **112
passed** (fresh targeted Vercel guard/Chat — **4 passed**); Playwright E2E
локально на PostgreSQL 16 — **10 passed**; `npm run lint` — 0 errors, 0
warnings; `npm run typecheck` — passed; production build passed; `ci.yml`
YAML — passed; Alembic `upgrade head` + `check` на SQLite и PostgreSQL
passed; OpenAPI/types перегенерированы без drift.

**CI PostgreSQL 18 (2026-12-04):** прогон `47181554026` на `0ee8211` закрыл
последний остаток строки: job Backend (с `postgres:18-alpine`) и Browser E2E —
`success`. Локальный E2E по-прежнему использует `pgserver` 16.2; это осознанное
расхождение, CI проверяет production-версию.

### AUD-032 — баги конкурентности, state-machine, N+1 и безопасности бэкенда

**Статус:** `[x]` закрыто.

**Что нашли (аудит 2026-12-03):**

- TOCTOU-гонка в `verify_sms_code` (`auth.py`): чтение/инкремент `attempts` и
  `is_used=True` без row-lock и условного SQL `UPDATE` позволяли двум
  параллельным запросам погасить один код или терять инкремент попыток;
- `PATCH /trips/{id}/status` (`routers/trips.py`) позволял откатывать уже
  `completed` поездки и завершать `scheduled` поездку пассажиром до её начала;
  `DELETE /trips/{id}` разрешал пассажиру удалить парную заявку во время
  `in_progress` поездки водителя;
- `cleanup_stale_trips` (`trip_maintenance.py`) автозавершал `recurrence_days`
  поездки без вызова `schedule_next_recurring_trip`, обрывая расписание;
- открытый WebSocket (`routers/chat.py`) не перепроверял
  `is_trip_participant`, не нормализовал `trip_id` до числа, а `SSEStreamLimiter`
  (`realtime.py`) делал `INCR`+`EXPIRE` неатомарно и смешивал Redis с локальной
  памятью (плюс fire-and-forget `release` и синхронный `_authorize_sse_ticket` в
  `trip_requests.py`);
- N+1 в `GET /users/me/trips` (нет `joinedload(Trip.user)`), до 1000+ sync Redis
  вызовов в `find_matches` (`geo.resolve_coords`), `db.commit()` внутри цикла
  `_collect_due_reminders`, пересчёт отзывов загрузкой всех строк, `ImgBB` и
  `build_pickup_plan` под открытой DB-сессией, обход `seats IS NULL` в фильтре
  полных машин;
- неэкранированный MarkdownV1 (`user.name`/`origin`), дубли `chat_id` в
  `telegram_bindings`, `/internal/get-binding` без `not IS_PRODUCTION`,
  `_origin_allowed` без проверки `_from_auth_proxy`, IPv6-бакет по `/128`,
  неиндексированные FK (`reviews.trip_id`, `chat_messages.sender_id`,
  `trip_requests.requester_trip_id`).

**Исправление:**

- `auth.py`: `.with_for_update()` + атомарные SQL `UPDATE` в `verify_sms_code`,
  `escape_telegram_markdown` для динамических строк Telegram, `to_thread` в
  `auth_delivery.py`, единый upsert по `chat_id` в `routers/bot.py` и guard
  `not IS_PRODUCTION` на `/internal/get-binding`;
- `routers/auth.py` и `auth_oauth.py`: проверка `_from_auth_proxy` перед
  доверием `x-forwarded-host`, нормализация IPv6 в `/64`, поддержка списка
  audience (web + native);
- `trip_locks.py`, `routers/trips.py`, `trip_maintenance.py`: общая
  `schedule_next_recurring_trip`, блокировка `completed` и преждевременного
  завершения/удаления, устранение `seats IS NULL` обхода, единый `INNER JOIN`,
  batch `prefetch_exact_coords` (`Redis mget`) в `geo.py`, snapshot-список в
  `_collect_due_reminders`;
- `realtime.py`, `routers/chat.py`, `routers/trip_requests.py`: Lua-скрипты
  `_SSE_ACQUIRE_LUA` / `_SSE_RELEASE_LUA` / `_WS_RELEASE_LUA`, fail-closed
  `SSEStreamLimiter`, `O(1)` `_socket_trips`, канонизация `trip_id` + проверка
  участия в `_connection_revoked`, `to_thread(_authorize_sse_ticket)`, awaited
  `release`, `redis_stub.py`;
- `routers/users.py`, `routers/reviews.py`, `routers/trips_realtime.py`:
  `joinedload(Trip.user)`, `.limit(100)` на `scheduled-trips`, `lock_current_user`
  в `PATCH /users/me`, `db.close()` перед `ImgBB` и `build_pickup_plan`, SQL
  `SUM`/`COUNT` в `reviews.py`, проверка thread/asker и ролевой dispatch в
  `inquiries`;
- `models.py` + миграция `f3a9d2e8c1b0`: индексы FK и дедупликация +
  `unique=True` для `telegram_bindings.chat_id`.

**Проверки:** `ruff check .` — чисто; `pytest -q` — **208 passed, 12 skipped**
(включая новые тесты в `test_flows.py`); `alembic upgrade head && alembic check`
(fresh SQLite) — чисто; `gitleaks` (`114 commits`) — 0 утечек.

### AUD-033 — фронтенд-баги, polling-шторм, PWA и Capacitor UX

**Статус:** `[~]` баги React/PWA/WebView исправлены; нативный OAuth, iOS Push
(APNs/Firebase) и iOS Keychain ждут внешних ключей и настройки Xcode; Android
Keystore и Android FCM готовы.

**Что нашли и исправили:**

- **Самоотзыв водителя (`useTripActions.js`, `Trip.jsx`, `App.jsx`):** после
  гидратации `GET /trips/{id}` `activeTrip.user` содержал самого водителя —
  теперь водитель оценивает фактического пассажира (`passengers[0]`), а поездка
  без пассажиров завершается без модалки отзыва; на `<Trip>` добавлен
  `key={activeTrip.id}`;
- **Поллинг и гонки (`Matches.jsx`, `useIncomingRequests.js`, `Feed.jsx`,
  `ScheduledTrips.jsx`, `TripInquiryModal.jsx`, `Trip.jsx`):** 6-сек автополлинг
  `Matches` передаёт `searchCriteria.seats || 1` вместо `1`, даты `today/tomorrow`
  вычисляются динамически, fallback polling выключается при открытом SSE, все
  интервалы пропускают скрытые вкладки (`document.visibilityState === 'hidden'`);
- **Компоненты (`AddressInput.jsx`, `TripHistory.jsx`, `Settings.jsx`,
  `OfflineIndicator.jsx`, `PushNotification.jsx`, `ReviewModal.jsx`,
  `TelegramChallengeStep.jsx`, `utils/api/chat.js`):** защита геокода от
  устаревших ответов, error-экран и retry в истории, счётчик правок в
  `Settings` и вывод серверной ошибки, очистка таймеров, игнор `Escape` после
  отправки отзыва, 1s debounce resume-проверок Telegram, динамическое чтение
  `getCurrentUserId()` в `chat.js`;
- **Capacitor UX, PWA и бандл (`App.jsx`, `Login.jsx`, `TripAcceptedCard.jsx`,
  `ScheduledTrips.jsx`, `PushNotification.css`, `sw.js`, `main.jsx`,
  `vite.config.js`, `index.html`, `index.css`):** системная кнопка «Назад»
  возвращает на ввод номера в `Login` и в `/scheduled` с `/trips/:id`,
  двухшаговая отмена без `window.confirm`, `safe-area-inset-*`, снятие
  принудительного `window.location.reload()` в SW, `React.lazy` для вторичных
  экранов (`index-*.js` 395.9 KB → **276.62 KB**, PWA precache 1867.14 KiB →
  **736.42 KiB**), вынос Google Fonts в `<link>` из блокирующего CSS `@import`.

**Проверки:** `npm run lint` (`0` warnings), `npm run typecheck`, `vitest` (**30
файлов / 114 passed**), `npm run build`, `npm run mobile:prepare`, Playwright E2E
(**10 passed** на временном PostgreSQL).

**Остаток:** доделать Keychain и iOS APNs/Firebase Push после настройки Xcode/Apple подписей и установить нативные Capacitor-плагины Google/Apple OAuth (Android Keystore для `refresh_token`, Android FCM Push и PWA Web Push VAPID уже реализованы — см. AUD-031).


## Находки 2026-12-11

### AUD-034 — номер телефона в URL внешнего аватара

**Статус:** `[x]` закрыто.

**Что нашли:** при создании аккаунта через `POST /auth/verify-code` и
`POST /auth/telegram-challenge/complete` новый пользователь получал фото
`https://i.pravatar.cc/150?u=...`. Браузер загружал картинку, поэтому
сервис аватаров получал номер телефона в открытом виде.

**Влияние:** утечка PII третьей стороне без согласия пользователя.

**Исправление:** оба места используют нейтральный
`https://i.pravatar.cc/150` без параметра; номер в URL больше не попадает.

**Очистка production (2026-12-16):** перед записью использован свежий бэкап
`birge-20261216-0915` (09:15 UTC, restore проверен в CI, run `49761950340`).
Dry-run `birge-backend/scripts/cleanup_legacy_avatars.py` нашёл 2 профиля
(`user_id=1`, `user_id=2`, URL замаскирован `?u=***`); `--apply --confirm`
обновил 2 строки на `https://i.pravatar.cc/150`; повторный dry-run —
`Matched legacy phone avatars: 0`. Для подключения с рабочей машины временно
открыт IP `92.62.77.247/32`, после операции allow-list снова `[]`. Другие
данные не менялись.

**Остаток:** нет. Старые URL в production очищены 2026-12-16.

**Проверки:** `tests/test_audit_20261211.py::test_new_account_avatar_does_not_embed_phone`;
cleanup script — dry-run и apply на временной PostgreSQL; production dry-run →
apply → post-check 0 (2026-12-16).

**Коммиты:** `f80416a`, `57120ac` (скрипт); очистка production и docs — 2026-12-16.

### AUD-035 — будущую поездку можно начать или завершить

**Статус:** `[x]` закрыто.

**Что нашли:** водитель мог вызвать `PATCH /trips/{id}/status` с `in_progress`
или `completed` для `scheduled`-поездки с датой в будущем. Завершение
закрывало принятые заявки и создавало следующую повторяющуюся поездку.

**Влияние:** преждевременное завершение, неверные статусы у пассажиров и
лишняя повторяющаяся поездка.

**Исправление:** для `in_progress` и `completed` добавлена проверка
`trip.date > today`; API возвращает 409.

**Проверки:** `tests/test_audit_20261211.py::test_future_scheduled_trip_cannot_start_or_complete`.

**Коммиты:** не создавались.

### AUD-036 — заявка без сверки даты поездок

**Статус:** `[x]` закрыто.

**Что нашли:** `POST /trip-requests/` сравнивал маршрут, но не дату
пассажирской и водительской поездок. `PATCH /trip-requests/{id}` тоже не
перепроверял дату. Заявку на завтра можно было принять на сегодняшнюю поездку.

**Влияние:** подтверждённая бронь на неверный день и занятые места.

**Исправление:** при создании заявки и при принятии, если даты заданы и
различаются, API возвращает 400/409.

**Проверки:** `tests/test_audit_20261211.py::test_request_rejects_mismatched_trip_date`.

**Коммиты:** не создавались.

### AUD-037 — поездка с прошедшей датой

**Статус:** `[x]` закрыто.

**Что нашли:** `POST /trips/` принимал `date` в прошлом и записывал поездку
как `active`. В ленте она скрыта фильтром даты, но остаётся в истории.

**Влияние:** мусорные записи и неверные счётчики активных поездок.

**Исправление:** дата раньше сегодняшней отклоняется с 400.

**Проверки:** `tests/test_audit_20261211.py::test_past_trip_creation_is_rejected`.

**Коммиты:** не создавались.

### AUD-038 — rate limit падает на память процесса при отказе Redis

**Статус:** `[x]` закрыто.

**Что нашли:** `RateLimiter.hit_sync` при любой ошибке Redis писал полный
traceback и шёл в память процесса. С несколькими воркерами лимиты OTP и
пароля становились независимыми, а каждый запрос ждал 2 с socket timeout.

**Исправление:** добавлен circuit breaker на 5 с: после первой ошибки Redis
не опрашивается, warning пишется один раз за окно, затем снова probe.
Чувствительные лимиты теперь передают `fail_closed=True`: при настроенном
`REDIS_URL` и недоступном Redis (или во время cooldown) `RateLimiter`
выбрасывает `RateLimitUnavailableError`, а обработчик в `main.py` возвращает
503, не переходя на память процесса. Это auth-вход/OTP, refresh, login-code,
exchange-code, telegram-challenge, OAuth и привязка OAuth, смена пароля,
привязка/подтверждение телефона, Telegram-ссылка входа и дневной бюджет
fallback-доставки OTP. Без `REDIS_URL` память остаётся штатным backend для
локальной разработки и тестов. Нечувствительные лимиты по-прежнему
используют память при отказе Redis ради доступности.

**Проверки:** `tests/test_audit_20261211.py` — unit-тесты strict-режима,
fail-closed ответы 503 для auth/OAuth/bot/phone и пропуск fallback-доставки;
полный backend — см. журнал.

**Остаток:** нечувствительные ручки (поездки, чат, push, профиль и т.п.) при
отказе Redis остаются per-process fail-open; при необходимости их можно
перевести на `fail_closed=True` точечно.

**Коммиты:** `f2a8be6`.

### AUD-039 — поиск телефона не использует индекс

**Статус:** `[x]` закрыто.

**Что нашли:** `find_user_by_phone` всегда добавлял `LIKE '%<tail>%'` в тот же
запрос. Ведущий `%` не даёт использовать индекс `users.phone`; каждый логин
и привязка Telegram сканировали таблицу. `get_telegram_chat_id` делал так же
через `endswith`.

**Исправление:** сначала точные совпадения по e164/формату/цифрам; `LIKE` и
suffix-поиск выполняются только если точного совпадения нет. Legacy-строки из 9 цифр
по-прежнему находятся.

**Проверки:** `tests/test_audit_20261211.py::test_legacy_phone_format_still_resolves`.

**Остаток:** для очень старых строк с пробелами suffix-поиск может не найти
номер; такие строки нужно один раз нормализовать миграцией.

**Коммиты:** не создавались.

### AUD-040 — CORS по умолчанию доверяет старым origin

**Статус:** `[x]` закрыто.

**Что нашли:** в production при пустом `ALLOWED_ORIGINS` оставался встроенный
список старых Vercel/Firebase-доменов. Любой из них мог проходить проверку
origin для auth.

**Исправление:** legacy Vercel/Firebase-домены убраны из списка по умолчанию.
В production без `ALLOWED_ORIGINS` разрешён только canonical
`https://birge-professional.vercel.app`; пишется warning, deploy не падает.
Явный `ALLOWED_ORIGINS` остаётся рекомендуемым.

**Проверки:** `tests/test_config_guard.py` — 8 тестов; live `OPTIONS` на
`birge-api`: canonical origin получает `200` и `access-control-allow-origin`,
legacy `birge-nine.vercel.app` — `400` без allow-origin.

**Остаток:** прямой `printenv` на Render недоступен (нет SSH-ключа), но
поведение deploy `333cbe8` доказывает, что CORS настроен явно: старый код без
guard разрешал бы legacy-домен. При смене frontend-домена задать
`ALLOWED_ORIGINS` вручную.

**Коммиты:** не создавались.

### AUD-041 — push endpoint не проверял DNS

**Статус:** `[x]` закрыто.

**Что нашли:** `validate_push_endpoint` блокировал литеральные приватные IP и
локальные имена, но не резолвил обычный hostname. Публичное имя с A-записью
на приватный адрес проходило проверку, а сервер потом делал туда POST.

**Исправление:** в production hostname резолвится через `getaddrinfo`, все
адреса проверяются; endpoint повторно валидируется перед отправкой в
`asyncio.to_thread`, чтобы не блокировать event loop.

**Проверки:** `tests/test_push.py::test_push_endpoint_rejects_hostname_resolving_to_private_ip`
и `::test_push_endpoint_accepts_public_resolution`.

**Остаток:** DNS rebinding между проверкой и запросом полностью не исключён;
для push-сервисов можно добавить allowlist FCM/Mozilla/Apple.

**Коммиты:** не создавались.

### AUD-042 — `/trips/matches` считает до 500 кандидатов за запрос

**Статус:** `[x]` закрыто.

**Что нашли:** запрос выбирает до 500 поездок, затем для каждой делает
геокодирование и corridor-матчинг в одном запросе. Пока в базе 45 поездок,
это не проявляется; при росте числа объявлений вырастут p95 и нагрузка на CPU.

**Влияние:** потенциальная деградация поиска; замеров на большом объёме нет.

**Исправление:** поиск сначала отсекает кандидатов в SQL:

- bbox маршрута с запасом 2,5 км (corridor равен 2 км). Для пассажира bbox
  маршрута водителя должен пересекать оба пункта поиска; для водителя оба
  пункта пассажира должны быть внутри bbox маршрута;
- строки без координат остаются в выборке: для них работает текстовый fallback;
- фильтр по дате применяется в том же SQL-запросе до ограничения кандидатов;
- `limit` (по умолчанию 100, максимум 500) и `offset` режут уже
  ранжированный список, поэтому страницы стабильны и не пересекаются;
- клиент Matches листает страницы по 100 кнопками «Назад» и «Далее»,
  авто-опрос обновляет текущую страницу; совпадения сверх 100 остаются
  доступны;
- ограничение 500 кандидатов оставлено как защита от больших выборок.

**Замер p95:** `scripts/benchmark_matches_p95.py` на временной PostgreSQL,
10 000 поездок, 5% на коридоре (500 кандидатов), 197 прямых вызовов
обработчика без HTTP.
До: p50 109,78 ms, p95 175,33 ms, p99 200,8 ms, вернулось 14 совпадений.
Полная страница `limit=500`: p50 200,84 ms, p95 271,47 ms, p99 385,38 ms,
вернулось 500; это выше цели. Default `limit=100`: p50 79,73 ms,
p95 146,47 ms, p99 225,18 ms, вернулось 100 (второй прогон дал p95
150,24 ms). Поэтому default снижен до 100, а клиент получил пагинацию.
Старый cap 500 брал самые новые поездки и терял старые совпадения; bbox
prefilter и pagination это исправили.
Замер локальный, не на production.

**Проверки:** `tests/test_audit_20261211.py::test_matches_bbox_prefilter_skips_far_routes_and_keeps_legacy_rows`,
`::test_driver_matches_bbox_keeps_on_route_passenger_and_filters_far`,
`::test_matches_pagination_is_stable_and_has_no_overlap`,
`::test_matches_default_page_caps_at_100_and_explicit_limit_reaches_all`;
full backend — **258 passed, 12 skipped**; AUD-042 tests на PostgreSQL —
**4 passed**; benchmark на PostgreSQL — 197 замеров; `ruff` passed.
Frontend: full suite — **147 passed**; тесты pagination, off-page SSE/status,
сохранения отслеживаемых заявок между перезагрузками, немедленной их проверки
при открытом SSE, fallback polling (отслеживаемые ID идут первыми из-за
лимита 50), игнорирования ответа автополлинга старой страницы, возврата на
первую страницу при опустении текущей и защиты терминального статуса от
позднего ответа; очистка tracking при новом поиске; typecheck и lint.

**Коммиты:** `8977923`, `8e58a5a`; текущее исправление default, пагинации
и tracking заявок — в рабочем дереве.

### AUD-043 — удаление аккаунта оставляло текст чата и автора отзыва

**Статус:** `[x]` закрыто.

**Что нашли:** `DELETE /users/me` очищал профиль и платёжные поля, но
`chat_messages.text` и `reviews.author_name` оставались. Пользователь мог
написать в чат телефон или адрес, и эти данные сохранялись после удаления.

**Исправление:** сообщения пользователя обезличиваются (`text="[удалено]"`,
`sender_id=NULL`); схема `ChatMessage.sender_id` стала `Optional[int]`, поэтому
история после удаления не падает с 500. У отзывов, написанных пользователем,
очищается `author_id`, а `author_name` становится «Удалённый пользователь».
Строки остаются, чтобы у второго участника не пропала история.

**Сроки хранения (2026-12-13):** политика `birge/public/privacy.html` §5
описывает фактическое поведение при `RETENTION_ENABLED=false`: профиль и
контакты удалённого аккаунта очищаются сразу; чат и написанные отзывы
обезличиваются сразу; история завершённых поездок и полученные отзывы
хранятся для безопасности и разбора споров; отменённые поездки без чата и
отзывов удаляются через 14 дней. Автоматические окна 90/365/30 дней
включаются только с `RETENTION_ENABLED=true`. Политика не обещает удаление
истории поездок и полученных отзывов: отдельного пути в API нет.

**Остаток:** нет. Политика и текущая конфигурация совпадают.

**Проверки:** `tests/test_audit_20261211.py::test_account_deletion_anonymizes_chat_and_review`
(включая `GET /trips/{id}/messages` после удаления).

**Коммиты:** не создавались.

### AUD-044 — устаревшие AUDIT и ROADMAP

**Статус:** `[x]` закрыто.

**Что нашли:** после paid Postgres и свежего бэкапа `AUD-030` всё ещё требовал
дамп `b8d4f0a2c7e1`, а `ROADMAP` писал, что upgrade до paid ещё впереди.

**Исправление:** сводка и запись `AUD-030` обновлены; `ROADMAP` P1 описывает
paid-план, локальный restore и R2-копию.

**Проверки:** сверка строк с `docs/RUNBOOK.md` и `docs/HANDOFF.md`.

**Коммиты:** не создавались.

### AUD-045 — нет автоматических бэкапов и weekly restore

**Статус:** `[x]` закрыто (2026-12-16): workflow на GitHub, секреты заданы,
dump и restore на чистом runner прошли, PITR доступен.

**Что нашли:** encrypted dump снимается вручную; weekly restore drill не
запускается по расписанию. PITR 3 дня в Render Recovery ещё не проверен.
Clean-machine restore и escrow check по AUD-030 не выполнены. Production-
сценарий с двумя тестовыми аккаунтами не прогнан: нет
`.test-accounts.local.json`.

**Влияние:** RPO зависел от человека; при потере машины не было доказанного
восстановления на чистом хосте.

**Что сделано 2026-12-12:**

- `scripts/db_backup.py` — `dump` (pg_dump custom, SHA-256 plaintext, GPG
  AES256 + SHA-512 S2K, расшифровка и `pg_restore --list`, manifest с counts
  и Alembic revision, опциональная загрузка), `verify`, `restore` в
  scratch-БД и `latest`; пароль БД не печатается, plaintext удаляется,
  restore поверх источника запрещён;
- `scripts/backup_upload.py` — `download` и выбор последнего remote stamp;
- `.github/workflows/backup.yml` — ежедневно 02:20 UTC dump + upload + verify
  в R2, еженедельно в воскресенье 03:20 UTC restore в одноразовый
  PostgreSQL 18 и сверка набора таблиц и revision с manifest; ручной запуск
  для `dump` и `restore`;
- `docs/RUNBOOK.md` §5.6 — секреты, сеть, ручные команды и границы counts.

**Проверки:** `tests/test_backup_job.py` — 7 тестов (manifest round-trip,
stamps, redaction URL, отказ restore поверх источника, checksum, `PG_BIN`),
вместе с AUD-030 — **9 passed**; `ruff` по скриптам — чисто; YAML workflow
разобран локально. Сквозной прогон 2026-12-12 на PostgreSQL 18.7 и
S3-эмуляторе: dump → upload → download → restore в пустую базу, counts и
revision совпали, подмена архива отклонена. Docker на машине нет, поэтому
прогон шёл локально, без контейнера.

**Обновление 2026-12-16:** workflow в `origin/main`; коммит `7a4cc77` добавил
открытие и возврат Render allow-list через `RENDER_API_KEY` и
`RENDER_POSTGRES_ID`, коммит `82ac551` — `include-hidden-files` для
manifest-артефакта. Заданы secrets `BACKUP_DATABASE_URL`,
`BIRGE_BACKUP_PASSPHRASE`, `S3_ENDPOINT_URL`, `S3_BUCKET`,
`S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY`, `RENDER_API_KEY`; variable
`RENDER_POSTGRES_ID`. Run `49761756891` (`mode=dump`): зелёный, дамп
`birge-20261216-0915` в R2, allow-list восстановлен в `[]`, manifest в
артефакте `backup-manifest`. Run `49761950340` (`mode=restore`): зелёный,
`restore ok: 18 tables, revision d4a7e1f9b2c3, dump 20261216-0915`. PITR:
`recoveryStatus=AVAILABLE`, `startsAt=2026-12-12T23:11:46Z`.
Первый запуск dump 2026-12-16 упал из-за пустого allow-list (run
`49754019828`); после `7a4cc77` прошёл. Escrow-копия парольной фразы
подтверждена в AUD-030.

**После закрытия (2026-12-16):** первый плановый прогон по расписанию —
2026-12-20 03:20 UTC, проверить в Actions; production-сценарий с двумя
тестовыми аккаунтами (нет `.test-accounts.local.json`) остаётся отдельной
ручной проверкой вне автоматизации бэкапов.

**Коммиты:** `7d28d7b`, `7a4cc77`, `82ac551`; запись и RUNBOOK §5.6 — в
docs-коммите после них.

### AUD-046 — шторм уведомлений водителя, гонка polling `Matches` и потеря SSE-заявки

**Статус:** `[x]` закрыто (2026-12-12).

**Что было:**

- первый снимок входящих заявок открывал очередь и проигрывал звук и
  системные уведомления для всех заявок, которые уже ждали водителя;
- авто-polling `Matches` мог применить ответ страницы, которая уже не
  показывалась, и вернуть старые карточки;
- заявка, пришедшая по SSE во время первого снимка, отбрасывалась слиянием
  очереди, если снимок её не содержал: звук уже был, а карточка исчезала.

**Исправление:**

- тихий первый снимок (`initialSyncDone`): очередь и `seen` наполняются без
  звука и системных уведомлений, модалка открывается;
- polling `Matches` проверяет поколение страницы и offset после ответа
  (`pageRequestRef`, `pageOffsetRef`); `pageOffsetRef` — источник истины;
- `seen` живёт одну сессию водителя; заявки, пришедшие по SSE до снимка и
  отсутствующие в нём, сохраняются в очереди;
- счётчик = размер снимка + свежие SSE-заявки, которых в снимке нет.

**Проверки:** `src/hooks/useIncomingRequests.test.jsx` (6 тестов, включая
вторую копию заявки из снимка), `src/screens/Matches.test.jsx`; frontend suite
**176 passed / 36 файлов**, lint, typecheck, build — exit 0.

**Остаток:** при больше 50 ожидающих заявках счётчик ограничен страницей;
отмена между снимком и его ответом снимается следующей синхронизацией.

**Коммиты:** `649e114`, `d8c0b98`.

## Находки 2026-12-18

### AUD-047 — гонка удаления аккаунта с чатом, вопросом и отзывом

**Статус:** `[x]` закрыто (2026-12-18).

**Что было:** запись сообщения (`routers/chat.py`, `routers/trips.py`),
вопроса (`routers/trips_realtime.py`) и отзыва (`routers/reviews.py`) проверяла
право и сессию до вставки, но не блокировала строку пользователя.
`_delete_account_sync` (`routers/users_privacy.py`) под `lock_current_user`
обезличивает чат и отзывы и коммитит; параллельная вставка могла закоммититься
после этого и сохранить `sender_id`/`author_id` удалённого аккаунта, исходный текст
и имя. Бан в `routers/admin.py` так же не fences эти записи.

**Влияние:** нарушение гарантии удаления/бана (AUD-013, AUD-043): PII удалённого
пользователя или сообщение от заблокированного аккаунта оставались в БД/чате.

**Исправление:**
- `_persist_chat_message` (`routers/chat.py`) в собственной сессии блокирует
  отправителя через `lock_user_rows`, проверяет `ticket_version`, `is_blocked` и
  участие в поездке до вставки; при отзыве возвращает `None`, и WS закрывается с
  кодом 1008 без рассылки;
- `_persist_rest_trip_message_sync` (`routers/trips.py`) использует
  `lock_current_user` и проверку `is_blocked` перед проверкой участия и вставкой;
- `_create_trip_inquiry_sync` (`routers/trips_realtime.py`) блокирует автора,
  владельца поездки и asker в возрастающем порядке id, перечитывает поездку после
  блокировки и проверяет активность участников; поля отправителя снимаются до
  коммита;
- `create_review` (`routers/reviews.py`) блокирует автора и target в возрастающем
  порядке id и проверяет `token_version`/`is_blocked` автора.

**Проверки:** `ruff check .` — clean; локальный backend suite — **330 passed,
18 skipped**; PostgreSQL concurrency suite на одноразовом PostgreSQL (`pgserver`) —
**18 passed**, включая новые:
`test_chat_message_waits_for_account_deletion_and_is_rejected`,
`test_rest_trip_message_waits_for_account_deletion_and_is_rejected`,
`test_trip_inquiry_waits_for_account_deletion_and_is_rejected`,
`test_review_waits_for_author_account_deletion_and_is_rejected` (все в
`tests/test_postgres_concurrency.py`).

**Коммит:** `09b10d3`; CI run `50273177366`, Security run `50273177679` —
success (2026-12-18).

### AUD-048 — загрузка фото перезаписывает очищенный профиль

**Статус:** `[x]` закрыто (2026-12-18).

**Что было:** `_save_uploaded_photo_sync` (`routers/users.py`) читала
пользователя без `FOR UPDATE` и затем делала `setattr` + `commit`. Удаление
аккаунта (`routers/users_privacy.py`) под блокировкой обнуляет `photo`,
`car_photo` и увеличивает `token_version`. Если загрузка прочитала строку до
коммита удаления, её UPDATE после ожидания блокировки мог перезаписать фото URL;
аналогично была возможна запись после logout/бана.

**Влияние:** фото удалённого/заблокированного аккаунта сохранялось или
восстанавливалось после удаления (при выключенном retention — бессрочно).

**Исправление:** `_save_uploaded_photo_sync` теперь блокирует строку
пользователя через `lock_user_rows` и проверяет `locked_user_is_current`
(удалённый телефон `deleted_` и `token_version`) и `is_blocked` до изменения поля
и коммита.

**Проверки:** `ruff check .` — clean; локальный backend suite — **330 passed,
18 skipped**; PostgreSQL concurrency suite на одноразовом PostgreSQL (`pgserver`) —
**18 passed**, включая новый
`test_photo_upload_waits_for_account_deletion_and_is_rejected`.

**Коммит:** `09b10d3`; CI run `50273177366`, Security run `50273177679` —
success (2026-12-18).

### AUD-049 — паника держит соединение БД во время Telegram-запроса

**Статус:** `[x]` закрыто (2026-12-18).

**Что было:** `send_panic_alert` (`routers/trips.py`) вызывал `db.close()`, чтобы
освободить соединение перед внешним запросом, но затем читал
`current_user.name`/`current_user.phone`. Fallback `get_telegram_chat_id` мог
закоммитить сессию и истечь ORM-объекты; после закрытия сессии обращение к ним
падало с `DetachedInstanceError` или требовало повторного обращения к ORM.

**Влияние:** паника могла отвечать 500 при fallback-привязке Telegram; сессия/ORM
использовались после закрытия и внешний HTTP-вызов мог удерживать соединение.

**Исправление:** `send_panic_alert` снимает `user_id`, `user_name` и `user_phone`
в строковые значения до await/commit и использует только их после `db.close()`;
к `current_user` после закрытия сессии не обращается.

**Проверки:** регрессионный тест
`test_panic_alert_snapshots_user_before_db_close_and_lookup_commit` в
`tests/test_api.py` (legacy `TelegramBinding` заставляет lookup сделать commit и
истечь ORM до `db.close()`); `ruff check .` clean, backend suite — **333 passed,
18 skipped**.

### AUD-050 — OTP-фолбэк дважды списывает дневной бюджет

**Статус:** `[x]` закрыто (2026-12-18).

**Что было:** `WebhookFallbackDeliveryProvider.send_code` (`auth_delivery.py`)
вызывал `limiter.hit` для телефонного и глобального счётчиков до проверки
результата. При исчерпанном лимите телефона глобальный счётчик всё равно
увеличивался; при отказе глобального расходовался лимит телефона.

**Влияние:** один номер/клиент мог быстрее исчерпать общий дневной бюджет
внешних OTP и временно лишить доставки других пользователей.

**Исправление:** добавлен `RateLimiter.hit_many`/`hit_many_sync` — атомарная
проверка всех лимитов через Redis Lua (`_RATE_LIMIT_MANY_LUA`) или
`_memory_hit_many` под блокировкой: счётчики увеличиваются только если все
проверки прошли. `send_code` проверяет phone и global одним вызовом; при отказе
любой лимит не расходуется другой счётчик и внешний HTTP не вызывается.
Fail-closed при недоступном Redis сохранён.

**Проверки:** регрессионные тесты
`test_delivery_provider_phone_cap_rejection_does_not_spend_global_budget`,
`test_delivery_provider_global_cap_rejection_does_not_spend_phone_budget` и
расширенный `test_delivery_provider_webhook_fallback_respects_budget_caps` в
`tests/test_api.py`, а также `test_otp_fallback_budget_fails_closed_when_redis_is_down`;
`ruff check .` clean, backend suite — **333 passed, 18 skipped**.

### AUD-051 — отзыв попутчику без прямой завершённой заявки

**Статус:** `[x]` закрыто (2026-12-18).

**Что нашли:** в `create_review` (`routers/reviews.py:71`) условие
`if not joint and trip.status != "completed"` пропускает отзыв для любого
участника завершённой поездки, даже если между автором и получателем нет прямой
завершённой заявки «пассажир ↔ водитель». `is_trip_participant` при этом
пропускает двух попутчиков одной завершённой поездки.

**Влияние:** через API пассажир мог оценить другого пассажира, хотя UI
предлагает оценивать только водителя/пассажиров; это влияло на `trust_rating`
и могло быть использовано для накрутки/неожиданных отзывов.

**Исправление:** заменено на строгое `if not joint:` в `routers/reviews.py`,
теперь отзыв допускается только при наличии завершённой заявки `TripRequest`
между автором и получателем.

**Проверки:** тест `test_aud051_review_requires_completed_request_even_when_trip_completed`
в `birge-backend/tests/test_audit_fixes.py`.

**Остаток / следующий шаг:** нет.

### AUD-052 — удалённые и заблокированные профили в публичных ручках

**Статус:** `[x]` закрыто (2026-12-18).

**Что нашли:** `read_user_public_showcase` (`routers/users.py:101-155`) проверяет
`is_blocked`, но не `deleted_`; `read_user_public` (`routers/users.py:157-180`)
не проверяет ни `is_blocked`, ни `deleted_` для себя/участников. Остальные
ручки с профилями и поездками обычно скрывают такие аккаунты как 404.

**Влияние:** удалённый или заблокированный профиль оставался доступен по прямому
id (метаданные, рейтинг, полученные отзывы).

**Исправление:** добавлен `_is_deleted_user(user)` и единая проверка
`not user or user.is_blocked or _is_deleted_user(user)` в обеих ручках
(`routers/users.py`).

**Проверки:** тест `test_aud052_deleted_and_blocked_users_return_404` в
`birge-backend/tests/test_audit_fixes.py`.

**Остаток / следующий шаг:** нет.

### AUD-053 — legacy `TelegramBinding` переживает удаление аккаунта

**Статус:** `[x]` закрыто (2026-12-30).

**Что нашли:** поиск `get_telegram_chat_id` поддерживает legacy-строки с
`phone_normalized IS NULL` и старым форматом телефона по последним 9 цифрам,
а удаление аккаунта искало только точные `phone`/`phone_normalized`.

**Влияние:** новый владелец номера мог получить старый `chat_id` и коды входа.

**Исправление:** общий read-only matcher `find_telegram_bindings_by_phone` в
`auth.py` используется и поиском, и удалением аккаунта; удаляются все
подходящие строки по `id`. Миграция `b7d4e9f2a6c1` заполняет
`telegram_bindings.phone_normalized` каноническими цифрами.

**Проверки:** `test_users_me_delete_removes_legacy_telegram_bindings`,
`test_telegram_binding_phone_normalized_backfill_migration`.

**Остаток / следующий шаг:** нет.

### AUD-054 — retention не покрывает `passenger_cancelled` и legacy-отзывы

**Статус:** `[x]` закрыто (2026-12-30).

**Что нашли:** `terminal_statuses` не включал `passenger_cancelled`; отзывы с
`trip_id IS NULL` не удалялись и могли создаваться дальше, хотя у `Review` нет
`created_at` для расчёта возраста.

**Влияние:** чат, координаты и отзывы хранились дольше заявленных окон.

**Исправление:** `TERMINAL_TRIP_STATUSES` включает `passenger_cancelled`;
retention удаляет legacy-отзывы без поездки тем же пакетным путём с
`lock_user_rows` и пересчётом `trust_rating`; `create_review` сохраняет
`trip_id` из завершённой заявки, если клиент его не передал.

**Проверки:** `test_data_retention_clears_passenger_cancelled_and_legacy_reviews`,
`test_review_without_trip_id_derives_completed_trip`,
`test_data_retention_is_opt_in_by_default`.

**Остаток / следующий шаг:** нет.

### AUD-055 — legacy-кеш активной поездки без `storageUserId` принимается для любого аккаунта

**Статус:** `[x]` закрыто (2026-12-30).

**Что нашли:** `loadTrip(expectedUserId)` пропускал проверку владельца, если в
записи отсутствовал `storageUserId`. После смены аккаунта на общем устройстве
legacy-кеш мог отрисоваться до ответа сервера `403/404`.

**Влияние:** чужой активный черновик поездки мог кратко отображаться другому
пользователю на общем устройстве.

**Исправление:** при переданном `expectedUserId` записи без владельца
отклоняются и удаляются; `/trips/:id` показывает поездку только после
серверной гидратации; владелец записывается во все пути `setActiveTrip`.

**Проверки:** `useActiveTrip.test.jsx` (legacy-запись без `storageUserId`),
`useTripActions.test.jsx`, `App.nav.test.jsx`, `npm test` — **53 files / 259 passed**,
`lint`, `typecheck`, `build` — passed.

**Остаток / следующий шаг:** нет.

### AUD-056 — ошибки 413/400/500 теряли security headers и `X-Request-ID`

**Статус:** `[x]` закрыто (2026-12-30).

**Что нашли:** `BodySizeLimitMiddleware` стоял снаружи цепочки
`security_headers_middleware`/`request_id_middleware`, а необработанные
исключения возвращались через `ServerErrorMiddleware` без этих заголовков.

**Влияние:** ответы 400/413/500 уходили без `X-Request-ID`, CSP, `nosniff` и
других базовых защитных заголовков, что усложняло диагностику и снижало
защиту браузера на ошибочных ответах.

**Исправление:** `BodySizeLimitMiddleware` добавлен до HTTP-middleware
(внутрь цепочки request-id/security); общий helper `_apply_security_headers`
применяется и в обработчике необработанных исключений, который также
выставляет `X-Request-ID`.

**Проверки:** `test_sprint10_body_size_limit_middleware`,
`test_sprint10_unhandled_error_keeps_security_headers_and_request_id`,
`test_logging.py`, `test_security_headers_and_current_cors_origin`; backend
**390 passed, 18 skipped**, `ruff` clean.

**Остаток / следующий шаг:** нет.

### AUD-057 — ответы 500 теряли CORS-заголовки

**Статус:** `[x]` закрыто (2026-12-30).

**Что нашли:** `unhandled_exception_handler` формирует 500 вне
`CORSMiddleware`, поэтому при разрешённом `Origin` ответ не содержал
`Access-Control-Allow-Origin` и браузер показывал CORS-ошибку вместо 500.

**Влияние:** фронтенд не получал статус и тело 500 и не мог корректно
обработать ошибку.

**Исправление:** `_apply_cors_headers` повторяет правила `CORSMiddleware`
(`ALLOWED_ORIGINS`, `ALLOWED_ORIGIN_REGEX`, credentials, expose headers и
`Vary: Origin`) и вызывается в обработчике 500; список expose-заголовков
вынесен в общую константу.

**Проверки:** `test_sprint10_unhandled_error_keeps_cors_headers` (разрешённый,
запрещённый и отсутствующий `Origin`, regex и wildcard — совпадение с реальным
`CORSMiddleware`); `ruff` clean, backend **391 passed, 18 skipped**.

**Остаток / следующий шаг:** нет.

### AUD-058 — retention не коммитит очистку фото удалённых аккаунтов

**Статус:** `[x]` закрыто (2027-01-01).

**Что нашли:** в `apply_data_retention` (`trip_maintenance.py`) массовый
`UPDATE users SET photo=NULL, car_photo=NULL` для `phone LIKE 'deleted_%'`
выполняется без `db.commit()`. Коммитят только последующие циклы
geo/funnel/audit; если все три батча пусты (типично после первого прогона),
сессия закрывается с откатом, очистка теряется, а
`stats["cleared_account_photos"]` уже содержит число обновлённых строк.

**Влияние:** URL фото профиля и автомобиля удалённого аккаунта (ImgBB)
остаются в БД, хотя политика §5 обещает очистку фото сразу после удаления
аккаунта; статистика retention врёт.

**Исправление:** добавлен `db.commit()` сразу после update фото.

**Проверки:** `test_audit058_retention_commits_photo_clear_without_other_work`
(retention в отдельной сессии как в production, пустые батчи geo/funnel/audit,
повторное чтение из новой сессии); `ruff check .` clean; новые и связанные
тесты passed.

**Остаток / следующий шаг:** нет.

### AUD-059 — отмена ожидающего `_singleflight` удаляет ключ до конца задачи

**Статус:** `[x]` закрыто (2027-01-01).

**Что нашли:** `_singleflight` (`geo.py`) вешает `inflight.pop(key)` в
`finally` корутины-инициатора. При отмене инициатора (`CancelledError`)
`asyncio.shield` отменяет только ожидание, фоновая задача продолжает
внешний HTTP-запрос, но ключ уже удалён из `inflight`. Следующий запрос с
тем же ключом создаёт параллельную задачу и второй запрос к провайдеру.
Если фоновую задачу никто не ждёт и она падает, возможно предупреждение
`Task exception was never retrieved`.

**Влияние:** дублирование вызовов OSRM/Photon/Nominatim и расход их
рейт-лимитов при отмене запроса; шум в логах.

**Исправление:** ключ удаляется в done-callback задачи, а не в `finally`
ожидающего; callback также забирает исключение осиротевшей задачи.

**Проверки:** `test_audit059_geo_singleflight_survives_creator_cancellation`
(отмена первого ожидающего, второй вызов ждёт ту же задачу → фабрика вызвана
один раз, ключ удаляется после завершения; падающая задача передаёт ошибку
следующему ожидающему и тоже очищает ключ); `ruff check .` clean.

**Остаток / следующий шаг:** нет.

### AUD-060 — Telegram-бот верифицирует заблокированный аккаунт

**Статус:** `[x]` закрыто (2027-01-01).

**Что нашли:** `_process_phone_binding_sync` (`routers/bot.py`) ставит
`user.is_verified = True` при привязке телефона через Telegram-контакт без
проверки `is_blocked`; обработчик контакта (`telegram_webhook`) отвечает
такому пользователю «Аккаунт успешно верифицирован (бейдж ✅ активен)» и
пытается отправить login-link (тот отклоняется проверкой в
`_send_login_link`). В приложении `verify_user` и подтверждение привязки
телефона для заблокированных возвращают 401/403, а вход по challenge
отклоняет `_ensure_active_user` (403).

**Влияние:** заблокированный аккаунт получает `is_verified=True` и
вводящее в заблуждение сообщение об успехе; после разблокировки галочка
верификации остаётся без проверки в приложении.

**Исправление:** `_process_phone_binding_sync` не меняет `is_verified` у
`is_blocked` (включая retry-ветку) и не верифицирует challenge; обработчик
контакта отвечает «⛔ Доступ к этому аккаунту временно ограничен.» и не
показывает профиль и ссылку входа. То же ограничение добавлено для
`/start auth_`, callback `auth_ok:` и `/status`; `/status` также показывает
фактический `is_verified` вместо всегда «Подтверждена ✅».

**Проверки:** `test_audit060_blocked_user_contact_share_does_not_verify`,
`test_audit060_blocked_user_challenge_and_verified_status`; `ruff check .` clean.

**Остаток / следующий шаг:** нет.

## Журнал изменений реестра

- 2027-01-01 — по итогам полного анализа кода добавлены, а затем закрыты
  AUD-058–AUD-060: `apply_data_retention` коммитит очистку фото удалённых
  аккаунтов; `_singleflight` удаляет ключ после завершения задачи;
  Telegram-бот не верифицирует заблокированный аккаунт и отвечает об
  ограничении. Регрессионные тесты `test_audit058`/`059`/`060`; `ruff` clean,
  новые тесты — 4 passed, связанные тесты API — 11 passed.

- 2026-12-30 — закрыт AUD-057: ответы 500 сохраняют CORS-заголовки для
  разрешённого `Origin`; `ruff` clean, backend **391 passed, 18 skipped**.

- 2026-12-30 — закрыты AUD-053–AUD-056: legacy `TelegramBinding` и миграция
  `b7d4e9f2a6c1`, `passenger_cancelled` и legacy-отзывы в retention,
  legacy-кеш поездки и заголовки ответов 400/413/500; `ruff` clean, backend
  **390 passed, 18 skipped**, frontend **53 files / 259 passed**, `lint`,
  `typecheck`, `build` — passed; Alembic upgrade/check/downgrade/upgrade и
  PostgreSQL-concurrency **18 passed** на временном PostgreSQL.

- 2026-12-22 (Спринты 6–7) — закрыты критические/высокие и средние пункты глубокого
  аудита от 2026-12-22 (коммит `b3d7ee0` и Спринт 7): `backup_upload.py`
  `_complete_stamps`, CAS в `rotate_pii_key.py`, `lock_user_by_version` в
  `/push/device`, раннее закрытие `db` в гео-эндпоинтах, изолированный cooldown в
  `geo.py`/`live_locations.py`, синхронизация `in_progress` в `Trip.jsx`/`App.jsx`,
  StrictMode-фиксы `TripHistory`/`Matches`, честные рейтинги и `sessionEpoch` в
  `useAuth`/logout; в Спринте 7 — JPEG `find` / WebP `declared_size`, privacy
  oracle и partial unique индексы в `POST /reports/`, `compare_digest` на UTF-8
  байтах, `IntegrityError` при кросс-регистрации телефона, locks в OAuth и
  recurring cleanup, aware/naive UTC и `FOR UPDATE` в `trip_maintenance.py`,
  очистка `funnel_events`, retry/timeout в `realtime.py`, семафор Nominatim в
  `pickup_planner.py`, миграция `f1a2b3c4d5e6`, фиксы `chat.js`/`client.js`/
  `Feed.jsx`/`DriverParameters.jsx`/`Matches.jsx`/`Dashboard.jsx`/`Chat.jsx`/
  `AddressInput.jsx`/`Settings.css`/`SafetySheetModal.css`/`vercel.json`,
  синхронизация `terms.html`/`privacy.html`, усиление `db_backup.py` и SHA-пиннинг
  всех GitHub Actions workflows (включая Redis в E2E CI и Telegram-алерты с
  проверкой `ok: true`). Также подтверждены 7 дней подряд зелёных бэкапов
  (2026-12-16…2026-12-22) и первый плановый weekly restore drill 2026-12-20
  (`50608198315` — success).

- 2026-12-18 — закрыты `AUD-051` и `AUD-052`, а также комплекс критических/средних
  исправлений по итогам глубокого аудита (matching/retention/reminders/backups,
  OS/DB locks в OAuth/auth/users/push/bot, rate-limit `/trips/{id}/payment`,
  преждевременное завершение пассажиром в `trips.py`, `sessionEpoch` для FCM,
  CSP `/theme-init.js`, iOS `arm64`, `tripStorage`/`useAuth`/`Trip` для
  терминальных поездок, SSE in-flight/resume, `TripRequestModal`, `sw.js`,
  `RealMap.jsx`). Локально: `ruff` clean, backend `340 passed, 18 skipped`,
  frontend `lint`/`typecheck`/`build`/`cap sync android` clean, `196 passed (36 files)`.

- 2026-12-18 — AUD-047 и AUD-048 закрыты: user-lock добавлен в WS/REST чат,
  пред-чат, отзыв и загрузку фото; добавлены 5 PostgreSQL-тестов гонки с
  удалением в `tests/test_postgres_concurrency.py`. Локально: `ruff` clean,
  backend `330 passed, 18 skipped`, PostgreSQL suite `18 passed` (pgserver);
  коммит `09b10d3`; CI run `50273177366` и Security run `50273177679` — success.

- 2026-12-18 — AUD-049 и AUD-050 закрыты: снимок имени/телефона в
  `send_panic_alert` до закрытия сессии; атомарная проверка phone+global
  бюджетов OTP-фолбэка через `RateLimiter.hit_many` (Redis Lua и memory).
  Тесты в `tests/test_api.py`; `ruff` clean, backend `333 passed, 18 skipped`.

- 2026-12-18 — полный аудит после `3b1cb80`: подтверждённых P0 нет; добавлены
  AUD-047…AUD-052 (гонки записи с удалением/баном, фото, panic/DB, OTP-бюджет,
  права отзывов, видимость удалённых профилей). CI на `3b1cb80` зелёный
  (run `50265992503`); код не менялся.

- 2026-12-16 — AUD-038 закрыт: чувствительные лимиты переведены на
  fail-closed (503) при недоступном Redis без fallback на память процесса;
  обычные лимиты сохранили fail-open. Добавлены тесты strict-режима и
  конечных точек auth, OAuth, bot и привязки телефона. Проверки: ruff чисто,
  backend — 312 passed, 12 skipped (PostgreSQL-тесты без `TEST_POSTGRES_URL`).

- 2026-12-16 — AUD-034 закрыт: dry-run нашёл 2 старых аватара с телефоном
  в URL (`user_id=1`, `user_id=2`); `cleanup_legacy_avatars.py --apply
  --confirm` обновил 2 строки на нейтральный URL, повторный dry-run — 0.
  Бэкап перед записью — `birge-20261216-0915` (restore проверен в CI).
  Временный IP `92.62.77.247/32` убран, allow-list `[]`. AUDIT: 39 закрыто,
  7 частично.

- 2026-12-16 — AUD-030 / AUD-045: `backup.yml` в `origin/main`; добавлены
  Render allow-list шаги (`7a4cc77`) и manifest-артефакт (`82ac551`); заданы
  backup-секреты, `RENDER_API_KEY` и `RENDER_POSTGRES_ID`. Dump run
  `49761756891` (`birge-20261216-0915`, revision `d4a7e1f9b2c3`, 18 таблиц,
  SHA-256 `d07f856d...`) и restore run `49761950340` на чистом GitHub runner
  зелёные; allow-list после job — `[]`. PITR: `AVAILABLE` с
  2026-12-12T23:11:46Z. Escrow-копия парольной фразы из Google Password
  Manager расшифровала `birge-20261216-0915` (SHA-256 совпал); AUD-030 и
  AUD-045 закрыты.

- 2026-12-13 — AUD-030: подготовка к clean-machine drill. SHA-256 дампа
  `birge-20261211-0849` совпал, `gpg --decrypt` прошёл, R2-копия совпала с
  локальной. Drill не выполнен: нет чистого хоста и escrow-доступа;
  `pg_restore` 16.2 не читает дамп 18.7. AUD-045: `backup.yml` ещё не на
  GitHub (7 локальных коммитов не запушены), backup-секретов нет.
  RUNBOOK §5.5.2: пункт про `/ready` с чистого хоста заменён на read-only
  psql-проверки, противоречие с «нет репозитория» убрано.

- 2026-12-13 — AUD-043 закрыт: политика `privacy.html` §5 приведена к
  фактическому поведению при `RETENTION_ENABLED=false`. Профиль удалённого
  аккаунта очищается сразу, чат и написанные отзывы обезличиваются сразу;
  история завершённых поездок и полученные отзывы хранятся без
  автоматического срока.
  `RUNBOOK` §2 синхронизирован.

- 2026-12-12 — AUD-045 частично: добавлены `scripts/db_backup.py`,
  `download`/`remote-latest` в `scripts/backup_upload.py`,
  `.github/workflows/backup.yml` и `tests/test_backup_job.py`. AUD-046 закрыт:
  тихий первый снимок водителя, проверка поколения и offset в polling
  `Matches`, сохранение SSE-заявки при первом снимке и точный счётчик.
  Проверки: backend — 9 passed (7 новых + 2 AUD-030), ruff чисто, workflow
  YAML разобран; frontend — 176 passed / 36 файлов, lint/typecheck/build — exit 0.
  Сквозной прогон на PostgreSQL 18.7 и S3-эмуляторе прошёл и выявил два
  дефекта: `PG_BIN` на Windows и `--output-dir` при upload; оба исправлены.
  Коммиты `7d28d7b`, `649e114`, `d8c0b98`.

- 2026-12-13 — AUD-031: data retention расширен на отзывы и внешние фото.
  `RETENTION_REVIEW_DAYS` (365) удаляет отзывы завершённых/отменённых
  поездок и пересчитывает `trust_rating`; `photo`/`car_photo` очищаются у
  обезличенных аккаунтов (`deleted_*`). Добавлены тесты на окна, opt-in и
  очистку фото. Проверки: retention-тесты — 4 passed, ruff чисто. Ссылка на
  фото очищается; копия на ImgBB не удаляется, потому что приложение не
  хранит delete-token провайдера.

- 2026-12-11 — AUD-042 закрыт: `/trips/matches` получил SQL-bbox с запасом
  2,5 км, фильтр по дате до cap и `limit`/`offset` (default 100, максимум 500).
  Полная страница 500 дала p95 271,47 ms, выше цели; default 100 на тех же
  500 кандидатах дал p95 146,47 ms (повтор — 150,24 ms). Клиент Matches
  листает страницы по 100.
  Добавлен `scripts/benchmark_matches_p95.py`, регрессионные тесты prefilter,
  pagination и default limit. AUD-042 tests прошли на PostgreSQL. Осталось
  открыто 1: AUD-045.

- 2026-12-11 — production-состояние после paid Postgres: добавлены
  AUD-034…AUD-045. Исправлены PII в URL аватара, state-machine будущих
  поездок, сверка дат заявок, прошедшие даты, circuit breaker rate limit,
  индексный поиск телефона, CORS safe fallback, DNS-проверка push endpoint
  и обезличивание чата/автора отзывов при удалении аккаунта. AUD-042 и
  AUD-045 оставлены открытыми; AUD-034, AUD-038 и AUD-043 частичные. Проверки:
  focused audit tests 14 passed, backend — 254 passed, 12 skipped,
  PostgreSQL concurrency — 12 passed, frontend lint/typecheck/tests/build —
  exit 0.

- 2026-12-05 — аудит от `AUD-030` и далее + adversarial code review (`code-review`):
  восстановлен `docs/AUDIT.md` (из `.txt`), сверен живой Render (`dep-dc8rogojo6nc73fgqmog`,
  `ae9f226`) и Mobile CI `47181554255` (Android + iOS `success`); по `AUD-030` добавлена
  двухключевая ротация `PII_ENCRYPTION_FALLBACK_KEYS` + `scripts/rotate_pii_key.py` +
  тесты `backup_upload.py` (выявлен отказ Yandex Disk `403 DiskUnsupportedUserAccountTypeError`);
  по `AUD-031`/`033` добавлены `slo.py` + `GET /admin/slo` + RUNBOOK §12, `worker.py`,
  W3C Web Push (VAPID RFC 8291/8292, миграция `b8d4f0a2c7e1`) с non-blocking async dispatch
  и non-hanging `getRegistration()` при logout, а также `BirgeSecureStorage` (Android Keystore
  AES/GCM) с сериализованной очередью и авто-миграцией из `localStorage`. Проверки:
  `ruff` чисто, `pytest` **215 passed, 12 skipped**, `alembic check` (`b8d4f0a2c7e1`),
  OpenAPI **66 paths / 74 ops**, `eslint`/`tsc` чисто, `vitest` **31 файл / 119 passed**,
  `mobile:prepare` + `build`, Playwright E2E **10 passed**, `npm@10.9.9 ci --dry-run` ok.

- 2026-12-04 — AUD-030 частично: ключи вынесены из `.backups` в
  `$HOME/birge-keys`, passphrase проверена расшифровкой дампа, в CI добавлен
  запрет tracked `*.key/*.pem/*.p12/*.pfx/*.dump`, RUNBOOK §5.5 описывает
  custody, escrow и restore drill. AUD-031: строка CI PG18 переведена в `[x]`
  по зелёному run `47181554026` (Backend + Browser E2E). HANDOFF синхронизирован
  с HEAD `0ee8211`, revision `f3a9d2e8c1b0`, 208/12 и OpenAPI 63/70.

- 2026-12-04 — добавлены и закрыты в коде `AUD-032` и `AUD-033` (включая
  миграцию `f3a9d2e8c1b0`): закрыты TOCTOU OTP, дыры state-machine, рекуррентное
  автозавершение, WS/SSE Lua-лимитеры и participant-проверки, N+1, индексы FK,
  самоотзыв водителя, поллинг `Matches`/SSE/visibility, lazy-разбиение экранов и
  Capacitor Back/safe-area/SW. Проверки: `pytest` **208 passed, 12 skipped**,
  `ruff`/`alembic`/`eslint`/`tsc`, `vitest` **114 passed**, `e2e` **10 passed**,
  `gitleaks` (`114 commits`) — чисто.

- 2026-12-03 — AUD-031: retention переведён в opt-in (`RETENTION_ENABLED`,
  по умолчанию выключен): без явного флага job не стартует, не берёт lease
  и не удаляет данные. Исправлена роль в напоминании пассажирской поездки
  (`Trip.role` вместо жёсткого «Водитель»). Проверки: backend **203 passed,
  12 skipped**, focused reminder/retention/lease **11 passed**, ruff passed.

- 2026-12-03 — AUD-031: ревью доставки напоминаний и data retention.
  Отправка останавливается при потере claim, чтобы не дублировать
  получателей нового владельца; partial-failure тест переведён на
  production-путь. Добавлены `apply_data_retention`/`retention_loop`: чат
  старше 90 дней и координаты старше 30 дней для completed/cancelled,
  суточный Redis-lease. Проверки: backend **201 passed, 12 skipped**,
  focused reminder/retention/lease **9 passed**, ruff passed.

- 2026-12-03 — AUD-031: частичный сбой reminder больше не дублирует уже
  доставленные сообщения. Добавлены `Trip.reminder_delivered_to` и
  `_record_reminder_delivery` под claim token; `_collect_due_reminders`
  отдаёт только неотправленных получателей, `_settle_reminder_claim`
  очищает список при полной доставке. Миграция `c9e3b7f1a2d4`,
  regression-тест на неполную доставку. Проверки: backend **198 passed,
  12 skipped**, focused maintenance **6 passed**, ruff passed, Alembic
  `upgrade head`/`check` на SQLite и PostgreSQL passed.

- 2026-12-03 — AUD-031: свежее ревью Vercel guard/Chat/E2E и maintenance.
  Guard и Chat/E2E подтверждены без новых блокирующих дефектов. Reminder
  переведён на DB claim с TTL 15m и settle после доставки, cleanup — на
  Redis-lease 900s с fail-closed; добавлена миграция `a4c8e1f7b2d9` и тесты
  claim/retry/lease. Проверки: backend **197 passed, 12 skipped**, targeted
  maintenance **5 passed**, ruff passed, frontend targeted **4 passed**,
  Alembic `upgrade head`/`check` на SQLite и PostgreSQL passed.

- 2026-12-03 — AUD-031: завершено свежее ревью lint/typecheck-правок;
  возвращён явный `sendDefaultPii: false`, стабилизирован no-op callback в
  `RealMap`. Playwright E2E переведён на внешний PostgreSQL через
  `E2E_DATABASE_URL`; CI job использует `postgres:18-alpine`, локальный
  fallback остаётся `pgserver` 16. Добавлены тесты выбора/валидации URL.
  Проверки: backend **192 passed, 12 skipped**, ruff passed, frontend
  **109 passed** (добавлен regression-тест `Chat`), lint/typecheck passed,
  локальный E2E **10 passed**, build passed.

- 2026-11-30 — создан реестр AUD-001…AUD-011 по итогам предыдущего аудита.
- 2026-11-30 — сверка с `.agents/MEMORY.md`, HANDOFF, ROADMAP, CHAT_HISTORY,
  MIGRATIONS и историей `main`: добавлены AUD-012…AUD-017; уточнены
  AUD-003, AUD-005 и AUD-010.
- 2026-11-30 — AUD-007 закрыт: user-локи до снимка, повторная валидация
  поездок после блокировок и два PostgreSQL-сценария «новая заявка после
  снимка».
- 2026-11-30 — повторное ревью AUD-007: убраны fallback-запросы к поездкам
  после блокировок, добавлен третий PostgreSQL-сценарий (удаление поисковой
  поездки), итого **8 passed**.
- 2026-12-01 — AUD-008 переведён в `[~]`: добавлен mixed-soak на 8 потоков
  (accept/cancel/delete/новые заявки, удаление аккаунта с принятой бронью)
  с проверкой отсутствия deadlock’ов и `seats_taken`; ephemeral PostgreSQL —
  **9 passed**, три прогона.
- 2026-12-01 — AUD-008: добавлен измерительный harness
  `scripts/load_soak_postgres.py` (p50/p95/p99, пики соединений PostgreSQL и
  пула, без порогов); два прогона по 6s — overall p95 221.6/261.4ms,
  0 deadlock’ов.
- 2026-12-01 — ревью harness: сэмплер переведён на постоянное соединение в
  AUTOCOMMIT (иначе `pg_stat_activity` не видел backends, открытые после
  старта его транзакции, и пик соединений занижался до 1); убраны дублирующие
  seat-проверки; p95 переснят — 127.9/122.7ms.
- 2026-12-01 — ревью harness по свежему взгляду: бакеты считают операцию
  по времени старта, бакеты без операций остаются в отчёте с пустыми
  процентилями, оконные сбросы бюджета заменены скользящими (фиксированный
  сброс мог дать всплеск 429 на границе окна), простой воркеров теперь
  0.1 s вместо 0.01 s у водителя, дублирование пиков в сэмплере убрано;
  `ruff` passed, прогоны 20 s с пейсингом (765 операций) и 90 s без
  пейсинга (751 операция, 69 доменных отказов send из-за мест, пустой бакет
  сохранён) — 0 ошибок и deadlock’ов.
- 2026-12-01 — AUD-008 закрыт: тесты recycle (`pool_recycle=1`) и
  восстановления после убитого backend (`pool_pre_ping`) — ephemeral
  PostgreSQL **11 passed**; добавлена ночная job
  `.github/workflows/load-soak.yml` (900 s, PostgreSQL 16 service container,
  JSON артефактом), её первый прогон — после push (AUD-009).
- 2026-12-01 — AUD-009 закрыт: после push run `46674965236` (`546d041`)
  зелёный — backend с 11 PostgreSQL-тестами, frontend audit/tests/build,
  Browser E2E; ночной load-soak `46673373573` — успех (7584 операции,
  p95 11.9ms, 0 ошибок). По пути закрыт critical `cross-spawn` (7.1.2) и
  восстановлен lockfile, из которого npm 11.6.2 вырезал optional-peer
  записи `@emnapi/*`.
- 2026-12-01 — UX/CI полировка и план по AUD-010/AUD-017: в `Trip.jsx` кнопка
  копирования реквизитов скрывается при пустых `payment_details` и
  показывает `payment.not_specified` после загрузки (+2 теста в `Trip.test.jsx`);
  обновлён комментарий в `birge-backend/.env.example`; в `mobile-build.yml`
  добавлены `concurrency` и `timeout-minutes` (после отмены `macos-latest`
  job `142752329348` из-за очереди раннеров); в `AUD-010` зафиксирован
  чек-лист перехода на платную версию Render, в `AUD-017` — архитектура
  fallback-входа (`CodeDeliveryProvider` + Passkey/anti-SMS-pumping).
- 2026-12-01 — AUD-017 Уровень 2 + AUD-018: реализован резервный вход по
  паролю (`f7b3c9e1d2a4`, PBKDF2-HMAC-SHA256, `POST /auth/login-password`,
  `/auth/password`, `/auth/password/remove`, UI в `PhoneStep.jsx`/`Settings.jsx`)
  и каркас `auth_delivery.py` (`CodeDeliveryProvider`); закрыты WS event-loop
  blocking (`chat.py`), DB pinning в `reminder_loop` + `lock_trip_rows` в
  `cleanup_stale_trips`, async rate-limit в `bot.py` и сквозная проверка
  `is_blocked` по auth/SSE/WS/поиску/ленте/inquiries.
- 2026-12-01 — AUD-019: `SSEStreamLimiter` переведён на Redis с multiprocess-тестом,
  добавлен atomic claim для `reminder_loop` и Redis lease для `stale_cleanup_loop`,
  сортировка `find_matches` исправлена на `date.asc().nulls_last()` (`limit(500)`),
  а `block_target=True` в `admin.py` каскадно отменяет открытые поездки/брони.
- 2026-12-01 — AUD-020: профиль перенесён в доступную боковую панель
  (`ProfileDrawer`), «Активные поездки» выделены в нижнюю вкладку `/feed` с
  фильтром по датам и добавлением своей поездки, а `/scheduled` переделан в
  объединённый хаб «Мои поездки» (`LIVE` сейчас + `По плану`) с мобильной
  полировкой и проверкой Vitest (93) + E2E (9).

- 2026-12-02 — добавлены AUD-021…AUD-025 по запросу пользователя: договорная
  цена и число людей у пассажира, вход через Google/Apple, редизайн экрана
  поездки, разбор бага вкладок и прямой линии на карте у попутчика.

- 2026-12-02 — AUD-021 закрыт: «договорная» выводится в Matches, Feed и
  Trip, seats и цена уходят в API; в хабе «Мои поездки» цена не нужна.

- 2026-12-02 — AUD-022: повторная живая проверка логин → Settings; один
  `initialize()`, разные обработчики для входа и привязки, без GIS-предупреждений;
  Settings не монтирует кнопки привязки до ответа `/oauth/linked`.

- 2026-12-02 — AUD-022: визуальная проверка Settings на 390 px; исправлены
  отсутствие возврата к номеру в шаге с кодом, неотличимое сообщение об
  отправке и повторный `google.accounts.id.initialize()` при каждом монтаже
  OAuthButtons (вынесен в singleton).

- 2026-12-02 — AUD-022: добавлена привязка телефона к OAuth-аккаунту из
  Settings (`/users/me/phone/send-code`, `/verify`) с проверкой занятости
  номера до отправки SMS, 5 тестами и Vitest-тестом блока «Связанные аккаунты».

- 2026-12-02 — AUD-022: ревью OAuth-кода свежим взглядом; исправлены
  блокирующий `hit_sync` в async-ручке, привязка идентичности заблокированному
  аккаунту, второй аккаунт того же провайдера, 401 вместо 503 при недоступном
  JWKS и лишние кнопки уже привязанных провайдеров в Settings. Тестов 20.

- 2026-12-02 — AUD-022: проверено, что OAuth-аккаунт без телефона создаёт
  поездку, бронирует место (с принятием водителем) и пишет в чат через REST и
  WS; телефон в этих путях не обязателен, поэтому экран добавления номера не
  добавлялся. Зафиксировано ограничение: без телефона не работают только
  Telegram-уведомления.

- 2026-12-02 — AUD-022: отвязка Google/Apple теперь очищает `users.email`,
  если он пришёл от этого провайдера, — иначе следующий вход тем же
  провайдером молча привязывал аккаунт обратно. Добавлен тест на это поведение.

- 2026-12-02 — AUD-022 углублён после ревью: проверка JWKS уведена в
  `asyncio.to_thread` (раньше блокировала event loop), идентичности вынесены в
  `oauth_identities`, добавлена привязка к существующему аккаунту по
  подтверждённому email и по активной сессии, эндпоинты `/link`, `/unlink`,
  `/linked` и блок «Связанные аккаунты» в Settings. Тестов стало 15, включая
  проверку потока и реального верификатора на локально подписанном токене.

- 2026-12-02 — AUD-022: закрыты frontend-замечания ревью — повторная загрузка
  GIS/Apple после сбоя, ошибка `/oauth/linked` с retry, защита от двойной
  отвязки и зависимость эффекта от `currentUser.id`; 98 frontend-тестов и
  production build проходят.

- 2026-12-03 — AUD-031: завершён frontend lint/typecheck — устранены все 12
  ESLint-предупреждений, `npm run lint` работает с `--max-warnings 0`; добавлен
  `tsconfig.json` с `allowJs`/`checkJs` и `npm run typecheck` (`tsc --noEmit`),
  шаги Lint/Typecheck в CI. Для этого добавлены JSDoc-типы props/событий,
  декларации `window.Capacitor`, OAuth и WebGL-флагов, исправлены Date-
  арифметика и типы API-клиента. Typecheck покрывает app-код `src` (без тестов
  и `src/sw.js`). Проверки: lint **0 errors, 0 warnings**, typecheck passed,
  frontend **108 passed**, build passed.

- 2026-12-03 — AUD-031: WS Lua при отказе теперь откатывает оба счётчика и
  удаляет ключи, дошедшие до нуля; добавлен тест, что отклонённое соединение
  не оставляет слот и после release слот можно занять снова. Начат frontend
  lint: flat ESLint config, `npm run lint` и шаг CI; 0 errors, 12 warnings,
  typecheck/Prettier пока не добавлены. Проверки: backend **186 passed,
  12 skipped**, Redis **6 passed**, frontend **108 passed**, build passed.

- 2026-12-03 — AUD-031: WS-лимиты сделаны общими через Redis (два счётчика
  в одном Lua, lease 60s; ws-ticket уже был общим), добавлен межпроцессный
  тест; закрыт pagination: cursor `before_id` для сообщений, limit/offset для
  входящих и `/users/me/trips`, кнопки загрузки старых сообщений/истории.
  По ревью `PATCH /trips/{id}/status` теперь закрывает pending-заявки, а
  `/trip-requests/incoming/` фильтрует неполные поездки до limit/offset.
  Проверки: backend **185 passed, 12 skipped**, PG **12 passed**, Redis
  multiprocess **5 passed**, frontend **108 passed**, build passed; OpenAPI и
  типы перегенерированы.

- 2026-12-03 — AUD-031: закрыты лимиты WS, атомарный Redis limiter,
  unique `SmsCode.phone`, clipboard error-state и расхождение Node-версии.
  PostgreSQL concurrency — **12 passed** (добавлен конкурентный SmsCode-тест);
  миграции SQLite/PostgreSQL — `upgrade head` + `check` passed; полный backend —
  **180 passed, 12 skipped**, frontend — **108 passed**. CI/load-soak переведены
  на `postgres:18-alpine` (проверка — следующий run после push).

- 2026-12-03 — добавлены AUD-027…AUD-031 по итогам повторного аудита:
  OAuth revocation закрыт, маскировка адресов закрыта, destructive delete
  переведён на soft delete, ключи рядом с backup-дампами заблокированы
  внешним key management, P1-находки сведены в AUD-031.

- 2026-12-02 — закрытие находок полного аудита (кроме AUD-010/AUD-017 Ур. 1):
  починен проброс `price_negotiable`/`seats` в `api/trips.js`, доработан
  многоместный расчёт и ролевой дефолт мест (`passenger=1`, `driver=3`) на
  бэкенде, усилены OAuth/привязка телефона (`503` в prod при отказе доставки,
  блок пароля без телефона, скрытие web OAuth popup в Capacitor, экспорт
  провайдеров), добавлены `.gitleaksignore` (`AUD-026`) и кэш Gradle в
  `mobile-build.yml`.

## Шаблон новой записи

```md
### AUD-XXX — короткое название

**Статус:** `[ ]` открыто / `[~]` частично / `[x]` закрыто.

**Что нашли:** ...

**Влияние:** ...

**Исправление:** ...

**Проверки:** ...

**Коммиты:** ...

**Остаток / следующий шаг:** ...
```
