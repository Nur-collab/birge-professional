# Birge Professional — Agent Memory

> Scope: `C:\Users\User\.gemini\antigravity\scratch\birge-professional` only.
> Never modify `../birge`, `../birge-backend`, or `../.agents/MEMORY.md` (Antigravity memory).

## 1. Stack & Core Commands

- Backend: Python 3.12+ (CI 3.12; verified locally on 3.12.10), FastAPI, SQLAlchemy 2, Alembic, Redis 8.1.0, PyJWT 2.15.1, cryptography 50.0.2, Sentry SDK 2.75.0; SQLite local/tests; PostgreSQL production.
- Frontend: React 18, React Router 7.18.5, Vite 8.3.8, Vitest 5.1.1, jsdom 31.0.1, PWA, @sentry/react 11.12.0 (lazy), openapi-typescript 7.13.0 (dev), Playwright 1.65.1 (dev); Node 22+ (CI Node 22).
- Layout: `birge-backend/`, `birge/`, `docs/`, `.github/workflows/ci.yml`, `docs/RUNBOOK.md`.
- Backend checks:
  - `cd birge-backend`
  - `./venv/Scripts/ruff.exe check .`
  - `./venv/Scripts/python.exe -m pytest -q`
- Frontend checks:
  - `cd birge`
  - `npm test`
  - `npm run build`
  - `npm run e2e` (Playwright; starts ephemeral PostgreSQL 16.2 locally, runs Alembic, seeds a user and starts the Vite app; CI supplies PostgreSQL 18 via `E2E_DATABASE_URL`)
- API smoke: `GET /health` -> 200; `GET /ready` -> 200; production `/openapi.json` synced via `export_openapi.py`.
- Git: branch `main`, remote `origin` (`Nur-collab/birge-professional`); HEAD includes P1 hardening, Sentry, Telegram-first auth, mobile scroll polish, and post-audit fixes.
  - CI: Python 3.12 + ruff/pytest/pip-audit + fresh-SQLite `alembic upgrade head`/`alembic check` + PostgreSQL 18 migration check + OpenAPI snapshot drift check; Browser E2E job (Playwright Chromium against a `postgres:18-alpine` service via `E2E_DATABASE_URL` and `E2E_ALLOW_EXTERNAL_DATABASE=1`; local fallback is ephemeral PostgreSQL 16.2); frontend Node 22 + `npm ci`/npm audit --omit=dev/lint/typecheck/test/build + generated-types drift check; Redis service `redis:7-alpine`, tests receive `TEST_REDIS_URL`; scheduled Security workflow runs pip-audit + gitleaks.

## 2. Current Metrics (2026-12-11)

- Backend tests: verified locally with `./venv/Scripts/python.exe -m pytest -q` — **265 passed, 12 skipped** (PG concurrency tests skipped locally without `TEST_POSTGRES_URL`) + `ruff check .` clean.
- Frontend tests: Vitest (`npm test`, **34 files / 155 passed**), ESLint (`npm run lint`, 0 errors/0 warnings), `npm run typecheck`, `npm run build` (`index-*.js` 293.74 kB, PWA precache 774.32 KiB).
- Security CI: `.gitleaksignore` resolves 5 false-positives in commit `5e42447`; `.github/workflows/security.yml` adds `Reject tracked key material` (`*.key/*.pem/*.p12/*.pfx/*.dump`); `mobile-build.yml` caches Gradle with `gradle/actions/setup-gradle@v4` (run `47181554255` Android & iOS both `success`).
- OpenAPI: regenerated `birge/openapi.json` and `birge/src/types/api.d.ts` (**66 paths / 74 ops**, zero drift).
- Audit register (`docs/AUDIT.md`): **33 entries** — 26 `[x]`, 7 `[~]` (`AUD-010`, `AUD-016`, `AUD-017`, `AUD-022`, `AUD-030`, `AUD-031`, `AUD-033`), 0 `[!]`.
- AUD-030/031 continuation (2026-12-06): Dual-key `PII_ENCRYPTION_FALLBACK_KEYS` + `scripts/rotate_pii_key.py`; rolling SLO `slo.py` + `GET /admin/slo` + RUNBOOK §12; standalone `worker.py`; Web Push VAPID RFC 8291/8292 (`push_service.py`, `routers/push.py`, `b8d4f0a2c7e1`, `utils/push.js`); Android Keystore `BirgeSecureStorage` (`SecureStoragePlugin.java`). Live verified (2026-12-06): Render `dep-dca591brjlhs738rng8g` (`b7416f8`) live, `/push/vapid-public-key` enabled=true, `/auth/oauth/google` active (401 on dummy token), Vercel live bundle has `GOOGLE_CLIENT_ID`, Cloudflare R2 off-site backup (`s3://birge-backups/birge/backups/birge-20261128-0646.dump.gpg`) SHA-256 verified, `vite.config.js` auto-wires `VERCEL_GIT_COMMIT_SHA` to `VITE_SENTRY_RELEASE` & sourcemaps.

