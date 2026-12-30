// ==============================================================================
// BIRGE WEB CLIENT — CORE HTTP CLIENT, TOKEN STORAGE & SESSION REFRESH
// ==============================================================================
import { getAuthBaseUrl, isNativeApp } from '../platform';

const configuredApiUrl = (import.meta.env.VITE_API_URL || '').trim().replace(/\/+$/, '');
export const API_URL = configuredApiUrl || 'https://birge-api.onrender.com';

// In web/PWA, auth goes through the same-origin /api/auth proxy so the
// HttpOnly refresh cookie is first-party. In packaged Capacitor WebView builds,
// there is no Vercel proxy so auth targets `${API_URL}/auth` directly.
export const AUTH_URL = getAuthBaseUrl(API_URL);

const LEGACY_ACCESS_TOKEN_KEY = 'birge_token';
const LEGACY_REFRESH_TOKEN_KEY = 'birge_refresh_token';
const NATIVE_REFRESH_TOKEN_KEY = 'birge_native_refresh_token';
const CSRF_TOKEN_KEY = 'birge_csrf_token';

// On web, access and CSRF live outside refresh storage (refresh is HttpOnly cookie).
// Packaged native WebView builds use BirgeSecureStorage (Android Keystore) when
// available and wipe any legacy localStorage copy after migration.
let accessToken = null;
let csrfToken = null;
let nativeRefreshToken = null;
let authEpoch = 0;
let sessionEpoch = 0;
let nativeHydratePromise = null;
let nativeStorageChain = Promise.resolve();

function getNativeSecurePlugin() {
  if (typeof window === 'undefined') return null;
  const plugin = window.Capacitor?.Plugins?.BirgeSecureStorage;
  if (plugin && typeof plugin.get === 'function' && typeof plugin.set === 'function') {
    return plugin;
  }
  return null;
}

function enqueueNativeStorageOp(task) {
  nativeStorageChain = nativeStorageChain.then(task, task).catch(() => {});
  return nativeStorageChain;
}

export function flushNativeSecureStorage() {
  return nativeStorageChain;
}

export function getAuthEpoch() {
  return authEpoch;
}

export function getSessionEpoch() {
  return sessionEpoch;
}

try {
  localStorage.removeItem(LEGACY_ACCESS_TOKEN_KEY);
  localStorage.removeItem(LEGACY_REFRESH_TOKEN_KEY);
  csrfToken = localStorage.getItem(CSRF_TOKEN_KEY) || null;
  if (isNativeApp()) {
    if (!getNativeSecurePlugin()) {
      nativeRefreshToken = localStorage.getItem(NATIVE_REFRESH_TOKEN_KEY) || null;
    }
  } else {
    localStorage.removeItem(NATIVE_REFRESH_TOKEN_KEY);
  }
} catch (_) {
  // Storage can be unavailable in private browsing modes.
}

export async function hydrateNativeRefreshToken() {
  if (!isNativeApp()) return null;
  if (nativeRefreshToken) return nativeRefreshToken;
  const plugin = getNativeSecurePlugin();
  if (!plugin) {
    try {
      nativeRefreshToken = localStorage.getItem(NATIVE_REFRESH_TOKEN_KEY) || null;
    } catch (_) {}
    return nativeRefreshToken;
  }
  if (nativeHydratePromise) return nativeHydratePromise;
  nativeHydratePromise = (async () => {
    try {
      const res = await plugin.get({ key: NATIVE_REFRESH_TOKEN_KEY });
      if (res?.value) {
        nativeRefreshToken = res.value;
        try { localStorage.removeItem(NATIVE_REFRESH_TOKEN_KEY); } catch (_) {}
        return nativeRefreshToken;
      }
      let legacy = null;
      try { legacy = localStorage.getItem(NATIVE_REFRESH_TOKEN_KEY) || null; } catch (_) {}
      if (legacy) {
        nativeRefreshToken = legacy;
        try {
          await plugin.set({ key: NATIVE_REFRESH_TOKEN_KEY, value: legacy });
          localStorage.removeItem(NATIVE_REFRESH_TOKEN_KEY);
        } catch (_) {}
      }
      return nativeRefreshToken;
    } catch (_) {
      return nativeRefreshToken;
    } finally {
      nativeHydratePromise = null;
    }
  })();
  return nativeHydratePromise;
}

