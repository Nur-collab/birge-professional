import { isNativeApp } from './platform';
import { consumePendingPushNavigate } from './push';

const KNOWN_DEEP_LINK_PREFIXES = ['/trips/', '/matches', '/feed', '/scheduled', '/profile', '/settings', '/history'];

/** @type {(event: { canGoBack?: boolean }) => boolean} */
const noopBackButton = () => false;

/**
 * Extracts a safe in-app route path from a custom-scheme or Universal Link URL.
 */
export function parseDeepLinkPath(rawUrl) {
  if (!rawUrl || typeof rawUrl !== 'string') return null;
  try {
    const parsed = new URL(rawUrl);
    // Custom scheme e.g. birge://trips/42 -> host is "trips", pathname is "/42"
    let candidate = parsed.pathname || '/';
    if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:' && parsed.host) {
      candidate = `/${parsed.host}${candidate === '/' ? '' : candidate}`;
    }
    if (KNOWN_DEEP_LINK_PREFIXES.some((prefix) => candidate.startsWith(prefix))) {
      return candidate;
    }
  } catch {
    // Ignore malformed URLs.
  }
  return null;
}

/**
 * Attaches Capacitor native listeners (Android hardware Back button, Keyboard show/hide,
 * Deep Links) when running inside an iOS/Android shell. No-op in normal web browsers.
 */
export function initMobileLifecycle({
  onKeyboardChange = (_open) => {},
  onBackButton = noopBackButton,
  onDeepLink = (_url) => {},
} = {}) {
  if (!isNativeApp() || typeof document === 'undefined') {
    return () => {};
  }

  document.documentElement.classList.add('native-app');
  let disposed = false;
  const handles = [];
  const addManagedListener = async (target, eventName, handler) => {
    const handle = await target.addListener(eventName, handler);
    if (disposed) {
      await handle.remove();
      return null;
    }
    handles.push(handle);
    return handle;
  };
  const handlePushNavigate = (event) => {
    const path = event?.detail?.path;
    if (typeof path === 'string' && path.startsWith('/')) {
      onDeepLink?.(path);
    }
  };
  window.addEventListener('birge:push-navigate', handlePushNavigate);

  const pendingPushPath = consumePendingPushNavigate();
  if (pendingPushPath) {
    onDeepLink?.(pendingPushPath);
  }

  const setup = async () => {
    try {
      const { Keyboard } = await import('@capacitor/keyboard');
      if (disposed) return;
      await addManagedListener(Keyboard, 'keyboardWillShow', () => onKeyboardChange?.(true));
      if (disposed) return;
      await addManagedListener(Keyboard, 'keyboardWillHide', () => onKeyboardChange?.(false));
      if (disposed) return;
      // Android emits only the Did* variants; iOS emits both, so the extra
      // listeners are harmless there.
      await addManagedListener(Keyboard, 'keyboardDidShow', () => onKeyboardChange?.(true));
      if (disposed) return;
      await addManagedListener(Keyboard, 'keyboardDidHide', () => onKeyboardChange?.(false));
    } catch {
      // Keyboard plugin unavailable in web fallback.
    }

    try {
      const { App } = await import('@capacitor/app');
      if (disposed) return;
      await addManagedListener(App, 'backButton', ({ canGoBack }) => {
        const handled = onBackButton?.({ canGoBack });
        if (!handled) {
          void App.minimizeApp().catch(() => {});
        }
      });
      if (disposed) return;
      await addManagedListener(App, 'appUrlOpen', ({ url }) => {
        const path = parseDeepLinkPath(url);
        if (path) onDeepLink?.(path);
      });
      if (!disposed && typeof App.getLaunchUrl === 'function') {
        const launched = await App.getLaunchUrl().catch(() => null);
        const launchPath = !disposed ? parseDeepLinkPath(launched?.url) : null;
        if (launchPath) onDeepLink?.(launchPath);
      }
    } catch {
      // App plugin unavailable in web fallback.
    }
  };

  void setup();

  return () => {
    disposed = true;
    window.removeEventListener('birge:push-navigate', handlePushNavigate);
    document.documentElement.classList.remove('native-app');
    for (const handle of handles) {
      void Promise.resolve(handle?.remove?.()).catch(() => {});
    }
  };
}

/**
 * Hides the native Capacitor splash screen once initial auth hydration finishes.
 */
export async function hideSplashScreenSafely() {
  if (!isNativeApp()) return;
  try {
    const { SplashScreen } = await import('@capacitor/splash-screen');
    await SplashScreen.hide({ fadeOutDuration: 180 });
  } catch {
    // SplashScreen plugin unavailable outside native container.
  }
}
