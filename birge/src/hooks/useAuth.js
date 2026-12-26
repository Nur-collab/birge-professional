import { useCallback, useEffect, useRef, useState } from 'react';
import { api, takeLoginCodeFromUrl, tokenStorage } from '../utils/api';
import { requestNotificationPermissionSafely } from '../utils/platform';
import { syncPushNotifications } from '../utils/push';
import { loadTrip, saveTrip } from '../utils/tripStorage';

const TERMINAL_TRIP_STATUSES = new Set(['completed', 'cancelled', 'passenger_cancelled']);

const isConfirmedActiveRes = (res) => Boolean(
  res?.found && (
    res.driver_id != null
    || res.status === 'matched'
    || res.status === 'in_progress'
  )
);

export default function useAuth({ setActiveTrip = null, clearActiveTrip }) {
  const [isLoggedIn, setIsLoggedIn] = useState(false);
  const [authLoading, setAuthLoading] = useState(true);
  const [authError, setAuthError] = useState(false);
  const [authRetry, setAuthRetry] = useState(0);
  const [currentUser, setCurrentUser] = useState(null);
  const [orphanedTrip, setOrphanedTrip] = useState(null);
  // StrictMode runs the auth effect twice. The first run removes ?code= from
  // the URL, so the second run must await the same exchange instead of
  // treating the session as empty.
  const loginCodeExchangeRef = useRef(null);

  // Инициализация авторизации по JWT-токену.
  // Сетевая ошибка НЕ должна разлогинивать: токен остаётся, показываем retry.
  useEffect(() => {
    let cancelled = false;

    const initAuth = async () => {
      setAuthError(false);

      // Magic links carry a one-time code, never an access token.
      const loginCode = takeLoginCodeFromUrl();
      if (loginCode) {
        loginCodeExchangeRef.current = api.exchangeLoginCode(loginCode)
          .catch(() => null);
      }
      const exchange = loginCodeExchangeRef.current;
      if (exchange) {
        await exchange;
        loginCodeExchangeRef.current = null;
        // The first StrictMode pass is already superseded by the second one.
        if (cancelled) return;
      }

      // Access token is memory-only, so a reload must restore the session
      // from the HttpOnly refresh cookie before deciding to show the login.
      let restored = Boolean(tokenStorage.get());
      if (!restored) {
        try {
          restored = await api.restoreSession();
        } catch (e) {
          if (cancelled) return;
          // Do not sign out on a cold Render / network error.
          setAuthError(true);
          setAuthLoading(false);
          return;
        }
        if (cancelled) return;
      }
      if (!restored) {
        setAuthLoading(false);
        setIsLoggedIn(false);
        setCurrentUser(null);
        saveTrip(null);
        clearActiveTrip();
        return;
      }
      try {
        const profile = await api.getCurrentUser();
        if (cancelled) return;
        if (profile) {
          setCurrentUser(profile);
          setIsLoggedIn(true);
          requestNotificationPermissionSafely();
          void syncPushNotifications();
          const rawStored = loadTrip();
          const storedTrip = loadTrip(profile.id);
          if (rawStored && !storedTrip && typeof clearActiveTrip === 'function') {
            clearActiveTrip();
          }
          if (!storedTrip) {
            try {
              const activeRes = await api.getActiveTrip();
              if (!cancelled && activeRes?.found) {
                if (isConfirmedActiveRes(activeRes) && typeof setActiveTrip === 'function') {
                  setActiveTrip({
                    ...activeRes,
                    id: activeRes.trip_id,
                    isDriver: Boolean(activeRes.is_driver ?? activeRes.role === 'driver'),
                    storageUserId: profile.id,
                  });
                } else {
                  setOrphanedTrip(activeRes);
                }
              }
            } catch (_) {
              // Активная поездка не критична для входа.
            }
          } else if (storedTrip.id && typeof api.getTrip === 'function') {
            api.getTrip(storedTrip.id)
              .then((fresh) => {
                if (cancelled) return;
                if (fresh && TERMINAL_TRIP_STATUSES.has(fresh.status)) {
                  saveTrip(null);
                  clearActiveTrip();
                } else if (fresh && typeof setActiveTrip === 'function') {
                  setActiveTrip({ ...fresh, hydrated: true, storageUserId: profile.id });
                }
              })
              .catch((err) => {
                if (!cancelled && (Number(err?.status) === 404 || Number(err?.status) === 403)) {
                  saveTrip(null);
                  clearActiveTrip();
                }
              });
          }
        } else {
          tokenStorage.clear();
          setIsLoggedIn(false);
          setCurrentUser(null);
        }
      } catch (e) {
        if (cancelled) return;
        if (e.status === 401 || e.status === 403) {
          tokenStorage.clear();
          setIsLoggedIn(false);
          setCurrentUser(null);
        } else {
          setAuthError(true);
        }
      } finally {
        if (!cancelled) setAuthLoading(false);
      }
    };

    initAuth();

    const handleUnauthorized = () => {
      setIsLoggedIn(false);
      setCurrentUser(null);
      saveTrip(null);
      clearActiveTrip();
    };

    window.addEventListener('birge:unauthorized', handleUnauthorized);
    return () => {
      cancelled = true;
      window.removeEventListener('birge:unauthorized', handleUnauthorized);
    };
  }, [authRetry, setActiveTrip, clearActiveTrip]);

  const handleLoggedIn = (user) => {
    if (!user) return;
    const loginSessionEpoch = tokenStorage.getSessionEpoch?.() ?? tokenStorage.getEpoch?.();
    const isStaleSession = () => (
      loginSessionEpoch != null
      && (tokenStorage.getSessionEpoch?.() ?? tokenStorage.getEpoch?.()) !== loginSessionEpoch
    );
    setAuthError(false);
    setOrphanedTrip(null);
    setCurrentUser(user);
    setIsLoggedIn(true);
    requestNotificationPermissionSafely();
    void syncPushNotifications();
    const rawStored = loadTrip();
    const ownStored = loadTrip(user.id);
    if (rawStored && !ownStored && typeof clearActiveTrip === 'function') {
      clearActiveTrip();
    }
    if (!ownStored) {
      api.getActiveTrip().then((res) => {
        if (isStaleSession() || !res?.found) return;
        if (isConfirmedActiveRes(res) && typeof setActiveTrip === 'function') {
          setActiveTrip({
            ...res,
            id: res.trip_id,
            isDriver: Boolean(res.is_driver ?? res.role === 'driver'),
            storageUserId: user.id,
          });
        } else {
          setOrphanedTrip(res);
        }
      }).catch(() => {});
    } else if (ownStored.id && typeof api.getTrip === 'function') {
      api.getTrip(ownStored.id)
        .then((fresh) => {
          if (isStaleSession()) return;
          if (fresh && TERMINAL_TRIP_STATUSES.has(fresh.status)) {
            saveTrip(null);
            clearActiveTrip();
          } else if (fresh && typeof setActiveTrip === 'function') {
            setActiveTrip({ ...fresh, hydrated: true, storageUserId: user.id });
          }
        })
        .catch((err) => {
          if (isStaleSession()) return;
          if (Number(err?.status) === 404 || Number(err?.status) === 403) {
            saveTrip(null);
            clearActiveTrip();
          }
        });
    }
  };

  const resetLocalAuthState = useCallback(() => {
    saveTrip(null);
    setCurrentUser(null);
    clearActiveTrip();
    setOrphanedTrip(null);
    setIsLoggedIn(false);
  }, [clearActiveTrip]);

  const handleLogout = async () => {
    // Do not make the UI wait for the network: local logout is immediate.
    resetLocalAuthState();
    await api.logout();
  };

  const handleAccountDeleted = useCallback(() => {
    resetLocalAuthState();
  }, [resetLocalAuthState]);

  const retryAuth = useCallback(() => {
    setAuthLoading(true);
    setAuthRetry((n) => n + 1);
  }, []);

  return {
    isLoggedIn,
    authLoading,
    authError,
    currentUser,
    setCurrentUser,
    orphanedTrip,
    setOrphanedTrip,
    handleLoggedIn,
    handleLogout,
    handleAccountDeleted,
    retryAuth,
  };
}
