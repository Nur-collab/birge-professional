import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  api,
  getCurrentUserId,
  stripLegacyTokenFromUrl,
  takeLoginCodeFromUrl,
  tokenStorage,
} from './api';

function makeToken(payload) {
  const encoded = Buffer.from(JSON.stringify(payload)).toString('base64url');
  return `header.${encoded}.signature`;
}

describe('getCurrentUserId', () => {
  beforeEach(() => {
    localStorage.clear();
    tokenStorage.clear();
  });

  it('reads sub from a base64url JWT', () => {
    tokenStorage.set(makeToken({ sub: '42' }));
    expect(getCurrentUserId()).toBe(42);
  });

  it('returns null for a malformed token', () => {
    tokenStorage.set('not-a-jwt');
    expect(getCurrentUserId()).toBeNull();
  });
});

describe('SSE tickets', () => {
  beforeEach(() => {
    localStorage.clear();
    tokenStorage.clear();
    tokenStorage.set('access-token');
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('requests a short-lived ticket instead of putting access token in SSE URL', async () => {
    global.fetch = vi.fn(async () => ({
      ok: true,
      status: 200,
      json: async () => ({ ticket: 'short-ticket', expires_in: 60 }),
    }));

    await expect(api.createSseTicket('requester')).resolves.toEqual({
      ticket: 'short-ticket',
      expires_in: 60,
    });

    const url = global.fetch.mock.calls[0][0];
    expect(url).toContain('/trip-requests/sse-ticket?stream=requester');
    expect(url).not.toContain('token=');
  });
});

describe('login exchange code', () => {
  beforeEach(() => {
    localStorage.clear();
    tokenStorage.clear();
    window.history.replaceState({}, '', '/');
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('ignores a legacy access token passed in the URL', () => {
    window.history.replaceState({}, '', '/?token=leaked-access-token');

    expect(tokenStorage.get()).toBeNull();
    expect(localStorage.getItem('birge_token')).toBeNull();
  });

  it('removes a legacy access token from the URL without storing it', () => {
    window.history.replaceState({}, '', '/trips/5?token=leaked-access-token&ref=bot');

    stripLegacyTokenFromUrl();

    expect(window.location.search).toBe('?ref=bot');
    expect(tokenStorage.get()).toBeNull();
    expect(tokenStorage.getCsrf()).toBeNull();
  });

  it('removes a one-time code from the URL before exchanging it', async () => {
    window.history.replaceState({}, '', '/trips/5?code=one-time-code&ref=bot');

    expect(takeLoginCodeFromUrl()).toBe('one-time-code');
    expect(window.location.search).toBe('?ref=bot');

    global.fetch = vi.fn(async () => ({
      ok: true,
      status: 200,
      json: async () => ({ access_token: 'new-access', csrf_token: 'csrf-token' }),
    }));

    await api.exchangeLoginCode('one-time-code');

    expect(tokenStorage.get()).toBe('new-access');
    expect(tokenStorage.getCsrf()).toBe('csrf-token');
    expect(localStorage.getItem('birge_token')).toBeNull();
    const [url, options] = global.fetch.mock.calls[0];
    expect(url).toContain('/auth/exchange-code');
    expect(options.body).toContain('one-time-code');
    expect(options.credentials).toBe('include');
  });
});

describe('auth refresh', () => {
  beforeEach(() => {
    localStorage.clear();
    tokenStorage.clear();
    window.history.replaceState({}, '', '/');
    tokenStorage.setPair('expired-access', 'csrf-token');
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('refreshes an expired access token and retries the request', async () => {
    const responses = [
      { ok: false, status: 401, json: async () => ({}) },
      {
        ok: true,
        status: 200,
        json: async () => ({ access_token: 'new-access', csrf_token: 'csrf-token' }),
      },
      {
        ok: true,
        status: 200,
        json: async () => ({
          id: 7,
          name: 'Тест',
          phone: '+996555000007',
          reviews: [],
        }),
      },
    ];
    global.fetch = vi.fn(async () => responses.shift());

    const user = await api.getCurrentUser();

    expect(user.id).toBe(7);
    expect(tokenStorage.get()).toBe('new-access');
    expect(tokenStorage.getCsrf()).toBe('csrf-token');
    expect(global.fetch).toHaveBeenCalledTimes(3);

    const [refreshUrl, refreshOptions] = global.fetch.mock.calls[1];
    expect(refreshUrl).toContain('/auth/refresh');
    expect(refreshOptions.body).toBeUndefined();
    expect(refreshOptions.credentials).toBe('include');
    expect(refreshOptions.headers['X-CSRF-Token']).toBe('csrf-token');
  });

  it('retries a late 401 with the token refreshed by a parallel request', async () => {
    let resolveFirst401;
    let resolveSecond401;
    let userRequests = 0;
    global.fetch = vi.fn((url, options = {}) => {
      if (url.includes('/auth/refresh')) {
        return Promise.resolve({
          ok: true,
          status: 200,
          json: async () => ({ access_token: 'new-access', csrf_token: 'csrf-token' }),
        });
      }
      if (url.endsWith('/users/me')) {
        userRequests += 1;
        if (options.headers?.Authorization === 'Bearer new-access') {
          return Promise.resolve({
            ok: true,
            status: 200,
            json: async () => ({
              id: 7,
              name: 'Тест',
              phone: '+996555000007',
              reviews: [],
            }),
          });
        }
        return new Promise((resolve) => {
          if (userRequests === 1) resolveFirst401 = resolve;
          else resolveSecond401 = resolve;
        });
      }
      throw new Error(`Unexpected fetch: ${url}`);
    });

    const first = api.getCurrentUser();
    const second = api.getCurrentUser();
    expect(userRequests).toBe(2);

    resolveFirst401({ ok: false, status: 401, json: async () => ({}) });
    await expect(first).resolves.toMatchObject({ id: 7 });
    expect(tokenStorage.get()).toBe('new-access');
    expect(userRequests).toBe(3);

    // The second request was sent with the old token and gets its 401 only
    // after the first request already refreshed the session.
    resolveSecond401({ ok: false, status: 401, json: async () => ({}) });
    await expect(second).resolves.toMatchObject({ id: 7 });
    expect(tokenStorage.get()).toBe('new-access');
    expect(userRequests).toBe(4);
    const authorizationHeaders = global.fetch.mock.calls
      .filter(([url]) => url.endsWith('/users/me'))
      .map(([, options]) => options.headers.Authorization);
    expect(authorizationHeaders).toEqual([
      'Bearer expired-access',
      'Bearer expired-access',
      'Bearer new-access',
      'Bearer new-access',
    ]);
  });

  it('clears the session when refresh fails', async () => {
    global.fetch = vi.fn(async () => ({ ok: false, status: 401, json: async () => ({}) }));
    const unauthorized = vi.fn();
    window.addEventListener('birge:unauthorized', unauthorized, { once: true });

    await expect(api.getCurrentUser()).resolves.toBeNull();
    expect(tokenStorage.get()).toBeNull();
    expect(tokenStorage.getCsrf()).toBeNull();
    expect(unauthorized).toHaveBeenCalledOnce();
  });

  it('restores a reloaded session from the HttpOnly refresh cookie', async () => {
    tokenStorage.clear();
    tokenStorage.setCsrf('csrf-token');
    global.fetch = vi.fn(async () => ({
      ok: true,
      status: 200,
      json: async () => ({ access_token: 'restored-access', csrf_token: 'csrf-token' }),
    }));

    await expect(api.restoreSession()).resolves.toBe(true);
    expect(tokenStorage.get()).toBe('restored-access');
    const [url, options] = global.fetch.mock.calls[0];
    expect(url).toContain('/auth/refresh');
    expect(options.credentials).toBe('include');
  });

  it('does not call refresh without the CSRF nonce', async () => {
    tokenStorage.clear();
    global.fetch = vi.fn();

    await expect(api.restoreSession()).resolves.toBe(false);
    expect(global.fetch).not.toHaveBeenCalled();
  });

  it('clears local tokens even when the logout request fails', async () => {
    tokenStorage.setPair('access-token', 'csrf-token');
    global.fetch = vi.fn(async () => {
      throw new Error('offline');
    });

    await api.logout();

    expect(global.fetch).toHaveBeenCalledTimes(1);
    expect(tokenStorage.get()).toBeNull();
    expect(tokenStorage.getCsrf()).toBeNull();
  });
});

describe('WebSocket chat subscription', () => {
  beforeEach(() => {
    localStorage.clear();
    tokenStorage.clear();
    tokenStorage.set(makeToken({ sub: '7' }));
  });

  afterEach(() => {
    vi.restoreAllMocks();
    delete global.WebSocket;
  });

  it('appends incoming WS messages without re-fetching full chat history', async () => {
    const sockets = [];
    class FakeWebSocket {
      constructor(url) {
        this.url = url;
        this.readyState = 1;
        sockets.push(this);
      }
      close() {
        this.readyState = 3;
      }
    }
    global.WebSocket = FakeWebSocket;

    let historyCalls = 0;
    global.fetch = vi.fn(async (url) => {
      if (url.includes('/ws-ticket')) {
        return {
          ok: true,
          status: 200,
          json: async () => ({ ticket: 'ws-ticket', expires_in: 60 }),
        };
      }
      if (url.includes('/trips/10/messages')) {
        historyCalls += 1;
        return {
          ok: true,
          status: 200,
          json: async () => ([
            { id: 1, sender_id: 7, sender: { name: 'Driver' }, text: 'Hi', timestamp: '08:00 AM' },
          ]),
        };
      }
      throw new Error(`Unexpected fetch: ${url}`);
    });

    const updates = [];
    const unsubscribe = api.subscribeTripMessages(10, (msgs) => updates.push(msgs));

    await vi.waitFor(() => expect(sockets).toHaveLength(1));
    await vi.waitFor(() => expect(updates.length).toBeGreaterThanOrEqual(1));
    expect(historyCalls).toBe(1);

    sockets[0].onopen?.();
    sockets[0].onmessage?.({
      data: JSON.stringify({
        id: 2,
        sender_id: 9,
        sender_name: 'Passenger',
        text: 'On my way',
        timestamp: '08:01 AM',
        trip_id: 10,
      }),
    });

    expect(historyCalls).toBe(1);
    expect(updates.at(-1)).toEqual([
      { id: 1, senderId: 7, senderName: 'Driver', text: 'Hi', time: '08:00 AM' },
      { id: 2, senderId: 9, senderName: 'Passenger', text: 'On my way', time: '08:01 AM' },
    ]);

    // Control frames must not trigger history reloads or add fake bubbles.
    sockets[0].onmessage?.({ data: JSON.stringify({ error: 'rate_limited' }) });
    expect(historyCalls).toBe(1);
    expect(updates.at(-1)).toHaveLength(2);

    unsubscribe();
  });

  it('batches trip request status checks with deduplicated positive IDs', async () => {
    tokenStorage.set('access-token');
    global.fetch = vi.fn(async () => ({
      ok: true,
      status: 200,
      json: async () => ({ items: [{ trip_id: 5, status: 'pending' }] }),
    }));

    const items = await api.checkRequestsStatuses([5, '5', -1, 0, 9]);
    expect(items).toEqual([{ trip_id: 5, status: 'pending' }]);
    expect(global.fetch).toHaveBeenCalledTimes(1);
    expect(global.fetch.mock.calls[0][0]).toContain('/trip-requests/statuses?trip_ids=5,9');

    await expect(api.checkRequestsStatuses([])).resolves.toEqual([]);
    expect(global.fetch).toHaveBeenCalledTimes(1);
  });

  it('exports user data and clears local session after account deletion', async () => {
    tokenStorage.setPair('access-token', 'csrf-token');
    global.fetch = vi.fn(async (url, opts) => {
      if (url.endsWith('/users/me/export')) {
        return {
          ok: true,
          status: 200,
          json: async () => ({ exported_at: '2026-11-27T00:00:00Z', profile: { id: 7 } }),
        };
      }
      if (url.endsWith('/users/me') && opts?.method === 'DELETE') {
        return {
          ok: true,
          status: 200,
          json: async () => ({ ok: true, deleted: true, cancelled_trips: 0, released_bookings: 0 }),
        };
      }
      throw new Error(`Unexpected fetch: ${url}`);
    });

    const exported = await api.exportMyData();
    expect(exported.profile.id).toBe(7);

    const deleted = await api.deleteAccount();
    expect(deleted.deleted).toBe(true);
    expect(tokenStorage.get()).toBeNull();
    expect(tokenStorage.getCsrf()).toBeNull();
  });

  it('uses direct API /auth and JSON refresh_token fallback when running inside Capacitor', async () => {
    window.Capacitor = { isNativePlatform: () => true };
    try {
      tokenStorage.setPair('expired-access', 'csrf-tok', 'native-refresh-1');
      global.fetch = vi.fn(async (url, opts) => {
        if (url.endsWith('/users/me') && global.fetch.mock.calls.length === 1) {
          return { ok: false, status: 401, json: async () => ({}) };
        }
        if (url.includes('/auth/refresh')) {
          expect(url).toBe('https://birge-api.onrender.com/auth/refresh');
          expect(JSON.parse(opts.body)).toEqual({ refresh_token: 'native-refresh-1' });
          return {
            ok: true,
            status: 200,
            json: async () => ({
              access_token: 'native-access-2',
              csrf_token: 'csrf-tok',
              refresh_token: 'native-refresh-2',
            }),
          };
        }
        return {
          ok: true,
          status: 200,
          json: async () => ({ id: 9, name: 'Mobile', phone: '+996555000009', reviews: [] }),
        };
      });

      const user = await api.getCurrentUser();
      expect(user.id).toBe(9);
      expect(tokenStorage.get()).toBe('native-access-2');
      expect(tokenStorage.getNativeRefresh()).toBe('native-refresh-2');
    } finally {
      delete window.Capacitor;
      tokenStorage.clear();
    }
  });

  it('warms up backend directly via /health and retries sendCode after a 504 wake-up', async () => {
    const { resetWarmUpStateForTests } = await import('./api/client');
    resetWarmUpStateForTests();

    let sendCalls = 0;
    let healthCalls = 0;
    global.fetch = vi.fn(async (url) => {
      if (url.endsWith('/health')) {
        healthCalls += 1;
        return { ok: true, status: 200, json: async () => ({ status: 'ok' }) };
      }
      if (url.includes('/auth/send-code')) {
        sendCalls += 1;
        if (sendCalls === 1) {
          return { ok: false, status: 504, json: async () => ({ detail: 'Gateway Timeout' }) };
        }
        return { ok: true, status: 200, json: async () => ({ message: 'Запрос на отправку кода принят' }) };
      }
      throw new Error(`Unexpected fetch: ${url}`);
    });

    const result = await api.sendCode('+996555123456');
    expect(result).toEqual({ message: 'Запрос на отправку кода принят' });
    expect(healthCalls).toBe(1);
    expect(sendCalls).toBe(2);
  });

  it('forwards price_negotiable on createTrip and seats/price_negotiable on findMatches', async () => {
    tokenStorage.set('access-token');
    global.fetch = vi.fn(async (url, opts) => {
      if (url.endsWith('/trips/') && opts?.method === 'POST') {
        const sent = JSON.parse(opts.body);
        expect(sent.price_negotiable).toBe(true);
        expect(sent.price_per_seat).toBe(0);
        expect(sent.seats).toBe(2);
        return { ok: true, status: 200, json: async () => ({ id: 99, ...sent }) };
      }
      if (url.includes('/trips/matches')) {
        expect(url).toContain('seats=2');
        return {
          ok: true,
          status: 200,
          json: async () => ([
            {
              id: 12,
              user_id: 5,
              role: 'driver',
              origin: 'Асанбай',
              destination: 'ЦУМ',
              time: '09:00',
              seats: 3,
              seats_taken: 1,
              price_per_seat: 0,
              price_negotiable: true,
              user: { id: 5, name: 'Бакыт' },
            },
          ]),
        };
      }
      throw new Error(`Unexpected fetch: ${url}`);
    });

    await api.createTrip({
      role: 'passenger',
      origin: 'Асанбай',
      destination: 'ЦУМ',
      time: '09:00',
      seats: 2,
      price_per_seat: 150,
      price_negotiable: true,
    });
    const list = await api.findMatches(1, 'passenger', 'Асанбай', 'ЦУМ', '09:00', 2);
    expect(list).toHaveLength(1);
    expect(list[0].price_negotiable).toBe(true);
  });

  it('forwards pagination for findMatches', async () => {
    tokenStorage.set('access-token');
    global.fetch = vi.fn(async (url) => {
      if (url.includes('/trips/matches')) {
        expect(url).toContain('limit=100');
        expect(url).toContain('offset=100');
        return { ok: true, status: 200, json: async () => [] };
      }
      throw new Error(`Unexpected fetch: ${url}`);
    });

    await api.findMatches(
      1,
      'passenger',
      'Асанбай',
      'ЦУМ',
      '09:00',
      2,
      null,
      null,
      null,
      { limit: 100, offset: 100 },
    );
  });

  it('chunks checkRequestsStatuses batches over 50 IDs and reads X-Has-More on findMatches', async () => {
    tokenStorage.set('access-token');
    const ids = Array.from({ length: 75 }, (_, i) => i + 1);
    const seenCalls = [];
    global.fetch = vi.fn(async (url) => {
      seenCalls.push(url);
      if (url.includes('/trip-requests/statuses')) {
        const raw = new URL(url, 'http://localhost').searchParams.get('trip_ids') || '';
        const chunk = raw.split(',').filter(Boolean).map(Number);
        return {
          ok: true,
          status: 200,
          json: async () => ({ items: [{ trip_id: chunk[0], status: 'pending' }] }),
        };
      }
      if (url.includes('/trips/matches')) {
        return {
          ok: true,
          status: 200,
          headers: new Headers({ 'X-Has-More': 'false' }),
          json: async () => [],
        };
      }
      throw new Error(`Unexpected fetch: ${url}`);
    });

    const statuses = await api.checkRequestsStatuses(ids);
    expect(seenCalls.filter((u) => u.includes('/trip-requests/statuses'))).toHaveLength(2);
    expect(statuses).toEqual([
      { trip_id: 1, status: 'pending' },
      { trip_id: 51, status: 'pending' },
    ]);

    const matches = await api.findMatches(1, 'passenger', 'Джал', 'ЦУМ', '09:00', 1);
    expect(matches.hasMore).toBe(false);
    expect(seenCalls.at(-1)).toContain('limit=100');
  });

  it('forwards cursor pagination for trip inquiry messages', async () => {
    tokenStorage.set('access-token');
    global.fetch = vi.fn(async (url) => {
      if (url.includes('/trips/42/inquiries')) {
        expect(url).toContain('limit=25');
        expect(url).toContain('before_id=90');
        expect(url).toContain('asker_id=9');
        return {
          ok: true,
          status: 200,
          json: async () => ({ trip_id: 42, is_owner: true, threads: [] }),
        };
      }
      throw new Error(`Unexpected fetch: ${url}`);
    });

    await api.getTripInquiries(42, { limit: 25, beforeId: 90, askerId: 9 });
    expect(global.fetch).toHaveBeenCalledTimes(1);
  });

  it('rethrows errors from sendPanic so UI can localize 429 cooldown responses', async () => {
    tokenStorage.set('access-token');
    global.fetch = vi.fn(async () => ({
      ok: false,
      status: 429,
      json: async () => ({ detail: 'Too many requests' }),
    }));

    await expect(api.sendPanic(7)).rejects.toMatchObject({ status: 429 });
  });

  it('bounds logout network calls and preserves tokens created by a quick re-login', async () => {
    tokenStorage.set('old-access');
    let finishLogout;
    global.fetch = vi.fn((url) => {
      if (url.endsWith('/auth/logout')) {
        return new Promise((resolve) => {
          finishLogout = resolve;
        });
      }
      return Promise.resolve({ ok: true, status: 200, json: async () => ({}) });
    });

    const logoutPromise = api.logout();
    // Simulate a fast re-login occurring before /auth/logout completes.
    tokenStorage.setPair('new-access', 'new-csrf', undefined, { newSession: true });
    finishLogout({ ok: true, status: 200, json: async () => ({ ok: true }) });
    await logoutPromise;

    expect(tokenStorage.get()).toBe('new-access');
  });

  it('clears tokens when another request refreshes the session during logout', async () => {
    tokenStorage.setPair('old-access', 'csrf-token');
    let finishLogout;
    global.fetch = vi.fn((url, options = {}) => {
      if (url.endsWith('/auth/logout')) {
        return new Promise((resolve) => {
          finishLogout = resolve;
        });
      }
      if (url.endsWith('/users/me') && options.headers?.Authorization === 'Bearer old-access') {
        return Promise.resolve({ ok: false, status: 401, json: async () => ({}) });
      }
      if (url.includes('/auth/refresh')) {
        return Promise.resolve({
          ok: true,
          status: 200,
          json: async () => ({ access_token: 'refreshed-access', csrf_token: 'csrf-token' }),
        });
      }
      if (url.endsWith('/users/me')) {
        return Promise.resolve({
          ok: true,
          status: 200,
          json: async () => ({ id: 7, name: 'Тест', phone: '+996555000007', reviews: [] }),
        });
      }
      throw new Error(`Unexpected fetch: ${url}`);
    });

    const logoutPromise = api.logout();
    // A concurrent request refreshes the access token while logout is in flight.
    await api.getCurrentUser();
    expect(tokenStorage.get()).toBe('refreshed-access');
    const logoutCall = global.fetch.mock.calls.find(([url]) => url.endsWith('/auth/logout'));
    expect(logoutCall[1].headers['X-CSRF-Token']).toBe('csrf-token');

    finishLogout({ ok: true, status: 200, json: async () => ({ ok: true }) });
    await logoutPromise;

    expect(tokenStorage.get()).toBeNull();
    expect(tokenStorage.getCsrf()).toBeNull();
  });

  it('sends the CSRF header and native refresh token when logging out', async () => {
    window.Capacitor = { isNativePlatform: () => true };
    try {
      tokenStorage.setPair('expired-access', 'csrf-tok', 'native-refresh-1', { newSession: true });
      global.fetch = vi.fn(async (url, options = {}) => {
        if (url.endsWith('/auth/logout')) {
          expect(JSON.parse(options.body)).toEqual({ refresh_token: 'native-refresh-1' });
          expect(options.headers['X-CSRF-Token']).toBe('csrf-tok');
          expect(options.headers.Authorization).toBe('Bearer expired-access');
          return { ok: true, status: 200, json: async () => ({ ok: true }) };
        }
        throw new Error(`Unexpected fetch: ${url}`);
      });

      await api.logout();

      expect(tokenStorage.get()).toBeNull();
      expect(tokenStorage.getCsrf()).toBeNull();
      expect(tokenStorage.getNativeRefresh()).toBeNull();
    } finally {
      delete window.Capacitor;
    }
  });

  it('keeps the session and server detail when the current password is rejected', async () => {
    tokenStorage.setPair('access-token', 'csrf-token');
    const unauthorized = vi.fn();
    window.addEventListener('birge:unauthorized', unauthorized);
    global.fetch = vi.fn(async (url) => {
      if (url.endsWith('/auth/password') || url.endsWith('/auth/password/remove')) {
        return {
          ok: false,
          status: 400,
          json: async () => ({ detail: 'Неверный текущий пароль' }),
        };
      }
      throw new Error(`Unexpected fetch: ${url}`);
    });

    try {
      await expect(api.setBackupPassword('NewPass123', 'wrong'))
        .rejects.toMatchObject({ status: 400, message: 'Неверный текущий пароль' });
      await expect(api.removeBackupPassword('wrong'))
        .rejects.toMatchObject({ status: 400, message: 'Неверный текущий пароль' });
      expect(global.fetch).toHaveBeenCalledTimes(2);
      expect(tokenStorage.get()).toBe('access-token');
      expect(tokenStorage.getCsrf()).toBe('csrf-token');
      expect(unauthorized).not.toHaveBeenCalled();
    } finally {
      window.removeEventListener('birge:unauthorized', unauthorized);
    }
  });

  it('keeps the login error detail and session on a wrong backup password', async () => {
    tokenStorage.setPair('access-token', 'csrf-token');
    const unauthorized = vi.fn();
    window.addEventListener('birge:unauthorized', unauthorized);
    global.fetch = vi.fn(async (url) => {
      if (url.endsWith('/auth/login-password')) {
        return {
          ok: false,
          status: 401,
          json: async () => ({ detail: 'Неверный номер телефона или пароль' }),
        };
      }
      throw new Error(`Unexpected fetch: ${url}`);
    });

    try {
      await expect(api.loginWithPassword('+996555000007', 'wrong'))
        .rejects.toMatchObject({ status: 401, message: 'Неверный номер телефона или пароль' });
      expect(global.fetch).toHaveBeenCalledTimes(1);
      expect(tokenStorage.get()).toBe('access-token');
      expect(tokenStorage.getCsrf()).toBe('csrf-token');
      expect(unauthorized).not.toHaveBeenCalled();
    } finally {
      window.removeEventListener('birge:unauthorized', unauthorized);
    }
  });

  it('keeps the OAuth error detail and session when the provider token is rejected', async () => {
    tokenStorage.setPair('access-token', 'csrf-token');
    const unauthorized = vi.fn();
    window.addEventListener('birge:unauthorized', unauthorized);
    global.fetch = vi.fn(async (url) => {
      if (url.endsWith('/auth/oauth/google')) {
        return {
          ok: false,
          status: 401,
          json: async () => ({ detail: 'Недействительный токен входа' }),
        };
      }
      throw new Error(`Unexpected fetch: ${url}`);
    });

    try {
      await expect(api.loginWithProvider('google', 'bad-token'))
        .rejects.toMatchObject({ status: 401, message: 'Недействительный токен входа' });
      expect(global.fetch).toHaveBeenCalledTimes(1);
      expect(tokenStorage.get()).toBe('access-token');
      expect(tokenStorage.getCsrf()).toBe('csrf-token');
      expect(unauthorized).not.toHaveBeenCalled();
    } finally {
      window.removeEventListener('birge:unauthorized', unauthorized);
    }
  });

  it('keeps the session and OAuth link detail when the provider token is rejected', async () => {
    tokenStorage.setPair('access-token', 'csrf-token');
    const unauthorized = vi.fn();
    window.addEventListener('birge:unauthorized', unauthorized);
    global.fetch = vi.fn(async (url) => {
      if (url.endsWith('/auth/oauth/google/link')) {
        return {
          ok: false,
          status: 400,
          json: async () => ({ detail: 'Недействительный токен входа' }),
        };
      }
      throw new Error(`Unexpected fetch: ${url}`);
    });

    try {
      await expect(api.linkProvider('google', 'bad-token'))
        .rejects.toMatchObject({ status: 400, message: 'Недействительный токен входа' });
      expect(global.fetch).toHaveBeenCalledTimes(1);
      expect(tokenStorage.get()).toBe('access-token');
      expect(tokenStorage.getCsrf()).toBe('csrf-token');
      expect(unauthorized).not.toHaveBeenCalled();
    } finally {
      window.removeEventListener('birge:unauthorized', unauthorized);
    }
  });

  it('refreshes an expired access token before retrying an OAuth link', async () => {
    tokenStorage.setPair('expired-access', 'csrf-token');
    global.fetch = vi.fn(async (url, options = {}) => {
      if (url.endsWith('/auth/oauth/google/link')) {
        if (options.headers?.Authorization === 'Bearer expired-access') {
          return {
            ok: false,
            status: 401,
            json: async () => ({ detail: 'Invalid or expired token' }),
          };
        }
        return {
          ok: true,
          status: 200,
          json: async () => ({ linked: true, provider: 'google' }),
        };
      }
      if (url.includes('/auth/refresh')) {
        return {
          ok: true,
          status: 200,
          json: async () => ({ access_token: 'new-access', csrf_token: 'csrf-token' }),
        };
      }
      throw new Error(`Unexpected fetch: ${url}`);
    });

    await expect(api.linkProvider('google', 'good-token'))
      .resolves.toEqual({ linked: true, provider: 'google' });
    expect(tokenStorage.get()).toBe('new-access');
    expect(global.fetch).toHaveBeenCalledTimes(3);
  });

  it('rejects 200 text/html responses instead of returning { ok: true }', async () => {
    tokenStorage.set('access-token');
    global.fetch = vi.fn(async () => ({
      ok: true,
      status: 200,
      headers: { get: (k) => (k.toLowerCase() === 'content-type' ? 'text/html; charset=utf-8' : null) },
      json: async () => { throw new SyntaxError('Unexpected token <'); },
    }));

    await expect(api.getCurrentUser()).rejects.toThrow();
  });

  it('forwards caller AbortSignal to authFetch', async () => {
    const { authFetch } = await import('./api/client');
    tokenStorage.set('access-token');
    const caller = new AbortController();
    global.fetch = vi.fn((_url, init) => new Promise((_resolve, reject) => {
      init.signal.addEventListener('abort', () => {
        const err = new Error('Aborted');
        err.name = 'AbortError';
        reject(err);
      });
    }));

    const promise = authFetch('/trips/123', { signal: caller.signal });
    caller.abort();
    await expect(promise).rejects.toThrow();
  });

  it('merges live WS messages with later history reloads and backfills on reconnect', async () => {
    const sockets = [];
    const OriginalWS = global.WebSocket;
    class FakeWS {
      constructor(url) {
        this.url = url;
        this.readyState = 1;
        this.onopen = null;
        this.onmessage = null;
        this.onerror = null;
        this.onclose = null;
        sockets.push(this);
      }
      close() {
        this.readyState = 3;
      }
    }
    global.WebSocket = FakeWS;
    try {
      tokenStorage.set('eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiI3In0.sig');
      let historyCalls = 0;
      global.fetch = vi.fn(async (url) => {
        if (url.includes('/ws-ticket')) {
          return { ok: true, status: 200, json: async () => ({ ticket: 'ws-t1' }) };
        }
        if (url.includes('/messages')) {
          historyCalls += 1;
          return {
            ok: true,
            status: 200,
            json: async () => [{ id: 1, sender_id: 2, text: 'hello', timestamp: '10:00', sender: { name: 'A' } }],
          };
        }
        return { ok: true, status: 200, json: async () => ({}) };
      });

      const batches = [];
      const unsub = api.subscribeTripMessages(55, (msgs) => batches.push(msgs));
      await vi.waitFor(() => expect(sockets.length).toBe(1));
      await vi.waitFor(() => expect(historyCalls).toBe(1));

      // First open should not duplicate initial loadHistory; a second open should backfill.
      sockets[0].onopen?.();
      expect(historyCalls).toBe(1);

      // Start reconnect loadHistory(), THEN deliver live WS id=2 while request is in flight!
      let resolveHistory2;
      global.fetch = vi.fn((url) => {
        if (url.includes('/messages')) {
          historyCalls += 1;
          return new Promise((resolve) => {
            resolveHistory2 = () => resolve({
              ok: true,
              status: 200,
              json: async () => [{ id: 1, sender_id: 2, text: 'hello', timestamp: '10:00', sender: { name: 'A' } }],
            });
          });
        }
        return Promise.resolve({ ok: true, status: 200, json: async () => ({}) });
      });

      sockets[0].onopen?.();
      await vi.waitFor(() => expect(historyCalls).toBe(2));
      sockets[0].onmessage?.({
        data: JSON.stringify({ id: 2, sender_id: 2, sender_name: 'A', text: 'live', timestamp: '10:01' }),
      });
      resolveHistory2();
      await vi.waitFor(() => expect(batches[batches.length - 1].map((m) => m.id)).toEqual([1, 2]));
      unsub();
    } finally {
      global.WebSocket = OriginalWS;
    }
  });

  it('does not wake server or retry when caller aborts a retryOnWake request', async () => {
    const { authFetch } = await import('./api/client');
    tokenStorage.set('access-token');
    const caller = new AbortController();
    global.fetch = vi.fn((_url, init) => new Promise((_resolve, reject) => {
      init.signal.addEventListener('abort', () => {
        const err = new Error('Aborted');
        err.name = 'AbortError';
        reject(err);
      });
    }));

    const promise = authFetch('/trips/123', { retryOnWake: true, signal: caller.signal });
    caller.abort();
    await expect(promise).rejects.toThrow();
    expect(global.fetch).toHaveBeenCalledTimes(1);
  });

  it('drops deleted newest WS message after a history request started after it arrived', async () => {
    const sockets = [];
    const OriginalWS = global.WebSocket;
    class FakeWS {
      constructor(url) {
        this.url = url;
        this.readyState = 1;
        this.onopen = null;
        this.onmessage = null;
        this.onerror = null;
        this.onclose = null;
        sockets.push(this);
      }
      close() {
        this.readyState = 3;
      }
    }
    global.WebSocket = FakeWS;
    try {
      tokenStorage.set('eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiI3In0.sig');
      let historyCalls = 0;
      global.fetch = vi.fn(async (url) => {
        if (url.includes('/ws-ticket')) {
          return { ok: true, status: 200, json: async () => ({ ticket: 'ws-t2' }) };
        }
        if (url.includes('/messages')) {
          historyCalls += 1;
          return {
            ok: true,
            status: 200,
            json: async () => (
              historyCalls === 1
                ? [{ id: 1, sender_id: 2, text: 'hello', timestamp: '10:00', sender: { name: 'A' } }]
                : [{ id: 1, sender_id: 2, text: 'hello', timestamp: '10:00', sender: { name: 'A' } }]
            ),
          };
        }
        return { ok: true, status: 200, json: async () => ({}) };
      });

      const batches = [];
      const unsub = api.subscribeTripMessages(56, (msgs) => batches.push(msgs));
      await vi.waitFor(() => expect(sockets.length).toBe(1));
      await vi.waitFor(() => expect(historyCalls).toBe(1));

      // First open establishes connection; live message id=2 arrives.
      sockets[0].onopen?.();
      sockets[0].onmessage?.({
        data: JSON.stringify({ id: 2, sender_id: 2, sender_name: 'A', text: 'deleted-later', timestamp: '10:01' }),
      });
      expect(batches[batches.length - 1].map((m) => m.id)).toEqual([1, 2]);

      // Subsequent reconnect starts a NEW history snapshot that no longer contains id=2.
      sockets[0].onopen?.();
      await vi.waitFor(() => expect(historyCalls).toBe(2));
      await vi.waitFor(() => expect(batches[batches.length - 1].map((m) => m.id)).toEqual([1]));
      unsub();
    } finally {
      global.WebSocket = OriginalWS;
    }
  });
});
