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
| AUD-008 | Нагрузка | medium | `[~]` | Mixed-soak, замеры p95 и насыщение пула; порогов by design нет |
| AUD-009 | CI / проверка | medium | `[?]` | Локальный PostgreSQL-прогон зелёный; GitHub Actions не проверен |
| AUD-010 | Эксплуатация | high | `[~]` | Staging, платный PostgreSQL, свежий backup и restore drill |
| AUD-011 | Обычный suite | medium | `[x]` | SQLite не проверяет row locks; добавлен отдельный PostgreSQL-модуль |
| AUD-012 | Auth / сессии / proxy | critical | `[x]` | Access token в URL, replay refresh, доверие proxy/IP, публичные профили |
| AUD-013 | Приватность / данные | high | `[x]` | PII/OTP, экспорт/удаление, EXIF и participant-only профили |
| AUD-014 | Production baseline | high | `[x]` | Constraints, shared limits/PubSub, probes/logs, supply chain |
| AUD-015 | Frontend / mobile | medium | `[x]` | Async search, seats/review, карты, a11y/i18n, WebView-баги |
| AUD-016 | Cold start / доступность | medium | `[~]` | Render cold start смягчён, но free instance всё ещё засыпает |
| AUD-017 | Вход без Telegram | medium | `[ ]` | Нет fallback-входа для пользователей без Telegram |

Итого: **17 находок**; 12 закрыто, 3 частично, 1 открыто, 1 требует проверки.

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

**Остаток:** проверить Sentry alert rules и фактический GitHub run — AUD-009;
staging и backup — AUD-010.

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

**Статус:** `[~]` частично.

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

**Проверки:** ephemeral PostgreSQL — **9 passed** (8 старых + soak), три
прогона подряд: 12.44s, 12.17s, 12.51s; soak добавляет ~2–3s. `ruff check`
— passed; обычный suite — 135 passed, 9 skipped.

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

Оговорки: harness вызывает роутеры в процессе, без HTTP/uvicorn, поэтому
числа — «эндпоинт + БД», а не latency пользователя; пики соединений — сэмпл
раз в 50ms; состав операций между прогонами разный (accept зависит от
наличия pending-заявок), а операции неравноценны, поэтому число операций за
30s — не чистый throughput, а лишь грубая мера полезной работы.
Разброс p95 между прогонами на одном уровне достигает ~1.8× (361 vs 665ms
при 34 воркерах). Поэтому порогов латентности нет и в CI эксперимент не
входит: это наблюдение, а не гейт.

**Коммиты:** `941eb97`, `5ef9f1b`, `88ea4a7`, `ad223c0`, `79e8ebb`.

**Остаток:** поведение на потолке пула описано выше, порогов by design нет;
остаются длительный прогон за пределы `pool_recycle=300s` и окна лимита
600s, проверка восстановления после убитых соединений и ночная job на
отдельной БД.

### AUD-009 — CI-прогон не подтверждён на GitHub

**Статус:** `[?]`.

Локальный PostgreSQL-прогон зелёный, YAML парсится, шаг добавлен. Нужно
посмотреть фактический GitHub Actions run после push: service container,
установка `psycopg2`, шаг concurrency-тестов и последующие миграции.

### AUD-010 — эксплуатационные долги

**Статус:** `[~]` частично.

- платный PostgreSQL `0.1c-256mb` до **2026-12-14**;
- staging с отдельными БД/Redis/секретами;
- свежий backup и полный restore drill для последнего артефакта;
- внешняя private-копия backup и процедура escrow ключа;
- проверка актуальности Render/Vercel production-конфигурации.

**Что уже сделано:** encrypted dump от 2026-11-28 (revision
`c2d5e8f1a3b4`, 14 таблиц) расшифрован, `cmp` и `pg_restore --list` прошли;
restore drill от 2026-11-27 на PostgreSQL 18.6 завершился успешно — `alembic
current`/`check` и counts совпали. 2026-11-27 также ротированы credentials
PostgreSQL, `/ready` после deploy вернул 200.

**Остаток:** для артефакта 2026-11-28 полный restore drill ещё не запускался;
внешняя копия `.gpg`/`.sha256`/manifest не загружена; после in-place upgrade
на paid-план повторить restore в отдельную временную базу и проверить PITR.
Staging и production-конфигурация Render/Vercel остаются открытыми.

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

**Статус:** `[ ]` открыто.

**Что было/осталось:** вход построен вокруг Telegram; пользователь без
Telegram не может войти. Это не ошибка текущей auth-модели, а продуктовый
риск охвата и доступности.

**Что нужно:** решить, нужен ли SMS/email/пароль-fallback; при добавлении —
уникальность аккаунта, rate limit, защита от перебора, приватность и
сценарий merge/восстановления. Не добавлять провайдера без отдельного
решения по продукту и безопасности.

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
