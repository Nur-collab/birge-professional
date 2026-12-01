# Birge — живой реестр аудита

Обновлено: **2026-12-01**.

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

Итого: **20 находок**; 17 закрыто, 3 частично (`AUD-010`, `AUD-016`, `AUD-017`).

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

## Журнал изменений реестра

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