## 3. Active Work State

- Current goal: Keep `birge-postgres` ready for in-place paid upgrade (`0.1c-256mb`, $6/mo; Neon migration cancelled) before 2026-12-14, then pick remaining P2 product features (funnel analytics, corridor/ETA, moderation/reports).
- Maintenance hardening 2026-12-03: reminders use a DB claim (`reminder_claimed_at`, TTL 15m) and settle only after delivery; successful recipients are recorded in `Trip.reminder_delivered_to` so a partial-failure retry only notifies the rest, and sending stops if the claim is lost. Cleanup/startup use a 900s Redis lease and fail closed on Redis errors. `retention_loop` deletes chat >90 days and clears coordinates >30 days for terminal trips under a 23h Redis lease; retention is opt-in via `RETENTION_ENABLED` (default off). Still web-process loops, not a durable worker queue.
- Audit register: `docs/AUDIT.md` — keep `AUD-xxx` statuses, commits, tests and residual risks current; add new findings there instead of deleting history.
- Working tree: Milestones A, B, and C complete + auth cold-start prewarm/retry (`a6b9e55`) + MapLibre GL & OpenFreeMap light/dark vector maps (`tiles.openfreemap.org`, isolated GPS marker, no CSS blur/invert lag). Ready for Capacitor mobile packaging.
- P1 done: shared Redis rate limiting for auth and write endpoints; Redis Pub/Sub for SSE and WS chat; CHECK constraints and partial unique index; audit log; `/ready`; `X-Request-ID`; JSON logs with request id; optional Sentry backend/frontend; manual Render setup + backup/restore runbook; Dependabot/pip-audit/gitleaks/Redis compose.
- P1 hardening 2026-11-15: `User.token_version` + `/auth/logout` revoke all sessions; token version checked in HTTP, SSE and WS; SSE uses a short-lived stream-bound ticket; escaped map balloon HTML; security headers on Vercel/API; current production CORS fallback; safe API URL; local startup no longer registers a production Telegram webhook without `RENDER_EXTERNAL_URL`.
- Migration/E2E 2026-11-15: CI runs Alembic on `postgres:18` (switched from 16 on 2026-12-03; first 18 run is pending); Playwright browser E2E uses the same `postgres:18-alpine` service through `E2E_DATABASE_URL` in CI, and ephemeral PostgreSQL 16.2 via `pgserver` locally. It applies Alembic, seeds a user and runs real backend/frontend ticket + EventSource checks. Cleanup is covered by `globalTeardown` and stale-instance cleanup. Local PostgreSQL migration check passed; GitHub PostgreSQL/E2E job passed on 2748929.
- P1 security 2026-11-16: payment PII encrypted at rest via Fernet (`enc:v1:`), OTP HMAC-SHA256, migration `5c8f1a2b9d4e`; refresh sessions/rotation migration `6e2b7c4d1a3f`; CI and docs moved to Python 3.12. 51 backend tests pass on 3.12.10; PostgreSQL migration check passes.
- P2 done: React Router deep links, participant-only `GET /trips/{trip_id}`, Vercel SPA fallback, deterministic OpenAPI export + generated frontend types, WCAG 2.1 AA automated `@axe-core/playwright` audit (light+dark+mobile) & full RU/KY `i18n.js` UI coverage.
- P1 tests: 53 backend tests; `tests/test_api.py` covers PII encryption, OTP hashing, refresh rotation/cleanup, logout/SSE and payment access. `tests/test_redis_multiprocess.py` covers shared rate limit, SSE and WS across separate OS processes. Local test uses `tests/redis_stub.py`; CI uses real Redis. `tests/test_logging.py` covers JSON formatting and request-id log correlation.
- Hot files: `auth.py`, `pii_crypto.py`, `dependencies.py`, `rate_limit.py`, `realtime.py`, `logging_config.py`, `sentry_config.py`, `models.py`, `routers/{auth,trips,trip_requests,users}.py`, `birge/src/App.jsx`, `birge/src/index.css`, `birge/src/components/{AddressInput,RealMap,ReviewModal,TripRequestModal}.jsx`, `birge/src/screens/{Login,Dashboard,Profile,Settings,Matches}.jsx`, `birge/src/hooks/useAuth.js`, `birge/src/utils/{api,escapeHtml,routes}.js`, `birge/openapi.json`, `birge/src/types/api.d.ts`, `scripts/export_openapi.py`, `scripts/{seed_e2e,run_e2e_backend,stop_e2e_postgres,check_postgres_migrations}.py`, `birge/e2e/*`, `birge/playwright.config.js`, `tests/test_api.py`, `tests/test_logging.py`, `tests/test_redis_multiprocess.py`, `tests/test_sentry.py`, `alembic/versions/{3b8e4c1d9f2a_p1_constraints_and_audit,4d1e2f3a5b6c_add_token_version_to_users,5c8f1a2b9d4e_encrypt_pii_and_invalidate_plaintext_otp,6e2b7c4d1a3f_add_refresh_sessions}.py`, `docs/RUNBOOK.md`, `docs/MIGRATIONS.md`, `.github/workflows/ci.yml`, `.github/workflows/security.yml`.
- Not done: manual Render restore drill & post-migration backup (before 2026-12-14); P2 analytics/moderation/export & monolith refactor (`Login.jsx`, `api.js`); `@vitejs/plugin-react` 6 (blocked on `vite-plugin-pwa`/`workbox-build` `@babel/core@7` peer). All 12 Dependabot PRs resolved and Render `PYTHON_VERSION=3.12` (`3.12.16`) live.
- Discarded: async Redis Pub/Sub against fakeredis TCP (does not deliver); custom RESP stub is used instead.
- Immediate next prompt: "Wire real Google/Apple/SMS provider keys for E2E, then verify the compact Trip sticky header on a physical 390px device."

