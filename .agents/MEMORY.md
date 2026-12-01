# Birge Professional — Agent Memory

> Scope: `C:\Users\User\.gemini\antigravity\scratch\birge-professional` only.
> Never modify `../birge`, `../birge-backend`, or `../.agents/MEMORY.md` (Antigravity memory).

## 1. Stack & Core Commands

- Backend: Python 3.12+ (CI 3.12; verified locally on 3.12.10), FastAPI, SQLAlchemy 2, Alembic, Redis 8.1.0, PyJWT 2.15.1, cryptography 50.0.2, Sentry SDK 2.75.0; SQLite local/tests; PostgreSQL production.
- Frontend: React 18, React Router 7.18.5, Vite 8.3.8, Vitest 5.1.1, jsdom 31.0.1, PWA, @sentry/react 11.12.0 (lazy), openapi-typescript 7.13.0 (dev), Playwright 1.65.1 (dev); Node >=20.19 (CI Node 22).
- Layout: `birge-backend/`, `birge/`, `docs/`, `.github/workflows/ci.yml`, `docs/RUNBOOK.md`.
- Backend checks:
  - `cd birge-backend`
  - `./venv/Scripts/ruff.exe check .`
  - `./venv/Scripts/python.exe -m pytest -q`
- Frontend checks:
  - `cd birge`
  - `npm test`
  - `npm run build`
  - `npm run e2e` (Playwright; starts ephemeral PostgreSQL 16.2, runs Alembic, seeds a user and starts the Vite app)
- API smoke: `GET /health` -> 200; `GET /ready` -> 200; production `/openapi.json` synced via `export_openapi.py`.
- Git: branch `main`, remote `origin` (`Nur-collab/birge-professional`); HEAD includes P1 hardening, Sentry, Telegram-first auth, mobile scroll polish, and post-audit fixes.
- CI: Python 3.12 + ruff/pytest/pip-audit + fresh-SQLite `alembic upgrade head`/`alembic check` + PostgreSQL 16 migration check + OpenAPI snapshot drift check; Browser E2E job (Playwright Chromium against ephemeral PostgreSQL 16.2 backend); frontend Node 22 + `npm ci`/npm audit --omit=dev/test/build + generated-types drift check; Redis service `redis:7-alpine`, tests receive `TEST_REDIS_URL`; scheduled Security workflow runs pip-audit + gitleaks.

## 2. Current Metrics (2026-12-01)

- Backend tests: 143 passed, 11 skipped locally (`TEST_POSTGRES_URL` unset; all 11 PostgreSQL concurrency/soak/pool tests run and pass in CI on PostgreSQL 16; `ruff check .` clean, `verify_places.py` 41/41, `alembic check` clean on SQLite & ephemeral PG16, `pip-audit` clean).
- Frontend tests: 88 passed in 22 files (`Trip.test.jsx` 3, `Login.test.jsx` 5, `Settings.test.jsx` 4, `Matches.test.jsx` 2; `vite build` & `mobile:prepare` & `npm audit --omit=dev` clean).
- Browser E2E: 9 passed on PostgreSQL 16.2 (`a11y.spec.js` 3 + `login-code.spec.js` 3 + `sse-ticket.spec.js` 3).
- Nightly soak: `.github/workflows/load-soak.yml` (`load_soak_postgres.py`, 15 min) passed on PostgreSQL 16.
- Mobile (Capacitor v7): `.github/workflows/mobile-build.yml` has `concurrency` (`cancel-in-progress: true`) & job timeouts; Android APK/AAB succeeded on `546d041`; iOS `macos-latest` queued runner cancelled by GitHub capacity.
- OpenAPI: regenerated `birge/openapi.json` and `birge/src/types/api.d.ts` (zero drift).
- Audit register (`docs/AUDIT.md`): 19 entries — 16 `[x]`, 3 `[~]` (`AUD-010` paid Render/staging/backups plan, `AUD-016` Render free cold start, `AUD-017` Level 2 password auth + `CodeDeliveryProvider` implemented; Level 1 external gateway pending).

## 3. Active Work State

