import { afterEach, describe, expect, test, vi } from 'vitest';
import { hideSplashScreenSafely, initMobileLifecycle, parseDeepLinkPath } from './mobileLifecycle';

describe('mobileLifecycle utilities', () => {
  afterEach(() => {
    vi.unstubAllEnvs();
    document.documentElement.classList.remove('native-app');
  });

  test('parseDeepLinkPath extracts safe app paths from custom schemes and web URLs', () => {
    expect(parseDeepLinkPath('birge://trips/42')).toBe('/trips/42');
    expect(parseDeepLinkPath('birge://matches')).toBe('/matches');
    expect(parseDeepLinkPath('https://birge-professional.vercel.app/feed')).toBe('/feed');
    expect(parseDeepLinkPath('https://birge-professional.vercel.app/scheduled')).toBe('/scheduled');
    expect(parseDeepLinkPath('https://birge-professional.vercel.app/profile')).toBe('/profile');
  });

  test('parseDeepLinkPath rejects unknown paths and malformed URLs', () => {
    expect(parseDeepLinkPath('https://evil.example/unknown')).toBeNull();
    expect(parseDeepLinkPath('javascript:alert(1)')).toBeNull();
    expect(parseDeepLinkPath('')).toBeNull();
    expect(parseDeepLinkPath(null)).toBeNull();
  });

  test('initMobileLifecycle and hideSplashScreenSafely safely no-op in regular browsers', async () => {
    vi.stubEnv('VITE_NATIVE_APP', 'false');
    const cleanup = initMobileLifecycle({
      onKeyboardChange: vi.fn(),
      onBackButton: vi.fn(),
      onDeepLink: vi.fn(),
    });
    expect(typeof cleanup).toBe('function');
    expect(document.documentElement.classList.contains('native-app')).toBe(false);
    await expect(hideSplashScreenSafely()).resolves.toBeUndefined();
    cleanup();
  });
});
