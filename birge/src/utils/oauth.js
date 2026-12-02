// Third-party sign-in helpers.
// The buttons render only when the deployment provides the public client ids;
// without them nothing changes in the login screen.
const googleClientId = (import.meta.env.VITE_GOOGLE_CLIENT_ID || '').trim();
const appleClientId = (import.meta.env.VITE_APPLE_CLIENT_ID || '').trim();

export const oauthConfig = {
  google: { enabled: Boolean(googleClientId), clientId: googleClientId },
  apple: { enabled: Boolean(appleClientId), clientId: appleClientId },
};

export const oauthAnyEnabled = oauthConfig.google.enabled || oauthConfig.apple.enabled;

let googleScriptPromise = null;
let appleScriptPromise = null;
// GIS keeps a single global configuration: calling initialize() again replaces
// the credential callback for every mounted button. The app mounts only one
// OAuthButtons screen at a time (login or Settings), so initialize once and
// swap the active handler on mount/unmount.
let googleInitialized = false;
let googleCredentialHandler = null;

function removeScript(id) {
  if (typeof document !== 'undefined') document.getElementById(id)?.remove();
}

function loadScript(src, id) {
  if (typeof document === 'undefined') return Promise.reject(new Error('no_document'));

  const existing = document.getElementById(id);
  if (existing) {
    if (existing.dataset.loaded === 'true') return Promise.resolve();
    // A tag without the success marker may be a failed/aborted attempt or an
    // element left by an older bundle. It is not proof that the provider
    // global exists, so replace it instead of resolving. This also keeps a
    // failed load retryable without a full page reload.
    existing.remove();
  }

  return new Promise((resolve, reject) => {
    const el = document.createElement('script');
    el.src = src;
    el.async = true;
    el.defer = true;
    el.id = id;
    el.onload = () => {
      el.dataset.loaded = 'true';
      resolve();
    };
    el.onerror = () => {
      el.remove();
      reject(new Error('script_load_failed'));
    };
    document.head.appendChild(el);
  });
}

export function loadGoogleIdentity() {
  if (!oauthConfig.google.enabled) return Promise.reject(new Error('not_configured'));
  if (!googleScriptPromise) {
    googleScriptPromise = loadScript(
      'https://accounts.google.com/gsi/client',
      'birge-google-gsi',
    )
      .then(() => {
        if (typeof window !== 'undefined' && window.google?.accounts?.id) return;
        removeScript('birge-google-gsi');
        throw new Error('script_not_initialized');
      })
      .catch((error) => {
        googleScriptPromise = null;
        throw error;
      });
  }
  return googleScriptPromise;
}

export function initializeGoogleIdentity(clientId, onCredential) {
  if (typeof window === 'undefined' || !window.google?.accounts?.id) return false;

  googleCredentialHandler = onCredential;
  if (googleInitialized) return true;

  window.google.accounts.id.initialize({
    client_id: clientId,
    callback: (response) => { googleCredentialHandler?.(response); },
    ux_mode: 'popup',
  });
  googleInitialized = true;
  return true;
}

export function releaseGoogleCredentialHandler(handler) {
  if (googleCredentialHandler === handler) googleCredentialHandler = null;
}

export function loadAppleIdentity() {
  if (!oauthConfig.apple.enabled) return Promise.reject(new Error('not_configured'));
  if (!appleScriptPromise) {
    appleScriptPromise = loadScript(
      'https://appleid.cdn-apple.com/appleauth/static/jsapi/appleid/1/en_US/appleid.auth.js',
      'birge-apple-auth',
    )
      .then(() => {
        if (typeof window !== 'undefined' && window.AppleID?.auth) return;
        removeScript('birge-apple-auth');
        throw new Error('script_not_initialized');
      })
      .catch((error) => {
        appleScriptPromise = null;
        throw error;
      });
  }
  return appleScriptPromise;
}