export const tokenStorage = {
  get: () => accessToken,
  getEpoch: () => authEpoch,
  getSessionEpoch: () => sessionEpoch,
  set: (token) => {
    authEpoch += 1;
    accessToken = token || null;
  },
  getCsrf: () => csrfToken,
  getNativeRefresh: () => (isNativeApp() ? nativeRefreshToken : null),
  setCsrf: (token) => {
    csrfToken = token || null;
    try {
      if (csrfToken) localStorage.setItem(CSRF_TOKEN_KEY, csrfToken);
      else localStorage.removeItem(CSRF_TOKEN_KEY);
    } catch (_) {}
  },
  setPair: (newAccessToken, newCsrfToken, newRefreshToken, options = {}) => {
    authEpoch += 1;
    // A new login creates a new session identity. Routine refresh rotation
    // keeps sessionEpoch stable so an in-flight logout still clears tokens.
    if (options?.newSession) sessionEpoch += 1;
    accessToken = newAccessToken || null;
    if (newCsrfToken) {
      csrfToken = newCsrfToken;
      try { localStorage.setItem(CSRF_TOKEN_KEY, newCsrfToken); } catch (_) {}
    }
    if (isNativeApp() && newRefreshToken) {
      nativeRefreshToken = newRefreshToken;
      const plugin = getNativeSecurePlugin();
      if (plugin) {
        try { localStorage.removeItem(NATIVE_REFRESH_TOKEN_KEY); } catch (_) {}
        enqueueNativeStorageOp(() => plugin.set({ key: NATIVE_REFRESH_TOKEN_KEY, value: newRefreshToken }));
      } else {
        try { localStorage.setItem(NATIVE_REFRESH_TOKEN_KEY, newRefreshToken); } catch (_) {}
      }
    }
  },
  clear: () => {
    authEpoch += 1;
    sessionEpoch += 1;
    accessToken = null;
    nativeRefreshToken = null;
    tokenStorage.setCsrf(null);
    try {
      localStorage.removeItem(LEGACY_ACCESS_TOKEN_KEY);
      localStorage.removeItem(LEGACY_REFRESH_TOKEN_KEY);
      localStorage.removeItem(NATIVE_REFRESH_TOKEN_KEY);
    } catch (_) {}
    const plugin = getNativeSecurePlugin();
    if (plugin && typeof plugin.remove === 'function') {
      enqueueNativeStorageOp(() => plugin.remove({ key: NATIVE_REFRESH_TOKEN_KEY }));
    }
  },
};

/**
 * Remove a query parameter in place, replacing the current history entry so
 * the value is not kept in the address bar or history.
 */
function consumeQueryParam(name) {
  try {
    if (typeof window === 'undefined' || !window.location) return null;
    const params = new URLSearchParams(window.location.search);
    if (!params.has(name)) return null;
    const value = params.get(name);
    params.delete(name);
    const query = params.toString();
    const cleanUrl = window.location.pathname
      + (query ? `?${query}` : '')
      + (window.location.hash || '');
    window.history.replaceState({}, document.title, cleanUrl);
    return value || null;
  } catch {
    return null;
  }
}

/**
 * One-time login codes arrive in `?code=`. Read and remove the code before
 * any other request so it is not kept in history, referrers or logs.
 */
export function takeLoginCodeFromUrl() {
  return consumeQueryParam('code');
}

/**
 * Legacy magic links used an access token. Never read it as a credential;
 * remove it from the current history entry before the app renders.
 */
export function stripLegacyTokenFromUrl() {
  consumeQueryParam('token');
}

export const getCurrentUserId = () => {
  const token = tokenStorage.get();
  if (!token) return null;
  try {
    const segment = token.split('.')[1] || '';
    // JWT uses base64url while atob expects padded standard base64.
    const normalized = segment.replace(/-/g, '+').replace(/_/g, '/');
    const padded = normalized.padEnd(normalized.length + (4 - (normalized.length % 4)) % 4, '=');
    const payload = JSON.parse(atob(padded));
    return payload?.sub ? Number(payload.sub) : null;
  } catch {
    return null;
  }
};

/** @returns {Error & { status: number }} */
function apiError(message, status = 0) {
  const error = /** @type {Error & { status: number }} */ (new Error(message));
  error.status = status;
  return error;
}

let refreshPromise = null;
let warmUpPromise = null;
let lastWarmUpAt = 0;

const WARMUP_COOLDOWN_MS = 45000;
const REFRESH_TIMEOUT_MS = 40000;
const DEFAULT_TIMEOUT_MS = 65000;

/**
 * Wake up the Render backend directly via `/health`, bypassing the Vercel
 * `/api/auth` proxy timeout so cold starts finish before auth mutations run.
 */
export async function warmUpServer({ force = false, timeoutMs = 60000 } = {}) {
  if (typeof fetch !== 'function') return false;
  const now = Date.now();
  if (!force && lastWarmUpAt && (now - lastWarmUpAt) < WARMUP_COOLDOWN_MS) {
    return true;
  }
  if (warmUpPromise) return warmUpPromise;

  warmUpPromise = (async () => {
    const controller = new AbortController();
    const timeoutId = setTimeout(() => controller.abort(), timeoutMs);
    try {
      const response = await fetch(`${API_URL}/health`, {
        method: 'GET',
        mode: 'cors',
        credentials: 'omit',
        cache: 'no-store',
        signal: controller.signal,
      });
      if (response.ok) {
        lastWarmUpAt = Date.now();
        return true;
      }
      return false;
    } catch {
      return false;
    } finally {
      clearTimeout(timeoutId);
      warmUpPromise = null;
    }
  })();

  return warmUpPromise;
}

