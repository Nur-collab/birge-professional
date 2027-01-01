import React, { useEffect, useRef, useState } from 'react';
import {
  AlertCircle,
  ArrowRight,
  Clock,
  Loader2,
  Send,
  ShieldCheck,
  Users,
} from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { api } from '../utils/api';
import { isNativeApp, openExternalUrl } from '../utils/platform';
import OAuthButtons from '../components/OAuthButtons';
import CodeStep from './login/CodeStep';
import PhoneStep from './login/PhoneStep';
import TelegramChallengeStep from './login/TelegramChallengeStep';
import { mapAuthError, readStoredFlow, writeStoredFlow } from './login/authFlowStorage';
import './login/login.css';

export default function Login({ onLoggedIn, onRegisterBackHandler = null }) {
  const { t } = useTranslation();
  const initialFlow = useRef(readStoredFlow());
  const [step, setStep] = useState(() => {
    const saved = initialFlow.current?.step;
    if (saved === 'telegram' || saved === 'code' || saved === 'phone_form') return saved;
    return 'method';
  });
  const [authMode, setAuthMode] = useState('code');
  const [phone, setPhone] = useState(() => initialFlow.current?.phone || '');
  const [tgOpened, setTgOpened] = useState(() => Boolean(initialFlow.current?.tgOpened));
  const [challenge, setChallenge] = useState(() => initialFlow.current?.challenge || null);
  const [tgLoading, setTgLoading] = useState(false);
  const [tgSlowHint, setTgSlowHint] = useState(false);
  const [tgError, setTgError] = useState('');

  const handleBackToMethod = () => {
    setChallenge(null);
    setTgError('');
    setStep('method');
  };

  const handleBackToPhoneForm = () => {
    setChallenge(null);
    setTgError('');
    setStep('phone_form');
  };

  useEffect(() => {
    if (typeof onRegisterBackHandler !== 'function') return undefined;
    if (step === 'method') {
      onRegisterBackHandler(null);
      return undefined;
    }
    onRegisterBackHandler(() => {
      if (step === 'code') {
        handleBackToPhoneForm();
      } else {
        handleBackToMethod();
      }
      return true;
    });
    return () => onRegisterBackHandler(null);
  }, [step, onRegisterBackHandler]);

  useEffect(() => {
    writeStoredFlow({ step, phone, tgOpened, challenge });
  }, [step, phone, tgOpened, challenge]);

  // Wake the free Render API while the user picks a sign-in method.
  useEffect(() => {
    void api.warmUpServer?.();
  }, []);

  useEffect(() => {
    if (!tgLoading) {
      setTgSlowHint(false);
      return undefined;
    }
    const timer = setTimeout(() => setTgSlowHint(true), 4000);
    return () => clearTimeout(timer);
  }, [tgLoading]);

  const handleStartTelegram = (challengeData) => {
    const expiresAt = Date.now() + (Number(challengeData?.expires_in || 300) * 1000);
    const stored = { ...challengeData, expiresAt };
    setChallenge(stored);
    setStep('telegram');
    if (challengeData?.telegram_url) {
      void openExternalUrl(challengeData.telegram_url);
    }
  };

  const handleTelegramLogin = async () => {
    if (tgLoading) return;
    setTgLoading(true);
    setTgError('');
    try {
      const challengeData = await api.createTelegramChallenge();
      handleStartTelegram(challengeData);
    } catch (err) {
      console.error('[Login][Telegram]', err);
      setTgError(mapAuthError(err.message, t) || t('auth.error_tg_create'));
    } finally {
      setTgLoading(false);
    }
  };

  const restartInFlightRef = useRef(false);

  const handleRestartTelegram = async () => {
    if (restartInFlightRef.current) return;
    restartInFlightRef.current = true;
    try {
      const challengeData = await api.createTelegramChallenge();
      handleStartTelegram(challengeData);
    } catch {
      // Keep the current expired step intact so user can retry cleanly.
    } finally {
      restartInFlightRef.current = false;
    }
  };

  const showProgress = step === 'telegram' || step === 'code';
  const progressLabel = step === 'telegram' ? 'Telegram' : t('auth.progress_confirm');

  return (
    <main className="login-screen">
      <aside className="login-brand-panel" aria-label={t('auth.brand_about_aria')}>
        <div className="login-brand-lockup">
          <span className="auth-logo-badge" aria-hidden="true">B</span>
          <span>
            <span className="login-brand-lockup-title">BIRGE</span>
            <span className="login-brand-lockup-sub">{t('app.brand_subtitle')}</span>
          </span>
        </div>

        <div className="login-brand-copy">
          <p className="login-eyebrow">{t('auth.brand_eyebrow')}</p>
          <p className="login-brand-heading">
            {t('auth.brand_heading_1')}<br />
            {t('auth.brand_heading_2')}<br />
            {t('auth.brand_heading_3')}
          </p>
          <p className="login-brand-description">
            {t('auth.brand_description')}
          </p>
        </div>

        <ul className="login-benefits">
          <li>
            <span className="login-benefit-icon"><ShieldCheck size={17} aria-hidden="true" /></span>
            <span>
              <span className="login-benefit-title">{t('auth.benefit_1_title')}</span>
              <span className="login-benefit-text">{t('auth.benefit_1_text')}</span>
            </span>
          </li>
          <li>
            <span className="login-benefit-icon"><Send size={16} aria-hidden="true" /></span>
            <span>
              <span className="login-benefit-title">{t('auth.benefit_2_title')}</span>
              <span className="login-benefit-text">{t('auth.benefit_2_text')}</span>
            </span>
          </li>
          <li>
            <span className="login-benefit-icon"><Users size={17} aria-hidden="true" /></span>
            <span>
              <span className="login-benefit-title">{t('auth.benefit_3_title')}</span>
              <span className="login-benefit-text">{t('auth.benefit_3_text')}</span>
            </span>
          </li>
        </ul>

        <p className="login-brand-footnote">{t('auth.brand_footnote')}</p>
      </aside>

      <section className="login-form-panel">
        <div className={`auth-card ${step === 'method' ? 'auth-card-method' : ''}`}>
          <div className="auth-mobile-brand">
            <span className="auth-logo-badge" aria-hidden="true">B</span>
            <span>
              <span className="auth-mobile-brand-title">BIRGE</span>
              <span className="auth-mobile-brand-sub">{t('app.brand_subtitle')}</span>
            </span>
          </div>

          {showProgress && (
            <>
              <div className="auth-progress-meta">
                <span>{t('auth.step_counter', { current: '2' })}</span>
                <span>{progressLabel}</span>
              </div>

              <div className="auth-progress-bar" aria-hidden="true">
                <div className="progress-segment completed" />
                <div className="progress-segment active" />
              </div>
            </>
          )}

          {step === 'method' && (
            <div className="login-method-stack">
              <h1 className="login-title login-method-title">{t('auth.login_title')}</h1>

              <button
                type="button"
                className="tg-primary-btn"
                onClick={handleTelegramLogin}
                disabled={tgLoading}
                aria-busy={tgLoading}
              >
                {tgLoading ? (
                  <Loader2 size={18} className="spin" aria-hidden="true" />
                ) : (
                  <Send size={18} aria-hidden="true" />
                )}
                <span className="tg-primary-label">{t('auth.tg_quick_btn')}</span>
                <ArrowRight size={17} className="tg-primary-arrow" aria-hidden="true" />
              </button>

              {tgSlowHint && !tgError && (
                <div className="delivery-notice delivery-notice-compact" role="status">
                  <Clock size={15} aria-hidden="true" />
                  <span>{t('auth.waking_server')}</span>
                </div>
              )}

              {tgError && (
                <div className="auth-error-banner" role="alert">
                  <AlertCircle size={15} aria-hidden="true" />
                  <span>{tgError}</span>
                </div>
              )}

              <OAuthButtons onLoggedIn={onLoggedIn} />

              <button
                type="button"
                className="auth-alt-method-link"
                onClick={() => {
                  setTgError('');
                  setStep('phone_form');
                }}
              >
                {t('auth.login_by_phone_password')}
              </button>
            </div>
          )}

          {step === 'phone_form' && (
            <PhoneStep
              authMode={authMode}
              onAuthModeChange={setAuthMode}
              initialPhone={phone}
              initialTgOpened={tgOpened}
              onBack={handleBackToMethod}
              onNext={(ph, opened) => {
                setPhone(ph);
                setTgOpened(opened);
                setStep('code');
              }}
              onVerified={onLoggedIn}
            />
          )}

          {step === 'telegram' && (
            <TelegramChallengeStep
              key={challenge?.challenge_id || 'telegram-challenge'}
              challenge={challenge}
              onRestart={handleRestartTelegram}
              onBack={handleBackToMethod}
              onVerified={onLoggedIn}
            />
          )}

          {step === 'code' && (
            <CodeStep
              phone={phone}
              tgOpenedInitially={tgOpened}
              onBack={handleBackToPhoneForm}
              onSwitchToTelegram={handleStartTelegram}
              onVerified={onLoggedIn}
            />
          )}
        </div>

        <p className="auth-footer-legal">
          {t('auth.legal_prefix_simple')}{' '}
          <a
            href="/terms.html"
            target="_blank"
            rel="noopener noreferrer"
            onClick={(e) => {
              if (isNativeApp()) {
                e.preventDefault();
                void openExternalUrl('/terms.html', { staticWebPath: true });
              }
            }}
          >
            {t('auth.legal_terms')}
          </a>{' '}
          {t('auth.legal_and')}{' '}
          <a
            href="/privacy.html"
            target="_blank"
            rel="noopener noreferrer"
            onClick={(e) => {
              if (isNativeApp()) {
                e.preventDefault();
                void openExternalUrl('/privacy.html', { staticWebPath: true });
              }
            }}
          >
            {t('auth.legal_privacy')}
          </a>
        </p>
      </section>
    </main>
  );
}
