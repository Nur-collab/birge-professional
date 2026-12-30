import {
  authFetch,
  flushNativeSecureStorage,
  restoreSession,
  tokenStorage,
  warmUpServer,
} from './client';
import { closeActiveChatSocket } from './chat';
import { unsubscribePushNotifications } from '../push';

function persistSessionTokens(data) {
  if (data?.access_token) {
    tokenStorage.setPair(data.access_token, data.csrf_token, data.refresh_token, {
      newSession: true,
    });
  }
  return data;
}

export const authApi = {
  warmUpServer,

  sendCode: async (phone) => {
    return authFetch('/auth/send-code', {
      method: 'POST',
      body: JSON.stringify({ phone }),
      retryOnWake: true,
    });
  },

  verifyCode: async (phone, code, name = '') => {
    const data = await authFetch('/auth/verify-code', {
      method: 'POST',
      body: JSON.stringify({ phone, code, ...(name ? { name } : {}) }),
    });
    return persistSessionTokens(data);
  },

  loginWithPassword: async (phone, password) => {
    const data = await authFetch('/auth/login-password', {
      method: 'POST',
      body: JSON.stringify({ phone, password }),
      retryOnWake: true,
    });
    return persistSessionTokens(data);
  },

  setBackupPassword: async (newPassword, currentPassword = '') => {
    return authFetch('/auth/password', {
      method: 'POST',
      body: JSON.stringify({
        new_password: newPassword,
        ...(currentPassword ? { current_password: currentPassword } : {}),
      }),
    });
  },

  removeBackupPassword: async (currentPassword) => {
    return authFetch('/auth/password/remove', {
      method: 'POST',
      body: JSON.stringify({ current_password: currentPassword }),
    });
  },

  loginWithProvider: async (provider, idToken) => {
    const data = await authFetch(`/auth/oauth/${provider}`, {
      method: 'POST',
      body: JSON.stringify({ id_token: idToken }),
      retryOnWake: true,
    });
    return persistSessionTokens(data);
  },

  linkProvider: async (provider, idToken) => {
    return authFetch(`/auth/oauth/${provider}/link`, {
      method: 'POST',
      body: JSON.stringify({ id_token: idToken }),
    });
  },

  unlinkProvider: async (provider) => {
    return authFetch(`/auth/oauth/${provider}/link`, { method: 'DELETE' });
  },

  getLinkedProviders: async () => {
    return authFetch('/auth/oauth/linked');
  },

  exchangeLoginCode: async (code) => {
    const data = await authFetch('/auth/exchange-code', {
      method: 'POST',
      body: JSON.stringify({ code }),
      retryOnWake: true,
    });
    return persistSessionTokens(data);
  },

  createTelegramChallenge: async () => {
    return authFetch('/auth/telegram-challenge', {
      method: 'POST',
      retryOnWake: true,
    });
  },

  getTelegramChallengeStatus: async (challengeId, verifier) => {
    return authFetch('/auth/telegram-challenge/status', {
      method: 'POST',
      body: JSON.stringify({
        challenge_id: challengeId,
        verifier,
      }),
    });
  },

  completeTelegramChallenge: async (challengeId, verifier, name = '') => {
    const data = await authFetch('/auth/telegram-challenge/complete', {
      method: 'POST',
      body: JSON.stringify({
        challenge_id: challengeId,
        verifier,
        ...(name ? { name } : {}),
      }),
    });
    return persistSessionTokens(data);
  },

  restoreSession,

  requestLoginCode: async () => {
    return authFetch('/auth/login-code', { method: 'POST' });
  },

  logout: async () => {
    const logoutSessionEpoch = tokenStorage.getSessionEpoch();
    const csrf = tokenStorage.getCsrf();
    const nativeRefresh = tokenStorage.getNativeRefresh();
    const LOGOUT_TIMEOUT_MS = 5000;
    let pushTimer;
    const boundedPushUnsub = Promise.race([
      Promise.resolve().then(() => unsubscribePushNotifications()),
      new Promise((resolve) => {
        pushTimer = setTimeout(resolve, LOGOUT_TIMEOUT_MS);
      }),
    ]).finally(() => clearTimeout(pushTimer));

    // Run push cleanup and server revoke concurrently with a short cap so logout never hangs.
    // The server can revoke by refresh cookie/native refresh token even when access expired.
    await Promise.allSettled([
      boundedPushUnsub,
      authFetch('/auth/logout', {
        method: 'POST',
        timeoutMs: LOGOUT_TIMEOUT_MS,
        ...(csrf ? { headers: { 'X-CSRF-Token': csrf } } : {}),
        ...(nativeRefresh ? { body: JSON.stringify({ refresh_token: nativeRefresh }) } : {}),
      }, false),
    ]);

    // Never wipe credentials or sockets created by a quick re-login while /auth/logout was in flight.
    // A routine token refresh does not change sessionEpoch, so it cannot keep old tokens alive.
    if (tokenStorage.getSessionEpoch() === logoutSessionEpoch) {
      tokenStorage.clear();
      await flushNativeSecureStorage();
      closeActiveChatSocket();
    }
  },
};