## 4. Architecture & Invariants

- API paths, methods and response models are stable; add a regression test before API changes.
- Routers own HTTP concerns; services own business rules; models own persistence.
- Alembic only; no `create_all` in production.
- Realtime uses Redis Pub/Sub when `REDIS_URL` is set; each worker owns local WS/SSE managers and dispatches only its local clients. Empty URL = in-process fallback.
- Redis event channel: `birge:realtime`; envelopes: `sse_driver`, `sse_requester`, `ws_chat`.
- Redis clients use `protocol=2`; the pub/sub listener runs in a daemon thread, dispatches through `asyncio.run_coroutine_threadsafe`, and reconnects with backoff.
- Auth: access 60m, refresh 30d; access/refresh include `ver` from `User.token_version`; `/auth/logout` increments it and revokes all sessions; HTTP, SSE and WS validate the version. WebSocket and SSE use short-lived tickets bound to trip/stream.
- Rate limits are shared via Redis when configured; Redis failure falls back to process-local memory.
- Write endpoints use per-user buckets (`user:<id>:<action>`); auth uses per-IP buckets.
- `/health` stays a liveness probe; `/ready` checks the database and optional Redis. Every HTTP response carries `X-Request-ID` (incoming value capped at 128 chars).
- Production logs are one JSON object per line; local logs are text. `request_id` is held in a ContextVar and attached to every `birge` log record. Never log secrets, tokens or payment values.
- Sentry is opt-in: empty DSN means no SDK init/import. Keep `send_default_pii=False`, no request bodies, and frontend Sentry lazy-loaded.
- CHECK constraints cover seat/price/rating ranges; `uq_trip_requests_active` allows one pending/accepted request per `(trip_id, requester_id)`.
- Audit rows are written in the same transaction as trip/request changes; payment audit stores only IDs, never payment values.
- CORS uses an explicit allowlist; admin endpoints use `ADMIN_PHONES`; internal sync is off by default.
- `GET /trips/{trip_id}` returns 404 for non-participants and uses the existing `Trip` schema; do not expose phone/payment fields.
- BrowserRouter wraps App in `main.jsx`; Vercel needs the SPA rewrite in `birge/vercel.json`.
- Accessibility baseline: keep one `main` landmark with `id="main-content"`, a skip-link, route-change focus, visible `:focus-visible` rings, native buttons for clickable cards, associated form labels and focus-trapped `role="dialog"` modals.
- Vercel Preview builds are fail-closed via `src/utils/deployment.js` until `vercel.json` and CSP have a staging API/auth proxy; do not remove the guard to "make Preview work".
- `birge/openapi.json` is generated by `birge-backend/scripts/export_openapi.py`; never hand-edit it or `src/types/api.d.ts`. Regenerate with `npm run api:types` after API/schema changes.
- Maintenance jobs are still started in the web lifespan; do not add a second scheduler without a shared lease. Reminder delivery is at-least-once: a crash after Telegram accepts but before `_record_reminder_delivery`/`_settle_reminder_claim` can duplicate that recipient's reminder after the 15m TTL; already recorded recipients are skipped on retry, and `_deliver_reminder_messages` stops when the claim is lost.
- Data retention is opt-in (`RETENTION_ENABLED`, default off) and only touches terminal (`completed`/`cancelled`) trips: chat older than `RETENTION_CHAT_DAYS` (90) is deleted, coordinates older than `RETENTION_GEODATA_DAYS` (30) are nulled; trips without `date` fall back to `created_at`. Do not enable it by default, widen it to active/live trips or to reviews/media without an explicit policy change.
- E2E runs against ephemeral PostgreSQL 16.2 via `pgserver` locally, or the PostgreSQL 18 CI service when `E2E_DATABASE_URL` and `E2E_ALLOW_EXTERNAL_DATABASE=1` are set; the opt-in prevents a stray URL from targeting production. `globalTeardown` and `stop_e2e_postgres.py` must skip local cleanup for an external DB, otherwise they can stop/delete a local pgserver; the local E2E data root is `%TEMP%/birge-e2e-pg` (one run at a time).
- Render setup is manual; secrets live only in the Render Dashboard. Production and staging must never share DB/Redis/secrets.
- Secrets stay backend-side; never commit `.env`, databases or logs.
- Preserve UI invariants: zero emoji in UI; semantic CSS tokens; no hardcoded white backgrounds; `100dvh` + safe-area on mobile; no hard-delete of active trips with accepted participants.
- `birge-professional` is the only working copy; original `birge` and `birge-backend` stay untouched.

