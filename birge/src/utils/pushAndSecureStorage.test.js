import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest';

const { getVapidPublicKey, registerPushToken, unregisterPushToken } = vi.hoisted(() => ({
  getVapidPublicKey: vi.fn(),
  registerPushToken: vi.fn(),
  unregisterPushToken: vi.fn(),
}));

vi.mock('./api/chat', async () => {
  const actual = await vi.importActual('./api/chat');
  return {
    ...actual,
    safetyApi: {
      ...actual.safetyApi,
      getVapidPublicKey,
      registerPushToken,
      unregisterPushToken,
    },
  };
});

import {
  flushNativeSecureStorage,
  hydrateNativeRefreshToken,
  restoreSession,
  tokenStorage,
} from './api/client';
import {
  syncWebPushSubscription,
  unsubscribeWebPush,
  urlBase64ToUint8Array,
} from './push';

describe('BirgeSecureStorage native refresh storage', () => {
  const originalCapacitor = window.Capacitor;

  beforeEach(() => {
    localStorage.clear();
    tokenStorage.clear();
  });

  afterEach(() => {
    tokenStorage.clear();
    window.Capacitor = originalCapacitor;
    vi.restoreAllMocks();
  });

  test('stores refresh token in BirgeSecureStorage without keeping localStorage copy and serializes clear', async () => {
    const store = new Map();
    let releaseFirstSet;
    const firstSetGate = new Promise((resolve) => {
      releaseFirstSet = resolve;
    });
    const plugin = {
      get: vi.fn(async ({ key }) => ({ value: store.get(key) ?? null })),
      set: vi.fn(async ({ key, value }) => {
        await firstSetGate;
        store.set(key, value);
      }),
      remove: vi.fn(async ({ key }) => { store.delete(key); }),
    };
    window.Capacitor = {
      isNativePlatform: () => true,
      getPlatform: () => 'android',
      Plugins: { BirgeSecureStorage: plugin },
    };

    tokenStorage.setPair('access-1', 'csrf-1', 'native-refresh-1');
    // Immediately clear while set() is still pending -> serialized queue must execute remove() AFTER set().
    tokenStorage.clear();
    releaseFirstSet();
    await flushNativeSecureStorage();

    expect(plugin.set).toHaveBeenCalledWith({
      key: 'birge_native_refresh_token',
      value: 'native-refresh-1',
    });
    expect(plugin.remove).toHaveBeenCalledWith({ key: 'birge_native_refresh_token' });
    expect(store.has('birge_native_refresh_token')).toBe(false);
    expect(localStorage.getItem('birge_native_refresh_token')).toBeNull();

    // Simulate cold restart where RAM is empty but secure plugin holds the token.
    store.set('birge_native_refresh_token', 'native-refresh-restarted');
    const hydrated = await hydrateNativeRefreshToken();
    expect(hydrated).toBe('native-refresh-restarted');
    expect(tokenStorage.getNativeRefresh()).toBe('native-refresh-restarted');
  });

  test('migrates legacy localStorage native token into BirgeSecureStorage on restoreSession', async () => {
    const store = new Map();
    const plugin = {
      get: vi.fn(async ({ key }) => ({ value: store.get(key) ?? null })),
      set: vi.fn(async ({ key, value }) => { store.set(key, value); }),
      remove: vi.fn(async ({ key }) => { store.delete(key); }),
    };
    window.Capacitor = {
      isNativePlatform: () => true,
      getPlatform: () => 'android',
      Plugins: { BirgeSecureStorage: plugin },
    };

    localStorage.setItem('birge_native_refresh_token', 'legacy-plain-refresh');
    const fetchMock = vi.fn(async () => ({
      ok: true,
      status: 200,
      json: async () => ({
        access_token: 'new-access',
        csrf_token: 'new-csrf',
        refresh_token: 'rotated-refresh',
      }),
    }));
    vi.stubGlobal('fetch', fetchMock);

    const restored = await restoreSession();
    expect(restored).toBe(true);
    expect(plugin.set).toHaveBeenCalledWith({
      key: 'birge_native_refresh_token',
      value: 'legacy-plain-refresh',
    });
    expect(localStorage.getItem('birge_native_refresh_token')).toBeNull();
    expect(tokenStorage.get()).toBe('new-access');
  });
});

describe('Web Push VAPID subscription lifecycle', () => {
  const originalNotification = window.Notification;
  const originalServiceWorker = navigator.serviceWorker;
  const originalPushManager = window.PushManager;

  beforeEach(() => {
    getVapidPublicKey.mockReset();
    registerPushToken.mockReset();
    unregisterPushToken.mockReset();
  });

  afterEach(() => {
    Object.defineProperty(window, 'Notification', { value: originalNotification, configurable: true });
    Object.defineProperty(navigator, 'serviceWorker', { value: originalServiceWorker, configurable: true });
    Object.defineProperty(window, 'PushManager', { value: originalPushManager, configurable: true });
  });

  test('urlBase64ToUint8Array decodes unpadded URL-safe base64 VAPID keys', () => {
    const bytes = urlBase64ToUint8Array('AQID_w');
    expect(Array.from(bytes)).toEqual([1, 2, 3, 255]);
  });

  test('subscribes via PushManager and registers with backend when VAPID is enabled', async () => {
    const fakeSub = {
      endpoint: 'https://fcm.googleapis.com/fcm/send/sub-123',
      toJSON: () => ({
        endpoint: 'https://fcm.googleapis.com/fcm/send/sub-123',
        keys: { p256dh: 'B'.repeat(87), auth: 'A'.repeat(22) },
      }),
    };
    const pushManager = {
      getSubscription: vi.fn(async () => null),
      subscribe: vi.fn(async () => fakeSub),
    };
    Object.defineProperty(window, 'Notification', {
      value: { permission: 'granted' },
      configurable: true,
    });
    Object.defineProperty(window, 'PushManager', {
      value: function PushManager() {},
      configurable: true,
    });
    Object.defineProperty(navigator, 'serviceWorker', {
      value: { ready: Promise.resolve({ pushManager }) },
      configurable: true,
    });

    getVapidPublicKey.mockResolvedValue({ enabled: true, public_key: 'AQID_w' });
    registerPushToken.mockResolvedValue({ ok: true, subscribed: true });
    unregisterPushToken.mockResolvedValue({ ok: true, subscribed: false });

    const res = await syncWebPushSubscription();
    expect(res).toEqual({
      subscribed: true,
      endpoint: 'https://fcm.googleapis.com/fcm/send/sub-123',
    });
    expect(pushManager.subscribe).toHaveBeenCalledTimes(1);
    expect(registerPushToken).toHaveBeenCalledWith({
      endpoint: 'https://fcm.googleapis.com/fcm/send/sub-123',
      keys: { p256dh: 'B'.repeat(87), auth: 'A'.repeat(22) },
    });

    pushManager.getSubscription.mockResolvedValueOnce(fakeSub);
    await unsubscribeWebPush();
    expect(unregisterPushToken).toHaveBeenCalledWith('https://fcm.googleapis.com/fcm/send/sub-123');
  });

  test('unsubscribeWebPush does not hang when no service worker is registered', async () => {
    Object.defineProperty(window, 'PushManager', {
      value: function PushManager() {},
      configurable: true,
    });
    Object.defineProperty(navigator, 'serviceWorker', {
      value: {
        getRegistration: vi.fn(async () => null),
        ready: new Promise(() => {}),
      },
      configurable: true,
    });

    await expect(unsubscribeWebPush()).resolves.toBeUndefined();
    expect(unregisterPushToken).not.toHaveBeenCalled();
  });
});
