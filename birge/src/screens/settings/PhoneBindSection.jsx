import React, { useState } from 'react';
import { Smartphone } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { api } from '../../utils/api';

/**
 * Phone binding form for OAuth-created accounts without a verified phone number yet.
 * @param {{
 *   currentUser: Record<string, unknown> | null | undefined,
 *   onUpdate?: (user: Record<string, unknown>) => void,
 *   embedded?: boolean,
 * }} props
 */
export default function PhoneBindSection({ currentUser, onUpdate, embedded = false }) {
  const { t } = useTranslation();
  const [phoneForm, setPhoneForm] = useState({ phone: '', code: '' });
  const [phoneStep, setPhoneStep] = useState('idle');
  const [phoneBusy, setPhoneBusy] = useState(false);
  const [phoneNotice, setPhoneNotice] = useState({ type: '', text: '' });

  if (!currentUser || currentUser.phone) return null;

  const handleSendPhoneCode = async () => {
    const phone = phoneForm.phone.trim();
    if (!phone) return;
    setPhoneBusy(true);
    setPhoneNotice({ type: '', text: '' });
    try {
      await api.sendPhoneBindCode(phone);
      setPhoneStep('code');
      setPhoneNotice({ type: 'success', text: t('settings.phone_code_sent') });
    } catch (e) {
      setPhoneNotice({ type: 'error', text: e?.message || t('settings.phone_error') });
    } finally {
      setPhoneBusy(false);
    }
  };

  const handleChangePhone = () => {
    setPhoneStep('idle');
    setPhoneForm((prev) => ({ ...prev, code: '' }));
    setPhoneNotice({ type: '', text: '' });
  };

  const handleVerifyPhoneCode = async () => {
    const phone = phoneForm.phone.trim();
    const code = phoneForm.code.trim();
    if (!phone || !code) return;
    setPhoneBusy(true);
    setPhoneNotice({ type: '', text: '' });
    try {
      const updated = await api.verifyPhoneBindCode(phone, code);
      setPhoneStep('idle');
      setPhoneNotice({ type: 'success', text: t('settings.phone_linked') });
      onUpdate?.(updated);
    } catch (e) {
      setPhoneNotice({ type: 'error', text: e?.message || t('settings.phone_error') });
    } finally {
      setPhoneBusy(false);
    }
  };

  const body = (
    <>
      <p className="section-desc" style={{ marginTop: embedded ? '8px' : 0 }}>
        {t('settings.phone_desc')}
      </p>
      <div className="phone-bind-row">
        <input
          type="tel"
          inputMode="tel"
          autoComplete="tel"
          value={phoneForm.phone}
          onChange={(e) => setPhoneForm((prev) => ({ ...prev, phone: e.target.value }))}
          placeholder="+996 700 000 000"
          aria-label={t('settings.phone_number')}
          disabled={phoneStep === 'code' || phoneBusy}
        />
        {phoneStep !== 'code' && (
          <button
            type="button"
            className="phone-bind-btn"
            onClick={handleSendPhoneCode}
            disabled={phoneBusy || !phoneForm.phone.trim()}
          >
            {phoneBusy ? t('settings.phone_wait') : t('settings.phone_send')}
          </button>
        )}
      </div>
      {phoneStep === 'code' && (
        <>
          <div className="phone-bind-row">
            <input
              type="text"
              inputMode="numeric"
              autoComplete="one-time-code"
              value={phoneForm.code}
              onChange={(e) => setPhoneForm((prev) => ({ ...prev, code: e.target.value }))}
              placeholder="123456"
              aria-label={t('settings.phone_code')}
              disabled={phoneBusy}
            />
            <button
              type="button"
              className="phone-bind-btn"
              onClick={handleVerifyPhoneCode}
              disabled={phoneBusy || !phoneForm.code.trim()}
            >
              {phoneBusy ? t('settings.phone_wait') : t('settings.phone_confirm')}
            </button>
          </div>
          <div className="phone-bind-actions">
            <button
              type="button"
              className="phone-bind-link"
              onClick={handleSendPhoneCode}
              disabled={phoneBusy}
            >
              {t('settings.phone_resend')}
            </button>
            <button
              type="button"
              className="phone-bind-link"
              onClick={handleChangePhone}
              disabled={phoneBusy}
            >
              {t('settings.phone_change')}
            </button>
          </div>
        </>
      )}
      {phoneNotice.text && (
        <p
          className={`phone-bind-notice ${phoneNotice.type}`}
          role={phoneNotice.type === 'error' ? 'alert' : 'status'}
        >
          {phoneNotice.text}
        </p>
      )}
    </>
  );

  if (embedded) return body;

  return (
    <section className="settings-section glass-panel" aria-labelledby="settings-phone-heading">
      <div className="section-title" id="settings-phone-heading">
        <Smartphone size={18} color="var(--primary)" aria-hidden="true" />
        <span>{t('settings.phone_section')}</span>
      </div>
      {body}
    </section>
  );
}
