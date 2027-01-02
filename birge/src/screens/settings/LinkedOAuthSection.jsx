import React, { useEffect, useRef, useState } from 'react';
import { KeyRound } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import OAuthButtons from '../../components/OAuthButtons';
import { api } from '../../utils/api';
import { oauthAnyEnabled, oauthConfig } from '../../utils/oauth';
import { isNativeApp } from '../../utils/platform';

/**
 * Linked Google / Apple OAuth provider management section.
 * @param {{ userId: number | null | undefined }} props
 */
export default function LinkedOAuthSection({ userId }) {
  const { t } = useTranslation();
  const [linkedProviders, setLinkedProviders] = useState(/** @type {string[]} */ ([]));
  const [linkedLoaded, setLinkedLoaded] = useState(false);
  const [linkedNotice, setLinkedNotice] = useState('');
  const [linkedError, setLinkedError] = useState('');
  const [linkedReloadKey, setLinkedReloadKey] = useState(0);
  const [unlinkingProvider, setUnlinkingProvider] = useState('');
  const unlinkingRef = useRef(false);

  useEffect(() => {
    if (!userId || !oauthAnyEnabled) return undefined;
    let cancelled = false;
    setLinkedLoaded(false);
    setLinkedError('');
    api.getLinkedProviders()
      .then((data) => { if (!cancelled) setLinkedProviders(data?.providers || []); })
      .catch((e) => {
        if (!cancelled) setLinkedError(e?.message || t('settings.linked_load_error'));
      })
      .finally(() => { if (!cancelled) setLinkedLoaded(true); });
    return () => { cancelled = true; };
  }, [userId, linkedReloadKey, t]);

  const handleRetryLinked = () => {
    setLinkedNotice('');
    setLinkedReloadKey((key) => key + 1);
  };

  const handleUnlinkProvider = async (provider) => {
    if (unlinkingRef.current) return;
    unlinkingRef.current = true;
    setUnlinkingProvider(provider);
    setLinkedNotice('');
    try {
      await api.unlinkProvider(provider);
      setLinkedProviders((prev) => prev.filter((item) => item !== provider));
    } catch (e) {
      setLinkedNotice(e?.message || t('settings.linked_error'));
    } finally {
      unlinkingRef.current = false;
      setUnlinkingProvider('');
    }
  };

  if (!oauthAnyEnabled || (isNativeApp() && linkedProviders.length === 0)) {
    return null;
  }

  const enabledProviderLabels = [
    oauthConfig.google.enabled ? t('settings.linked_google') : null,
    oauthConfig.apple.enabled ? t('settings.linked_apple') : null,
  ].filter(Boolean);
  const providersText = enabledProviderLabels.length === 2
    ? `${enabledProviderLabels[0]} ${t('auth.oauth_or')} ${enabledProviderLabels[1]}`
    : (enabledProviderLabels[0] || '');

  return (
    <section className="settings-section glass-panel" aria-labelledby="settings-oauth-heading">
      <div className="section-title" id="settings-oauth-heading">
        <KeyRound size={18} color="var(--primary)" aria-hidden="true" />
        <span>{t('settings.linked_accounts')}</span>
      </div>
      <p className="section-desc" style={{ marginTop: 0 }}>
        {providersText
          ? t('settings.linked_accounts_desc_providers', { providers: providersText })
          : t('settings.linked_accounts_desc')}
      </p>
      {linkedProviders.length > 0 && (
        <div className="linked-providers">
          {linkedProviders.map((provider) => (
            <span key={provider} className="linked-provider-chip">
              {t(`settings.linked_${provider}`)}
              <button
                type="button"
                className="linked-provider-remove"
                aria-label={`${t('settings.unlink')}: ${t(`settings.linked_${provider}`)}`}
                onClick={() => handleUnlinkProvider(provider)}
                disabled={Boolean(unlinkingProvider)}
                aria-busy={unlinkingProvider === provider}
              >
                {t('settings.unlink')}
              </button>
            </span>
          ))}
        </div>
      )}
      {linkedLoaded && !linkedError && (
        <OAuthButtons
          mode="link"
          providers={['google', 'apple'].filter((provider) => !linkedProviders.includes(provider))}
          onLinked={(provider) => {
            setLinkedProviders((prev) => (prev.includes(provider) ? prev : [...prev, provider]));
            setLinkedNotice(t('settings.linked_success'));
          }}
        />
      )}
      {linkedError && (
        <div className="linked-error" role="alert">
          <span>{linkedError}</span>
          <button type="button" className="phone-bind-link" onClick={handleRetryLinked}>
            {t('common.retry')}
          </button>
        </div>
      )}
      {linkedNotice && <p className="section-desc" role="status">{linkedNotice}</p>}
    </section>
  );
}