- Current goal: Keep `birge-postgres` ready for in-place paid upgrade (`0.1c-256mb`, $6/mo; Neon migration cancelled) before 2026-12-14, then pick remaining P2 product features (funnel analytics, corridor/ETA, moderation/reports).
- Audit register: `docs/AUDIT.md` — keep `AUD-xxx` statuses, commits, tests and residual risks current; add new findings there instead of deleting history.
- Working tree: Milestones A, B, and C complete + auth cold-start prewarm/retry (`a6b9e55`) + MapLibre GL & OpenFreeMap light/dark vector maps (`tiles.openfreemap.org`, isolated GPS marker, no CSS blur/invert lag). Ready for Capacitor mobile packaging.
- P1 done: shared Redis rate limiting for auth and write endpoints; Redis Pub/Sub for SSE and WS chat; CHECK constraints and partial unique index; audit log; `/ready`; `X-Request-ID`; JSON logs with request id; optional Sentry backend/frontend; manual Render setup + backup/restore runbook; Dependabot/pip-audit/gitleaks/Redis compose.
- P1 hardening 2026-11-15: `User.token_version` + `/auth/logout` revoke all sessions; token version checked in HTTP, SSE and WS; SSE uses a short-lived stream-bound ticket; escaped map balloon HTML; security headers on Vercel/API; current production CORS fallback; safe API URL; local startup no longer registers a production Telegram webhook without `RENDER_EXTERNAL_URL`.
- Migration/E2E 2026-11-15: CI runs Alembic on `postgres:16`; Playwright browser E2E starts ephemeral PostgreSQL 16.2 via `pgserver`, applies Alembic, seeds a user and runs real backend/frontend ticket + EventSource checks. Cleanup is covered by `globalTeardown` and stale-instance cleanup. Local PostgreSQL migration check passed; GitHub PostgreSQL/E2E job passed on 2748929.
- P1 security 2026-11-16: payment PII encrypted at rest via Fernet (`enc:v1:`), OTP HMAC-SHA256, migration `5c8f1a2b9d4e`; refresh sessions/rotation migration `6e2b7c4d1a3f`; CI and docs moved to Python 3.12. 51 backend tests pass on 3.12.10; PostgreSQL migration check passes.
- P2 done: React Router deep links, participant-only `GET /trips/{trip_id}`, Vercel SPA fallback, deterministic OpenAPI export + generated frontend types, WCAG 2.1 AA automated `@axe-core/playwright` audit (light+dark+mobile) & full RU/KY `i18n.js` UI coverage.
- P1 tests: 53 backend tests; `tests/test_api.py` covers PII encryption, OTP hashing, refresh rotation/cleanup, logout/SSE and payment access. `tests/test_redis_multiprocess.py` covers shared rate limit, SSE and WS across separate OS processes. Local test uses `tests/redis_stub.py`; CI uses real Redis. `tests/test_logging.py` covers JSON formatting and request-id log correlation.
- Hot files: `auth.py`, `pii_crypto.py`, `dependencies.py`, `rate_limit.py`, `realtime.py`, `logging_config.py`, `sentry_config.py`, `models.py`, `routers/{auth,trips,trip_requests,users}.py`, `birge/src/App.jsx`, `birge/src/index.css`, `birge/src/components/{AddressInput,RealMap,ReviewModal,TripRequestModal}.jsx`, `birge/src/screens/{Login,Dashboard,Profile,Settings,Matches}.jsx`, `birge/src/hooks/useAuth.js`, `birge/src/utils/{api,escapeHtml,routes}.js`, `birge/openapi.json`, `birge/src/types/api.d.ts`, `scripts/export_openapi.py`, `scripts/{seed_e2e,run_e2e_backend,stop_e2e_postgres,check_postgres_migrations}.py`, `birge/e2e/*`, `birge/playwright.config.js`, `tests/test_api.py`, `tests/test_logging.py`, `tests/test_redis_multiprocess.py`, `tests/test_sentry.py`, `alembic/versions/{3b8e4c1d9f2a_p1_constraints_and_audit,4d1e2f3a5b6c_add_token_version_to_users,5c8f1a2b9d4e_encrypt_pii_and_invalidate_plaintext_otp,6e2b7c4d1a3f_add_refresh_sessions}.py`, `docs/RUNBOOK.md`, `docs/MIGRATIONS.md`, `.github/workflows/ci.yml`, `.github/workflows/security.yml`.
- Not done: manual Render restore drill & post-migration backup (before 2026-12-14); P2 analytics/moderation/export & monolith refactor (`Login.jsx`, `api.js`); `@vitejs/plugin-react` 6 (blocked on `vite-plugin-pwa`/`workbox-build` `@babel/core@7` peer). All 12 Dependabot PRs resolved and Render `PYTHON_VERSION=3.12` (`3.12.16`) live.
- Discarded: async Redis Pub/Sub against fakeredis TCP (does not deliver); custom RESP stub is used instead.
- Immediate next prompt: "P1 is deployed on `2748929`; take a post-migration encrypted backup, do the manual restore drill, then continue P2 (axe/visual contrast, i18n, analytics) and Dependabot review."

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
- `birge/openapi.json` is generated by `birge-backend/scripts/export_openapi.py`; never hand-edit it or `src/types/api.d.ts`. Regenerate with `npm run api:types` after API/schema changes.
- E2E runs against ephemeral PostgreSQL 16.2 via `pgserver`; `globalTeardown` and `stop_e2e_postgres.py` must remain in place, otherwise Playwright failures leak postgres.exe/temp dirs. The E2E data root is `%TEMP%/birge-e2e-pg` (one run at a time).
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

