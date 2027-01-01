import React, { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { api } from '../utils/api';
import { isNativeApp } from '../utils/platform';
import {
  initializeGoogleIdentity,
  loadAppleIdentity,
  loadGoogleIdentity,
  releaseGoogleCredentialHandler,
  oauthConfig,
} from '../utils/oauth';

/**
 * Renders nothing unless VITE_GOOGLE_CLIENT_ID / VITE_APPLE_CLIENT_ID are set.
 * The provider SDK returns a signed ID token; the backend verifies it, so the
 * browser never decides which account it is.
 *
 * mode="login"  — exchanges the token for a Birge session (default);
 * mode="link"   — attaches the identity to the already signed-in account.
 */
export default function OAuthButtons({
  onLoggedIn = (_data) => {},
  mode = 'login',
  onLinked = (_provider) => {},
  providers = ['google', 'apple'],
}) {
  const { t } = useTranslation();
  const googleSlotRef = useRef(null);
  const googleReadyRef = useRef(false);
  const lastGoogleThemeRef = useRef(null);
  const [error, setError] = useState('');
  const [googleLoadFailed, setGoogleLoadFailed] = useState(false);
  const [googleAttempt, setGoogleAttempt] = useState(0);
  const [busy, setBusy] = useState(false);
  const isLink = mode === 'link';
  const native = isNativeApp();
  // GIS/Apple JS popups use web redirect origins rejected inside Capacitor WebViews.
  const showGoogle = !native && oauthConfig.google.enabled && providers.includes('google');
  const showApple = !native && oauthConfig.apple.enabled && providers.includes('apple');

  const renderGoogleButton = () => {
    if (!googleSlotRef.current || !window.google?.accounts?.id?.renderButton) return;
    const isDark = document.documentElement.getAttribute('data-theme') === 'dark';
    const theme = isDark ? 'filled_black' : 'outline';
    googleSlotRef.current.innerHTML = '';
    const slotWidth = Math.floor(googleSlotRef.current.clientWidth || 320);
    const buttonWidth = Math.min(400, Math.max(200, slotWidth));
    window.google.accounts.id.renderButton(googleSlotRef.current, {
      type: 'standard',
      theme,
      size: 'large',
      text: 'continue_with',
      shape: 'pill',
      width: buttonWidth,
    });
    lastGoogleThemeRef.current = theme;
  };

  const finish = async (provider, idToken) => {
    if (!idToken) {
      setError(t('auth.oauth_error'));
      return;
    }
    setBusy(true);
    setError('');
    try {
      if (isLink) {
        await api.linkProvider(provider, idToken);
        onLinked?.(provider);
        return;
      }
      const data = await api.loginWithProvider(provider, idToken);
      if (data?.user) onLoggedIn?.(data.user);
      else setError(t('auth.oauth_error'));
    } catch (e) {
      setError(e?.message || t('auth.oauth_error'));
    } finally {
      setBusy(false);
    }
  };

  useEffect(() => {
    if (!showGoogle) return undefined;
    let cancelled = false;
    googleReadyRef.current = false;
    lastGoogleThemeRef.current = null;
    setError('');
    setGoogleLoadFailed(false);
    const onCredential = (response) => { void finish('google', response?.credential); };

    const observer = new MutationObserver(() => {
      if (cancelled || !googleReadyRef.current) return;
      const nextTheme = document.documentElement.getAttribute('data-theme') === 'dark'
        ? 'filled_black'
        : 'outline';
      if (nextTheme !== lastGoogleThemeRef.current) {
        renderGoogleButton();
      }
    });

    loadGoogleIdentity()
      .then(() => {
        if (cancelled || !googleSlotRef.current) return;
        if (!initializeGoogleIdentity(oauthConfig.google.clientId, onCredential)) {
          setGoogleLoadFailed(true);
          setError(t('auth.oauth_error'));
          return;
        }
        googleReadyRef.current = true;
        renderGoogleButton();
        observer.observe(document.documentElement, {
          attributes: true,
          attributeFilter: ['data-theme'],
        });
      })
      .catch(() => {
        if (cancelled) return;
        setGoogleLoadFailed(true);
        setError(t('auth.oauth_error'));
      });
    return () => {
      cancelled = true;
      googleReadyRef.current = false;
      observer.disconnect();
      releaseGoogleCredentialHandler(onCredential);
    };
    // Re-run only when this provider is shown again (e.g. after unlink).
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [showGoogle, googleAttempt]);

  const retryGoogleLoad = () => {
    setGoogleLoadFailed(false);
    setError('');
    setGoogleAttempt((attempt) => attempt + 1);
  };

  const handleApple = async () => {
    setBusy(true);
    setError('');
    try {
      await loadAppleIdentity();
      window.AppleID.auth.init({
        clientId: oauthConfig.apple.clientId,
        scope: 'name email',
        redirectURI: window.location.origin,
        usePopup: true,
      });
      const response = await window.AppleID.auth.signIn();
      await finish('apple', response?.authorization?.id_token);
    } catch (e) {
      // Closing the Apple popup is a normal user action, not an error.
      if (e?.error !== 'popup_closed_by_user') setError(t('auth.oauth_error'));
    } finally {
      setBusy(false);
    }
  };

  if (!showGoogle && !showApple) return null;

  return (
    <div className={`oauth-block${isLink ? ' oauth-block-link' : ''}`}>
      {!isLink && (
        <div className="oauth-divider" aria-hidden="true">
          <span>{t('auth.oauth_or')}</span>
        </div>
      )}

      {showGoogle && (
        <div className="oauth-google-slot" ref={googleSlotRef} />
      )}

      {showApple && (
        <button
          type="button"
          className="oauth-apple-btn"
          onClick={handleApple}
          disabled={busy}
        >
          <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true" focusable="false">
            <path
              fill="currentColor"
              d="M11.2 8.5c0-1.4.8-2.4 2-3-.6-.9-1.5-1.4-2.7-1.5-1.1 0-1.9.6-2.5.6-.7 0-1.5-.6-2.5-.6C4.1 4.1 2.8 5 2.1 6.4c-1.4 2.5-.4 6.2 1 8.2.7 1 1.5 2 2.6 1.9 1-.1 1.4-.7 2.6-.7s1.6.7 2.6.7c1.1 0 1.8-.9 2.5-1.9.8-1.1 1.1-2.2 1.1-2.3-.1 0-2.3-.9-2.3-3.3zM9.5 2.9c.6-.7.9-1.7.8-2.7-.9.1-1.9.6-2.5 1.3-.5.6-.9 1.6-.8 2.5 1 .1 2-.5 2.5-1.1z"
            />
          </svg>
          <span>{busy ? t('auth.oauth_wait') : t('auth.oauth_apple')}</span>
        </button>
      )}

      {error && (
        <div className="oauth-error" role="alert">
          <span>{error}</span>
          {showGoogle && googleLoadFailed && (
            <button type="button" className="oauth-retry-btn" onClick={retryGoogleLoad} disabled={busy}>
              {t('common.retry')}
            </button>
          )}
        </div>
      )}
    </div>
  );
}