## 5. Bug Graveyard

- Route split: preserve prefixes/order; WS route is not in OpenAPI; assert it via `app.routes`; chat still needs `manager.connect`/`disconnect` locally.
- SSE/WS: keep `is_trip_participant` checks; both use short-lived tickets (`?ticket=`), never the long-lived access token. Tickets carry `ver`; revalidate against `User.token_version` before subscribing.
- React hooks: no early returns before hooks; keep `clearActiveTrip` stable in `useAuth`.
- fakeredis TCP does not deliver Pub/Sub across connections; use the minimal RESP stub locally and real Redis in CI.
- Do not block the event loop with sync Redis calls: use `asyncio.to_thread` for publish/INCR and a separate listener thread.
- Rate-limit Redis uses `INCR` + `EXPIRE`, not Lua/pipeline, so the test stub and real Redis follow the same path.
- Migration `3b8e4c1d9f2a` normalizes legacy seats/prices/ratings and declines duplicate active requests before adding constraints.
- Do not add payment details to audit `details`: only actor/driver IDs and action metadata.
- `/ready` creates a short-lived Redis client per check; do not reuse the Pub/Sub client for readiness.
- `python-jose`/`ecdsa` were replaced by `PyJWT`; keep HS256 and the existing `sub`/`exp`/`typ` claims. New tokens add `ver` from `User.token_version`; tokens without `ver` are treated as version 0 for rollout compatibility.
- Frontend `@sentry/react` must stay dynamically imported; a static import adds ~90 KB gzip to the initial bundle.
- Gitleaks organization repositories need `GITLEAKS_LICENSE`; personal repositories do not.
- Windows: use UTF-8 for console/files; dispose the SQLite engine before unlinking the test DB.
- CI: `npm ci` requires a lockfile; keep `npm ci --dry-run` green after dependency changes, and on Windows verify Linux optional packages (`@emnapi/core`, `@emnapi/runtime` for `@rolldown/binding-wasm32-wasi`) are not pruned from `package-lock.json`.
- React Router: `setActiveTab('trip')` may navigate to `/scheduled` when called immediately after `setActiveTrip` (state not rendered yet); the `/scheduled` effect canonicalizes to `/trips/:id`. Bottom-nav passes the active trip id directly.
- Generated OpenAPI types are editor-time declarations only; do not import the runtime `.d.ts` file into the bundle.
- Light-background modals must keep fixed dark text (`#1f2937`/`#4b5563`); using `var(--text-main)` there turns text white in dark theme.
- Render Blueprints are not used; do not reintroduce `render.yaml` without an explicit request.
- Live Render `birge-api` runs `PYTHON_VERSION=3.12` (`3.12.16` verified in build log, matching CI `3.12`). Local `birge-backend/venv` also runs Python 3.12.
- Keep `@vitejs/plugin-react` on `5.x` while `vite-plugin-pwa` pulls `workbox-build` (`@babel/core@^7.0.0`); `@vitejs/plugin-react@6.3.0` (`@rolldown/plugin-babel`) triggers npm `ERESOLVE` on `@babel/core@8`.