## 6. Rolling Changelog (max 5)

- 2026-12-01 (AUD-019 multi-worker, match ordering, admin block cascade): Moved `SSEStreamLimiter` to shared Redis (`INCR`/`DECR`/`EXPIRE` + `refresh`, multiprocess test in `test_redis_multiprocess.py`), added atomic `reminder_sent` claim + Redis cleanup lease in `trip_maintenance.py`, ordered `find_matches` by `date.asc().nulls_last(), id.desc()` (`limit(500)`), and extracted `cancel_user_open_trips_and_bookings` in `trip_locks.py` shared by account delete and `moderate_abuse_report(..., block_target=True)`.
- 2026-12-01 (AUD-017 Level 2 + AUD-018 whole-project audit fixes): Added backup password auth (`f7b3c9e1d2a4`, PBKDF2-HMAC-SHA256 `600_000` iters, `POST /auth/login-password`, `/auth/password`, `/auth/password/remove`, `Login`/`PhoneStep.jsx` tab, `Settings.jsx` security section) + `auth_delivery.py` (`CodeDeliveryProvider` + webhook fallback with daily caps); offloaded `chat.py` WS DB calls to `asyncio.to_thread`, decoupled `trip_maintenance.py` `reminder_loop` DB session from Telegram HTTP + added `lock_trip_rows` in `cleanup_stale_trips`, switched `bot.py` rate-limit to `await hit(...)`, and enforced `is_blocked` across auth/SSE/WS/search/feed/inquiries (`139` pytest, `88` vitest, PG16 migration check pass).
- 2026-12-01 (Post-audit polish + AUD-010/AUD-017 plans): Fixed `Trip.jsx` payment card to hide copy button and display `payment.not_specified` after load when `payment_details` is empty (+stale trip response guard, +2 Vitest cases in `Trip.test.jsx`); updated stale comment in `birge-backend/.env.example`; added `concurrency` + `timeout-minutes` to `.github/workflows/mobile-build.yml`; documented paid Render rollout checklist in `AUD-010` and `CodeDeliveryProvider` + Passkey/anti-SMS-pumping architecture for `AUD-017` in `docs/AUDIT.md`.
- 2026-12-01 (Freebuff concurrency, SSE, payment privacy): Added deterministic `trip_locks.py` (`user -> driver trip -> passenger trip -> request`), atomic `seats_taken` updates, `test_postgres_concurrency.py` + `scripts/load_soak_postgres.py` + nightly `load-soak.yml`, short-lived SSE auth sessions + `SSEStreamLimiter` + passenger 403 stop-retry (`Matches.jsx`/`useIncomingRequests.js`), and generic `payment_bank`/`payment_details` (`e6a2b4d8c1f3`).
- 2026-11-30 (7-Point & Freebuff Audit Fixes): Improved `geo.py` reverse-geocode (`zoom=18`, `addressdetails=1`, POI/quarter+house formatting, Photon `/reverse` fallback) and unified `bot.py` app return copy; hardened trip finish flow (`useTripActions.js` clears `saveTrip(null)` on complete, skips `PATCH` on `alreadyCompleted`, surfaces driver `400/404` errors; `Trip.jsx` polls only passenger & closes on 404; `useAuth.js` syncs stale `loadTrip()`); added `appStateChange` resume polling in `TelegramChallengeStep.jsx`, immediate `.bottom-nav` hide on mobile text input focus in `App.jsx`, `1rem` non-zooming `AddressInput.jsx` + scrollable suggestions, `<label htmlFor>` uploads in `Settings.jsx` + empty avatar fallback & `onUpdate` verify in `Profile.jsx`, non-WebGL interactive fallback in `RealMap.jsx` + GPS race guard in `MapPickerModal.jsx`, coord reset + `triggerHaptic` in `Dashboard.jsx`, and coord forwarding in `Feed.jsx` (`123` pytest, `81` vitest pass).
