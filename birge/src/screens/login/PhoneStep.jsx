import React, { useEffect, useState } from 'react';
import {
  AlertCircle,
  ArrowRight,
  CheckCircle2,
  Clock,
  ExternalLink,
  Eye,
  EyeOff,
  KeyRound,
  Loader2,
  Send,
} from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { api } from '../../utils/api';
import { isNativeApp, openExternalUrl } from '../../utils/platform';
import {
  BOT_URL,
  KyrgyzstanFlag,
  clearStoredFlow,
  formatLocalPhone,
  mapAuthError,
} from './authFlowStorage';

export default function PhoneStep({
  authMode: authModeProp,
  onAuthModeChange,
  initialPhone,
  initialTgOpened,
  onNext,
  onStartTelegram,
  onVerified,
}) {
  const { t } = useTranslation();
  const [localAuthMode, setLocalAuthMode] = useState('code');
  const authMode = authModeProp ?? localAuthMode;
  const setAuthMode = (nextMode) => {
    setLocalAuthMode(nextMode);
    onAuthModeChange?.(nextMode);
  };
  const [phone, setPhone] = useState(() => formatLocalPhone(initialPhone));
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [tgOpened, setTgOpened] = useState(Boolean(initialTgOpened));
  const [loading, setLoading] = useState(false);
  const [tgLoading, setTgLoading] = useState(false);
  const [slowWakeHint, setSlowWakeHint] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    if (!loading && !tgLoading) {
      setSlowWakeHint(false);
      return undefined;
    }
    const timer = setTimeout(() => setSlowWakeHint(true), 4000);
    return () => clearTimeout(timer);
  }, [loading, tgLoading]);

  const handleTelegramLogin = async () => {
    setTgLoading(true);
    setError('');
    try {
      const challenge = await api.createTelegramChallenge();
      onStartTelegram(challenge);
    } catch (err) {
      console.error('[PhoneStep][Telegram]', err);
      setError(mapAuthError(err.message, t) || t('auth.error_tg_create'));
    } finally {
      setTgLoading(false);
    }
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    const digits = phone.replace(/\D/g, '');
    if (digits.length !== 9) {
      setError(t('auth.error_invalid_phone'));
      return;
    }
    if (authMode === 'password' && !password) {
      setError(t('auth.error_password_required'));
      return;
    }
    setLoading(true);
    setError('');

    try {
      const fullPhone = `+996${digits}`;
      if (authMode === 'password') {
        const data = await api.loginWithPassword(fullPhone, password);
        const user = data?.user || await api.getCurrentUser();
        if (!user) {
          throw new Error(t('auth.error_load_profile'));
        }
        clearStoredFlow();
        onVerified?.(user);
      } else {
        await api.sendCode(fullPhone);
        onNext(fullPhone, tgOpened);
      }
    } catch (err) {
      console.error('[PhoneStep]', err);
      setError(
        mapAuthError(err.message, t)
        || (authMode === 'password' ? t('auth.error_password_invalid') : t('auth.error_send_code'))
      );
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="login-step">
      <div className="login-step-header">
        <h1 className="login-title">{t('auth.login_title')}</h1>
        <p className="login-desc">
          {t('auth.login_desc')}
        </p>
      </div>

      <button
        type="button"
        className="tg-primary-btn"
        onClick={handleTelegramLogin}
        disabled={tgLoading || loading}
        aria-busy={tgLoading}
      >
        <span className="tg-primary-icon" aria-hidden="true">
          {tgLoading ? <Loader2 size={18} className="spin" /> : <Send size={18} />}
        </span>
        <span className="tg-primary-copy">
          <span className="tg-primary-title">
            {t('auth.tg_quick_btn')}
          </span>
          <span className="tg-primary-sub">
            {t('auth.tg_quick_sub')}
          </span>
        </span>
        <ArrowRight size={17} className="tg-primary-arrow" aria-hidden="true" />
      </button>

      <div className="auth-divider" role="separator">
        <span>{t(authMode === 'password' ? 'auth.or_phone_password' : 'auth.or_phone_code')}</span>
      </div>

      <div className="auth-mode-tabs" role="tablist" aria-label={t('auth.other_login_method')}>
        <button
          type="button"
          role="tab"
          aria-selected={authMode === 'code'}
          className={`auth-mode-tab ${authMode === 'code' ? 'is-active' : ''}`}
          onClick={() => { setError(''); setAuthMode('code'); }}
        >
          <Send size={14} aria-hidden="true" />
          <span>{t('auth.mode_code')}</span>
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={authMode === 'password'}
          className={`auth-mode-tab ${authMode === 'password' ? 'is-active' : ''}`}
          onClick={() => { setError(''); setAuthMode('password'); }}
        >
          <KeyRound size={14} aria-hidden="true" />
          <span>{t('auth.mode_password')}</span>
        </button>
      </div>

      <form onSubmit={handleSubmit} className="login-form">
        <div className="field-group">
          <label className="input-label" htmlFor="login-phone">{t('auth.phone_number')}</label>
          <div className={`phone-input-wrap ${error ? 'has-error' : ''}`}>
            <div className="phone-prefix-pill">
              <KyrgyzstanFlag />
              <span className="prefix-code">+996</span>
            </div>
            <input
              id="login-phone"
              type="tel"
              inputMode="tel"
              autoComplete="tel-national"
              enterKeyHint={authMode === 'password' ? 'next' : 'send'}
              value={phone}
              onChange={(e) => { setError(''); setPhone(formatLocalPhone(e.target.value)); }}
              placeholder="555 123 456"
              className="phone-native-input"
              aria-invalid={error ? 'true' : 'false'}
              aria-describedby={error ? 'login-phone-error' : (authMode === 'code' ? 'login-phone-prereq' : 'login-password-hint')}
            />
          </div>
        </div>

        {authMode === 'password' && (
          <div className="field-group">
            <label className="input-label" htmlFor="login-password">{t('auth.password_label')}</label>
            <div className={`password-input-wrap ${error ? 'has-error' : ''}`}>
              <input
                id="login-password"
                type={showPassword ? 'text' : 'password'}
                autoComplete="current-password"
                enterKeyHint="done"
                value={password}
                onChange={(e) => { setError(''); setPassword(e.target.value); }}
                placeholder={t('auth.password_placeholder')}
                className="password-native-input"
              />
              <button
                type="button"
                className="password-toggle-btn"
                onClick={() => setShowPassword((prev) => !prev)}
                aria-label={showPassword ? t('auth.password_hide') : t('auth.password_show')}
                aria-pressed={showPassword}
              >
                {showPassword ? <EyeOff size={16} aria-hidden="true" /> : <Eye size={16} aria-hidden="true" />}
              </button>
            </div>
            <p id="login-password-hint" className="auth-password-hint">
              {t('auth.password_hint')}
            </p>
          </div>
        )}

        {slowWakeHint && !error && (
          <div className="delivery-notice" role="status">
            <Clock size={15} aria-hidden="true" />
            <span>{t('auth.waking_server')}</span>
          </div>
        )}

        {error && (
          <div className="auth-error-banner" id="login-phone-error" role="alert">
            <AlertCircle size={15} aria-hidden="true" />
            <span>{error}</span>
          </div>
        )}

        {authMode === 'code' && (
          <div
            id="login-phone-prereq"
            className={`tg-prereq-card ${tgOpened ? 'is-confirmed' : ''}`}
          >
            <div className="tg-prereq-head">
              {tgOpened ? (
                <CheckCircle2 size={16} className="tg-prereq-icon" aria-hidden="true" />
              ) : (
                <AlertCircle size={16} className="tg-prereq-icon" aria-hidden="true" />
              )}
              <span className="tg-prereq-title">
                {tgOpened
                  ? t('auth.prereq_opened_title')
                  : t('auth.prereq_title')}
              </span>
            </div>
            <p className="tg-prereq-text">
              {tgOpened
                ? t('auth.prereq_opened_desc')
                : t('auth.prereq_desc')}
            </p>
            <a
              href={BOT_URL}
              target="_blank"
              rel="noopener noreferrer"
              className="tg-prereq-link"
              onClick={(e) => {
                setTgOpened(true);
                if (isNativeApp()) {
                  e.preventDefault();
                  void openExternalUrl(BOT_URL);
                }
              }}
            >
              <Send size={13} aria-hidden="true" />
              <span>{tgOpened ? t('auth.open_bot_again') : t('auth.open_bot_first')}</span>
              <ExternalLink size={12} aria-hidden="true" />
            </a>
          </div>
        )}

        <button
          type="submit"
          className="primary-btn submit-btn"
          disabled={loading || tgLoading || phone.replace(/\D/g, '').length < 9 || (authMode === 'password' && !password)}
          aria-busy={loading}
        >
          {loading ? (
            <>
              <Loader2 size={18} className="spin" aria-hidden="true" />
              <span className="sr-only">
                {authMode === 'password' ? t('auth.password_logging_in') : t('auth.sending_code')}
              </span>
            </>
          ) : (
            <>
              <span>{authMode === 'password' ? t('auth.password_login_btn') : t('auth.get_code')}</span>
              <ArrowRight size={17} aria-hidden="true" />
            </>
          )}
        </button>
      </form>
    </div>
  );
}