export function resetWarmUpStateForTests() {
  warmUpPromise = null;
  lastWarmUpAt = 0;
}

const isTransientWakeStatus = (status) => status === 502 || status === 503 || status === 504;

const requestUrl = (endpoint) => {
  if (endpoint.startsWith('/auth/')) {
    return `${getAuthBaseUrl(API_URL)}${endpoint.slice('/auth'.length)}`;
  }
  return `${API_URL}${endpoint}`;
};

async function attemptRefresh(authBaseUrl, csrf, nativeRefresh) {
  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), REFRESH_TIMEOUT_MS);
  try {
    /** @type {RequestInit} */
    const fetchOptions = {
      method: 'POST',
      credentials: 'include',
      headers: nativeRefresh
        ? {
            'Content-Type': 'application/json',
            ...(csrf ? { 'X-CSRF-Token': csrf } : {}),
          }
        : { 'X-CSRF-Token': csrf },
      ...(nativeRefresh ? { body: JSON.stringify({ refresh_token: nativeRefresh }) } : {}),
      signal: controller.signal,
    };
    return await fetch(`${authBaseUrl}/refresh`, fetchOptions);
  } finally {
    clearTimeout(timeoutId);
  }
}

async function refreshAccessToken() {
  const csrf = tokenStorage.getCsrf();
  const nativeRefresh = tokenStorage.getNativeRefresh();
  if (!csrf && !nativeRefresh) return false;
  if (refreshPromise) return refreshPromise;

  const refreshEpoch = authEpoch;
  const authBaseUrl = getAuthBaseUrl(API_URL);
  refreshPromise = (async () => {
    try {
      let response;
      try {
        response = await attemptRefresh(authBaseUrl, csrf, nativeRefresh);
      } catch (firstErr) {
        if (firstErr?.name === 'AbortError') {
          await warmUpServer({ force: true });
          response = await attemptRefresh(authBaseUrl, csrf, nativeRefresh);
        } else {
          throw firstErr;
        }
      }
      if (isTransientWakeStatus(response.status)) {
        await warmUpServer({ force: true });
        response = await attemptRefresh(authBaseUrl, csrf, nativeRefresh);
      }
      if (response.status === 401 || response.status === 403) return false;
      if (!response.ok) {
        throw apiError(`Ошибка ${response.status}`, response.status);
      }
      const ct = response.headers?.get?.('content-type') || '';
      if (ct && !ct.toLowerCase().includes('json')) {
        throw apiError(`Некорректный ответ сервера (${response.status})`, response.status);
      }
      const data = await response.json();
      if (!data?.access_token) return false;
      if (authEpoch !== refreshEpoch) return false;
      tokenStorage.setPair(data.access_token, data.csrf_token, data.refresh_token);
      return true;
    } catch (error) {
      if (error.status) throw error;
      throw apiError('Сервер не отвечает. Попробуйте ещё раз.');
    } finally {
      refreshPromise = null;
    }
  })();

  return refreshPromise;
}

export async function restoreSession() {
  if (tokenStorage.get()) return true;
  if (isNativeApp()) {
    await hydrateNativeRefreshToken();
  }
  return refreshAccessToken();
}

async function readErrorDetail(response) {
  try {
    const errorJson = await response.json();
    const detail = errorJson.detail ?? errorJson.message;
    if (typeof detail === 'string') return detail;
    if (Array.isArray(detail) && detail[0]?.msg) return detail[0].msg;
  } catch (_) {}
  return '';
}

// Public sign-in endpoints return 401 for a rejected credential or login code,
// not for an expired Birge session. Their detail must reach the user unchanged.
const PUBLIC_AUTH_ATTEMPT_PATHS = new Set([
  '/auth/login-password',
  '/auth/exchange-code',
  '/auth/telegram-challenge/complete',
  '/auth/oauth/google',
  '/auth/oauth/apple',
]);

/**
 * @param {string} endpoint
 * @param {RequestInit & { retryOnWake?: boolean, timeoutMs?: number }} [options]
 * @param {boolean} [allowRefresh]
 */
