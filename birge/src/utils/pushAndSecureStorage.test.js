import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest';

const {
  getVapidPublicKey,
  registerPushToken,
  unregisterPushToken,
  registerNativePushToken,
  unregisterNativePushToken,
  pushMockState,
} = vi.hoisted(() => ({
  getVapidPublicKey: vi.fn(),
  registerPushToken: vi.fn(),
  unregisterPushToken: vi.fn(),
  registerNativePushToken: vi.fn(),
  unregisterNativePushToken: vi.fn(),
  pushMockState: {
    listeners: new Map(),
    createChannel: vi.fn(async () => {}),
    checkPermissions: vi.fn(async () => ({ receive: 'granted' })),
    requestPermissions: vi.fn(async () => ({ receive: 'granted' })),
    register: vi.fn(async () => {}),
    addListener: vi.fn(),
  },
}));

pushMockState.addListener.mockImplementation(async (eventName, cb) => {
  pushMockState.listeners.set(eventName, cb);
  return { remove: vi.fn(async () => {}) };
});

vi.mock('@capacitor/push-notifications', () => ({
  PushNotifications: {
    createChannel: pushMockState.createChannel,
    checkPermissions: pushMockState.checkPermissions,
    requestPermissions: pushMockState.requestPermissions,
    register: pushMockState.register,
    addListener: pushMockState.addListener,
  },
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
      registerNativePushToken,
      unregisterNativePushToken,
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
  syncNativePushSubscription,
  syncWebPushSubscription,
  unsubscribeNativePush,
  unsubscribeWebPush,
  urlBase64ToUint8Array,
} from './push';
import { loadTrip, saveTrip } from './tripStorage';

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

describe('Native Capacitor FCM Push lifecycle', () => {
  const originalCapacitor = window.Capacitor;

  beforeEach(() => {
    localStorage.clear();
    registerNativePushToken.mockReset();
    unregisterNativePushToken.mockReset();
    pushMockState.listeners.clear();
    pushMockState.createChannel.mockClear();
    pushMockState.checkPermissions.mockClear();
    pushMockState.requestPermissions.mockClear();
    pushMockState.register.mockClear();
  });

  afterEach(() => {
    window.Capacitor = originalCapacitor;
    vi.restoreAllMocks();
  });

  test('skips PushNotifications.register cleanly when Firebase is not configured in APK', async () => {
    window.Capacitor = {
      isNativePlatform: () => true,
      getPlatform: () => 'android',
      Plugins: {
        BirgePushBridge: {
          isFirebaseConfigured: vi.fn(async () => ({ configured: false })),
        },
      },
    };

    const res = await syncNativePushSubscription();
    expect(res).toEqual({ subscribed: false, reason: 'firebase_not_configured' });
    expect(pushMockState.register).not.toHaveBeenCalled();
  });

  test('registers FCM token, emits deep link on tap, and unregisters token on logout', async () => {
    window.Capacitor = {
      isNativePlatform: () => true,
      getPlatform: () => 'android',
      Plugins: {
        BirgePushBridge: {
          isFirebaseConfigured: vi.fn(async () => ({ configured: true })),
        },
      },
    };
    registerNativePushToken.mockResolvedValue({ ok: true, subscribed: true });
    unregisterNativePushToken.mockResolvedValue({ ok: true, subscribed: false });

    const res = await syncNativePushSubscription();
    expect(res).toEqual({ subscribed: true });
    expect(pushMockState.createChannel).toHaveBeenCalledWith(expect.objectContaining({ id: 'birge_trips' }));
    expect(pushMockState.register).toHaveBeenCalledTimes(1);

    const onRegistration = pushMockState.listeners.get('registration');
    expect(typeof onRegistration).toBe('function');
    const fcmToken = 'fcm-token-value-' + 'x'.repeat(32);
    onRegistration({ value: fcmToken });
    expect(registerNativePushToken).toHaveBeenCalledWith({ token: fcmToken, platform: 'android' });

    // Routine 15-minute access token refresh updates authEpoch without breaking
    // the active FCM session epoch.
    registerNativePushToken.mockClear();
    tokenStorage.setPair('new-access', 'new-csrf', 'new-refresh');
    onRegistration({ value: fcmToken });
    expect(registerNativePushToken).toHaveBeenCalledWith({ token: fcmToken, platform: 'android' });

    const navEvents = [];
    const onNav = (e) => navEvents.push(e.detail?.path);
    window.addEventListener('birge:push-navigate', onNav);
    try {
      const onAction = pushMockState.listeners.get('pushNotificationActionPerformed');
      onAction({ notification: { data: { url: '/trips/42' } } });
      expect(navEvents).toEqual(['/trips/42']);
    } finally {
      window.removeEventListener('birge:push-navigate', onNav);
    }

    await unsubscribeNativePush();
    expect(unregisterNativePushToken).toHaveBeenCalledWith(fcmToken);

    // Delayed registration callback after logout must not re-register the device.
    registerNativePushToken.mockClear();
    onRegistration({ value: 'delayed-' + fcmToken });
    expect(registerNativePushToken).not.toHaveBeenCalled();
  });

  test('skips iOS native push registration safely until iOS Firebase bridge is configured', async () => {
    window.Capacitor = {
      isNativePlatform: () => true,
      getPlatform: () => 'ios',
      Plugins: {},
    };

    const res = await syncNativePushSubscription();
    expect(res).toEqual({ subscribed: false, reason: 'firebase_not_configured' });
    expect(pushMockState.register).not.toHaveBeenCalled();
  });

  test('scopes active trip storage by userId and strips transient hydrated flag on persist', () => {
    saveTrip({ id: 99, origin: 'ЦУМ', hydrated: true }, 101);
    expect(loadTrip(101)?.id).toBe(99);
    expect(loadTrip(101)?.hydrated).toBeUndefined();
    expect(loadTrip(202)).toBeNull();
    expect(localStorage.getItem('birge_active_trip')).toBeNull();
  });
});
