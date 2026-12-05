import { safetyApi } from './api/chat';
import { isNativeApp } from './platform';

let syncInFlight = null;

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
