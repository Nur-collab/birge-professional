import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest';

// Must run before utils/oauth is evaluated, otherwise Google looks disabled.
vi.hoisted(() => {
  vi.stubEnv('VITE_GOOGLE_CLIENT_ID', 'test-google-client');
  vi.stubEnv('VITE_APPLE_CLIENT_ID', '');
});

import { loadGoogleIdentity } from './oauth';

const scriptId = 'birge-google-gsi';

function currentScript() {
  return document.getElementById(scriptId);
}

describe('loadGoogleIdentity', () => {
  beforeEach(() => {
    currentScript()?.remove();
    delete window.google;
  });

  afterEach(() => {
    currentScript()?.remove();
    delete window.google;
  });

  test('retries after a failed load and after a missing provider global', async () => {
    const failedLoad = loadGoogleIdentity();
    const failedScript = currentScript();
    expect(failedScript).not.toBeNull();

    failedScript.dispatchEvent(new Event('error'));
    await expect(failedLoad).rejects.toThrow('script_load_failed');
    expect(currentScript()).toBeNull();

    const secondLoad = loadGoogleIdentity();
    const secondScript = currentScript();
    expect(secondScript).not.toBe(failedScript);

    secondScript.dispatchEvent(new Event('load'));
    await expect(secondLoad).rejects.toThrow('script_not_initialized');
    expect(currentScript()).toBeNull();

    window.google = { accounts: { id: {} } };
    const thirdLoad = loadGoogleIdentity();
    const thirdScript = currentScript();
    expect(thirdScript).not.toBeNull();

    thirdScript.dispatchEvent(new Event('load'));
    await expect(thirdLoad).resolves.toBeUndefined();
    expect(thirdScript.dataset.loaded).toBe('true');
  });
});