async function authFetchRaw(endpoint, options = {}, allowRefresh = true) {
  const { retryOnWake = false, timeoutMs = DEFAULT_TIMEOUT_MS, ...fetchInit } = options;
  const requestEpoch = authEpoch;
  const token = tokenStorage.get();
  const isFormData = typeof FormData !== 'undefined' && fetchInit.body instanceof FormData;
  const headers = {
    ...(isFormData ? {} : { 'Content-Type': 'application/json' }),
    ...(token ? { Authorization: `Bearer ${token}` } : {}),
    ...(fetchInit.headers || {}),
  };

  const url = requestUrl(endpoint);
  const callerSignal = fetchInit.signal;
  const runOnce = async () => {
    const controller = new AbortController();
    const onCallerAbort = () => controller.abort(callerSignal?.reason);
    if (callerSignal) {
      if (callerSignal.aborted) {
        controller.abort(callerSignal.reason);
      } else {
        callerSignal.addEventListener('abort', onCallerAbort, { once: true });
      }
    }
    const timeoutId = setTimeout(() => controller.abort(), timeoutMs);
    try {
      return await fetch(url, {
        credentials: 'include',
        ...fetchInit,
        headers,
        signal: controller.signal,
      });
    } finally {
      clearTimeout(timeoutId);
      if (callerSignal) {
        callerSignal.removeEventListener('abort', onCallerAbort);
      }
    }
  };

  let response;
  try {
    response = await runOnce();
    if (retryOnWake && isTransientWakeStatus(response.status)) {
      await warmUpServer({ force: true });
      response = await runOnce();
    }
  } catch (netErr) {
    if (callerSignal?.aborted) {
      throw apiError('Запрос отменён', 0);
    }
    if (retryOnWake && netErr?.name === 'AbortError') {
      try {
        await warmUpServer({ force: true });
        response = await runOnce();
      } catch (retryErr) {
        if (retryErr?.name === 'AbortError') {
          throw apiError('Сервер не отвечает. Попробуйте ещё раз.');
        }
        throw apiError('Не удалось подключиться к серверу. Проверьте интернет-соединение.');
      }
    } else if (netErr.name === 'AbortError') {
      throw apiError('Сервер не отвечает. Попробуйте ещё раз.');
    } else {
      throw apiError('Не удалось подключиться к серверу. Проверьте интернет-соединение.');
    }
  }

  if (response.status === 401) {
    const method = String(fetchInit.method || 'GET').toUpperCase();
    if (
      method === 'POST'
      && PUBLIC_AUTH_ATTEMPT_PATHS.has(endpoint.split('?')[0])
    ) {
      const detail = await readErrorDetail(response);
      throw apiError(detail || 'Не удалось войти. Попробуйте ещё раз.', 401);
    }
    if (allowRefresh && authEpoch === requestEpoch) {
      // A network/API outage must not destroy a valid local session.
      const refreshed = await refreshAccessToken();
      if (refreshed) return authFetchRaw(endpoint, options, false);
    } else if (allowRefresh && authEpoch !== requestEpoch && tokenStorage.get()) {
      // Another in-flight request already refreshed the token while this
      // response was on the wire; retry once with the current session.
      return authFetchRaw(endpoint, options, false);
    }
    if (authEpoch === requestEpoch) {
      tokenStorage.clear();
      window.dispatchEvent(new Event('birge:unauthorized'));
    }
    throw apiError('Сессия истекла. Войдите снова.', 401);
  }

  if (!response.ok) {
    const errorDetail = await readErrorDetail(response)
      || `Ошибка сервера (${response.status})`;
    throw apiError(errorDetail, response.status);
  }

  return response;
}

async function parseSuccessJson(response) {
  const ct = response.headers?.get?.('content-type') || '';
  if (ct && !ct.toLowerCase().includes('json')) {
    throw apiError(`Некорректный ответ сервера (${response.status})`, response.status);
  }
  try {
    return await response.json();
  } catch (err) {
    if (ct && ct.toLowerCase().includes('json')) {
      throw apiError(`Некорректный ответ сервера (${response.status})`, response.status);
    }
    // Preserve legacy empty-body 200 mocks/responses without content-type header.
    if (err instanceof SyntaxError) {
      return { ok: true };
    }
    throw err;
  }
}

/**
 * @param {string} endpoint
 * @param {RequestInit & { retryOnWake?: boolean }} [options]
 */
export async function authFetchWithHeaders(endpoint, options = {}) {
  const response = await authFetchRaw(endpoint, options, true);
  if (response.status === 204) {
    return { data: { ok: true }, headers: response.headers };
  }
  return { data: await parseSuccessJson(response), headers: response.headers };
}

/**
 * @param {string} endpoint
 * @param {RequestInit & { retryOnWake?: boolean, timeoutMs?: number }} [options]
 * @param {boolean} [allowRefresh]
 */
export async function authFetch(endpoint, options = {}, allowRefresh = true) {
  const response = await authFetchRaw(endpoint, options, allowRefresh);

  if (response.status === 204) {
    return { ok: true };
  }

  return parseSuccessJson(response);
}