- Never call `await navigator.serviceWorker.ready` without `getRegistration()` or a timeout in `auth/logout` paths: `.ready` never rejects when no SW is registered and will hang logout. Serialize `BirgeSecureStorage` `set`/`remove` writes via `enqueueNativeStorageOp`.
- Keep `find_matches`, `send_trip_request`, and `respond_to_request` route signatures compatible with direct Python callers (`benchmark_matches_p95.py`, `load_soak_postgres.py`, `test_flows.py`, `test_postgres_concurrency.py`: keep `response: Response = None` at end of `find_matches` params); dispatch Web Push via tracked background tasks rather than blocking HTTP responses.

## 6. Rolling Changelog (max 5)

- 2026-12-12 (Variant 2 3-tab navigation + Trip.jsx declutter): Consolidated bottom navigation in `App.jsx`/`App.css`/`index.css` from 4 tabs to 3 (`Поиск` covering `/` & `/matches`, `Лента` replacing `"Активные"`, and `Мои` for `/scheduled` & `/trips/:id`), added `{ replace: true }` for top-level tab switches, hid `.bottom-nav` + trailing bottom padding on secondary screens (`no-header`), added quick-return strip for active trips (`live-trip-strip`) and active-search pill on `Dashboard.jsx`, updated RU/KY copy in `i18n.js` (including stale `«В пути»` -> `«Мои»`), and decluttered `Trip.jsx`/`Trip.css` (placed `trip-chat` above pickup/map sections, collapsed `<details className="trip-pickup-card">` with summary pill, removed duplicate route in `.partner-card`, enforced 44px touch targets). Updated `Feed.test.jsx`, `Trip.test.jsx`, `App.nav.test.jsx`, `e2e/a11y.spec.js`, `e2e/login-code.spec.js`. Verified `eslint` (0 warnings), `tsc --noEmit`, `vitest` (34 files / 155 passed), `vite build` + PWA SW.
- 2026-12-12 (Deep backend + frontend bug sweep): Fixed `scheduled` trips vanishing on departure day (`routers/users.py`, `routers/trips.py`, `trip_maintenance.py`), double-booking of shared `requester_trip_id` (`routers/trip_requests.py`), passenger-id cancellation (`routers/trips.py`), live-location cleanup/role/completed leak (`routers/trips.py`, `routers/trips_realtime.py`), WS rate-limit ordering (`routers/chat.py`), SSE pre-yield slot leak (`_TrackedSSEResponse`), linked-trip duplicate reviews (`routers/reviews.py`), `unlink_provider`/`verify_phone_bind`/`remove_backup_password` user locks, Telegram Markdown escaping (`routers/bot.py`), `ADMIN_PHONES` non-digit filter, `in_progress` admin ban cleanup, `pickup_planner` `limit_m`, `get_messages` `joinedload(sender)`. Frontend: fixed `ReviewModal` error-trap + `querySelector` close-button focus + loading state (`ReviewModal.jsx`, `ScheduledTrips.jsx`), `viewedTrip` vs `activeTrip` separation + background active chat badge (`App.jsx`, `useTripActions.js`), FIFO incoming request queue + non-declining Escape (`useIncomingRequests.js`, `TripRequestModal.jsx`), fresh-login Web Push sync (`useAuth.js`), removed `i.pravatar.cc` DB pollution (`users.js`), stabilized `RealMap`/`Trip` route preview + GPS error + 69px sticky offset + `.loader` spinner + `Feed` background refresh + `Dashboard` date/recurrence fixes + `RouteMapPreview` i18n + `.phone-bind-btn` contrast. Verified `265` pytest, `152` vitest (`33` files), `ruff`, `lint`, `typecheck`, `vite build`, OpenAPI/TS sync.
- 2026-12-12 (Post-Codebuff audit & pagination/SSRF fixes): Audited `0360a73..8e58a5a` + uncommitted tree. Fixed `/trips/matches` `X-Has-More` pagination accuracy, `offset <= MATCH_CANDIDATE_LIMIT` validation, `poll` funnel deduplication, redundant search-coord prefetch (`routers/trips.py`, `main.py`). Hardened Web Push DNS pinning (`_SafePushNetworkBackend`), port `443` & IPv6 scope parsing (`push_service.py`). Added >50 ID status chunking & `attachHasMore`/`readHasMore` (`utils/api/trips.js`, `client.js`, `useTripSearch.js`), empty filtered-date `StatePanel` reset & off-page car fields (`Matches.jsx`, `i18n.js`). Verified `261` pytest, `149` vitest (`33` files), `ruff`, `lint`, `typecheck`, `vite build`, OpenAPI/TS sync.
- 2026-12-11 (Modal focus fix, sender badges, OSRM polyline + 65/35 pickup): Fixed focus stealing to close button in `TripInquiryModal`/`PublicProfileModal`/`ReviewModal`/`ReportModal` via ref callbacks + input-first focus. Added sender-named notifications, `inquiryUnread` tracking (`App.jsx`, `Matches.jsx`, `Trip.jsx`), unread tab sorting & badges in `TripInquiryModal.jsx`. Added `point_to_polyline_projection` (`geo.py`), OSRM polyline projection + 65/35 driver-biased meeting points (`route_lat`, `route_lng`, `driver_shift_m`) in `pickup_planner.py`/`schemas.py`/`trips_realtime.py`, regenerated OpenAPI/TS types, rendered driver detour spur on `RealMap.jsx`. Verified `240` pytest, `137` vitest (`33` files), `ruff`, `lint`, `typecheck`, `vite build`.
- 2026-12-09 (Stages 1–3: Adaptive corridor, honest request modal, full pickup/dropoff planner & interactive map): Added `adaptive_corridor_km` and `assess_passenger_fit` in `geo.py`, route check + passenger route/fit payload in `trip_requests.py` (`TripRequestModal.jsx` + `Matches.jsx` detour chip). Fixed cross-route cluster spread (`max_pair_m`) and added along-route dropoff projections + passenger/driver coordinates in `pickup_planner.py`, `schemas.py`, `trips_realtime.py`, regenerated `openapi.json` and `api.d.ts`. Redesigned `Trip.jsx` pickup/dropoff cards + `RealMap.jsx` dashed walk paths, passenger/dropoff markers, and 10s plan sync. Verified `239` pytest, `134` vitest (`33` files), `ruff`, `lint`, `typecheck`, `vite build`.
