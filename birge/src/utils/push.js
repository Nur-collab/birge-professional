import { safetyApi } from './api/chat';
import { getSessionEpoch } from './api/client';
import { isNativeApp } from './platform';

const NATIVE_FCM_TOKEN_KEY = 'birge_native_push_token';
const ANDROID_PUSH_CHANNEL_ID = 'birge_trips';
const ALLOWED_PUSH_URL_PREFIXES = ['/trips/', '/matches', '/feed', '/scheduled', '/profile', '/settings', '/history'];

let syncInFlight = null;
let nativeSyncInFlight = null;
let nativeListenersRegistered = false;
let currentNativeToken = '';
let activeSyncEpoch = -1;
let pendingPushNavigatePath = null;

/**
 * Return and clear any push tap deep-link buffered before UI lifecycle attached.
 */
export function consumePendingPushNavigate() {
  const path = pendingPushNavigatePath;
  pendingPushNavigatePath = null;
  return path;
}

/**
 * Resolve an active ServiceWorkerRegistration without hanging forever if no SW
 * is registered (the spec's `navigator.serviceWorker.ready` never rejects).
 * @param {number} timeoutMs
 */
async function getSwRegistrationSafe(timeoutMs) {
  if (typeof navigator === 'undefined' || !('serviceWorker' in navigator)) {
    return null;
  }
  const sw = navigator.serviceWorker;
  if (!sw) return null;

  if (typeof sw.getRegistration === 'function') {
    const existing = await sw.getRegistration().catch(() => null);
    if (existing) return existing;
    if (!sw.ready) return null;
  }

  if (!sw.ready) return null;
  let timerId = null;
  try {
    return await Promise.race([
      sw.ready.catch(() => null),
      new Promise((resolve) => {
        timerId = setTimeout(() => resolve(null), timeoutMs);
      }),
    ]);
  } finally {
    if (timerId !== null) clearTimeout(timerId);
  }
}

/**
 * Convert a URL-safe base64 VAPID public key string into a Uint8Array for PushManager.subscribe.
 * @param {string} base64String
 * @returns {Uint8Array<ArrayBuffer>}
 */
export function urlBase64ToUint8Array(base64String) {
  const padding = '='.repeat((4 - (base64String.length % 4)) % 4);
  const base64 = (base64String + padding).replace(/-/g, '+').replace(/_/g, '/');
  const raw = atob(base64);
  const buffer = new ArrayBuffer(raw.length);
  const output = new Uint8Array(buffer);
  for (let i = 0; i < raw.length; i += 1) {
    output[i] = raw.charCodeAt(i);
  }
  return output;
}

function serializeSubscription(sub) {
  if (!sub) return null;
  if (typeof sub.toJSON === 'function') {
    return sub.toJSON();
  }
  return {
    endpoint: sub.endpoint,
    keys: sub.keys,
  };
}

/**
 * Register or refresh the browser's W3C Web Push subscription with the backend when
 * Notification permission has already been granted and VAPID keys are configured.
 */
export async function syncWebPushSubscription() {
  if (isNativeApp() || typeof window === 'undefined' || typeof navigator === 'undefined') {
    return { subscribed: false, reason: 'unsupported' };
  }
  if (!('serviceWorker' in navigator) || !('PushManager' in window)) {
    return { subscribed: false, reason: 'no_push_manager' };
  }
  if (!window.Notification || window.Notification.permission !== 'granted') {
    return { subscribed: false, reason: 'permission_not_granted' };
  }
  if (syncInFlight) return syncInFlight;

  syncInFlight = (async () => {
    try {
      const vapid = await safetyApi.getVapidPublicKey();
      if (!vapid?.enabled || !vapid.public_key) {
        return { subscribed: false, reason: 'vapid_disabled' };
      }

      const registration = await getSwRegistrationSafe(2500);
      if (!registration?.pushManager) {
        return { subscribed: false, reason: 'no_registration' };
      }

      let sub = await registration.pushManager.getSubscription();
      if (!sub) {
        sub = await registration.pushManager.subscribe({
          userVisibleOnly: true,
          applicationServerKey: urlBase64ToUint8Array(vapid.public_key),
        });
      }

      const json = serializeSubscription(sub);
      if (!json?.endpoint || !json?.keys?.p256dh || !json?.keys?.auth) {
        return { subscribed: false, reason: 'invalid_subscription' };
      }
      await safetyApi.registerPushToken({
        endpoint: json.endpoint,
        keys: {
          p256dh: json.keys.p256dh,
          auth: json.keys.auth,
        },
      });
      return { subscribed: true, endpoint: json.endpoint };
    } catch {
      return { subscribed: false, reason: 'sync_failed' };
    } finally {
      syncInFlight = null;
    }
  })();

  return syncInFlight;
}

/**
 * Remove the active browser Web Push subscription on logout so shared devices do not
 * receive notifications for a signed-out user. Bounded so missing SW never hangs logout.
 */
export async function unsubscribeWebPush() {
  if (isNativeApp() || typeof window === 'undefined' || typeof navigator === 'undefined') {
    return;
  }
  if (!('serviceWorker' in navigator) || !('PushManager' in window)) {
    return;
  }
  try {
    const registration = await getSwRegistrationSafe(300);
    const sub = await registration?.pushManager?.getSubscription?.();
    if (!sub?.endpoint) return;
    await safetyApi.unregisterPushToken(sub.endpoint).catch(() => {});
  } catch {
    // Logout must stay resilient if SW/PushManager is unavailable.
  }
}

function getNativePlatform() {
  if (typeof window === 'undefined') return 'android';
  const raw = window.Capacitor?.getPlatform?.();
  return raw === 'ios' ? 'ios' : 'android';
}

function getStoredNativeToken() {
  if (currentNativeToken) return currentNativeToken;
  try {
    return localStorage.getItem(NATIVE_FCM_TOKEN_KEY) || '';
  } catch {
    return '';
  }
}

function setStoredNativeToken(token) {
  currentNativeToken = token || '';
  try {
    if (currentNativeToken) {
      localStorage.setItem(NATIVE_FCM_TOKEN_KEY, currentNativeToken);
    } else {
      localStorage.removeItem(NATIVE_FCM_TOKEN_KEY);
    }
  } catch {
    // Storage may be restricted.
  }
}

function sanitizePushUrl(rawUrl) {
  if (!rawUrl || typeof rawUrl !== 'string') return null;
  const trimmed = rawUrl.trim();
  if (trimmed === '/') return '/';
  if (ALLOWED_PUSH_URL_PREFIXES.some((prefix) => trimmed.startsWith(prefix))) {
    return trimmed;
  }
  return null;
}

async function isFirebaseMessagingReady() {
  if (typeof window === 'undefined') return false;
  const bridge = window.Capacitor?.Plugins?.BirgePushBridge;
  if (bridge && typeof bridge.isFirebaseConfigured === 'function') {
    try {
      const res = await bridge.isFirebaseConfigured();
      return Boolean(res?.configured);
    } catch {
      return false;
    }
  }
  // iOS has no BirgePushBridge / GoogleService-Info.plist / APNs-FCM wiring yet;
  // avoid sending raw APNs hex tokens to an FCM-only backend.
  return false;
}

/**
 * Register or refresh the native Capacitor PushNotifications (FCM/APNs) device token.
 */
export async function syncNativePushSubscription() {
  if (!isNativeApp() || typeof window === 'undefined') {
    return { subscribed: false, reason: 'not_native' };
  }
  if (nativeSyncInFlight) return nativeSyncInFlight;
  const syncEpoch = getSessionEpoch();
  activeSyncEpoch = syncEpoch;

  nativeSyncInFlight = (async () => {
    try {
      if (!(await isFirebaseMessagingReady())) {
        return { subscribed: false, reason: 'firebase_not_configured' };
      }
      if (getSessionEpoch() !== syncEpoch || activeSyncEpoch < 0) {
        return { subscribed: false, reason: 'auth_changed' };
      }

      const { PushNotifications } = await import('@capacitor/push-notifications');
      const platform = getNativePlatform();

      if (platform === 'android' && typeof PushNotifications.createChannel === 'function') {
        await PushNotifications.createChannel({
          id: ANDROID_PUSH_CHANNEL_ID,
          name: 'Поездки и заявки Бирге',
          description: 'Уведомления о заявках, подтверждениях и сообщениях',
          importance: 4,
          visibility: 1,
          vibration: true,
        }).catch(() => {});
      }

      let perm = await PushNotifications.checkPermissions();
      if (perm?.receive === 'prompt' || perm?.receive === 'prompt-with-rationale') {
        perm = await PushNotifications.requestPermissions();
      }
      if (perm?.receive !== 'granted') {
        return { subscribed: false, reason: 'permission_denied' };
      }
      if (getSessionEpoch() !== syncEpoch || activeSyncEpoch < 0) {
        return { subscribed: false, reason: 'auth_changed' };
      }

      if (!nativeListenersRegistered) {
        nativeListenersRegistered = true;
        await PushNotifications.addListener('registration', (tokenData) => {
          const value = tokenData?.value;
          if (!value || activeSyncEpoch < 0 || getSessionEpoch() !== activeSyncEpoch) return;
          setStoredNativeToken(value);
          void safetyApi.registerNativePushToken({ token: value, platform: getNativePlatform() }).catch(() => {});
        });
        await PushNotifications.addListener('registrationError', (err) => {
          console.warn('[Push] Native registration error:', err?.error || 'unknown');
        });
        await PushNotifications.addListener('pushNotificationActionPerformed', (action) => {
          const route = sanitizePushUrl(action?.notification?.data?.url);
          if (route && typeof window !== 'undefined') {
            pendingPushNavigatePath = route;
            window.dispatchEvent(new CustomEvent('birge:push-navigate', { detail: { path: route } }));
          }
        });
      }

      await PushNotifications.register();
      return { subscribed: true };
    } catch {
      return { subscribed: false, reason: 'native_push_failed' };
    } finally {
      nativeSyncInFlight = null;
    }
  })();

  return nativeSyncInFlight;
}

/**
 * Unregister the stored native FCM/APNs device token on logout.
 */
export async function unsubscribeNativePush() {
  if (!isNativeApp() || typeof window === 'undefined') return;
  activeSyncEpoch = -1;
  const token = getStoredNativeToken();
  setStoredNativeToken('');
  if (!token) return;
  try {
    await safetyApi.unregisterNativePushToken(token).catch(() => {});
  } catch {
    // Logout must not block on push cleanup.
  }
}

/**
 * Sync push notifications for either native Capacitor apps (FCM/APNs) or browsers (Web Push).
 */
export async function syncPushNotifications() {
  if (isNativeApp()) {
    return syncNativePushSubscription();
  }
  return syncWebPushSubscription();
}

/**
 * Clean up active push registration on sign-out for the current runtime.
 */
export async function unsubscribePushNotifications() {
  if (isNativeApp()) {
    await unsubscribeNativePush();
    return;
  }
  await unsubscribeWebPush();
}
