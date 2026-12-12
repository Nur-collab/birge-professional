import React, { useState } from 'react';
import { KeyRound } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { api } from '../../utils/api';

/**
 * Backup password management section allowing verified users to sign in without Telegram.
 * @param {{
 *   currentUser: { id?: number, phone?: string, is_verified?: boolean, has_password?: boolean } | null | undefined,
 *   onUpdate?: (user: { id?: number, phone?: string, is_verified?: boolean, has_password?: boolean }) => void,
 * }} props
 */
export default function AccountSecuritySection({ currentUser, onUpdate }) {
  const { t } = useTranslation();
  const [currentPassword, setCurrentPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [passwordSaving, setPasswordSaving] = useState(false);
  const [passwordNotice, setPasswordNotice] = useState({ type: '', text: '' });

  const handleSavePassword = async () => {
    if (newPassword !== confirmPassword) {
      setPasswordNotice({ type: 'error', text: t('settings.password_mismatch') });
      return;
    }
    if (newPassword.length < 8 || !/[a-zA-Zа-яА-ЯёЁңүөҢҮӨ]/.test(newPassword) || !/\d/.test(newPassword)) {
      setPasswordNotice({ type: 'error', text: t('settings.password_too_short') });
      return;
    }
    setPasswordSaving(true);
    setPasswordNotice({ type: '', text: '' });
    try {
      const res = await api.setBackupPassword(newPassword, currentPassword);
      setCurrentPassword('');
      setNewPassword('');
      setConfirmPassword('');
      onUpdate?.({ ...currentUser, has_password: Boolean(res?.has_password ?? true) });
      setPasswordNotice({ type: 'success', text: t('settings.password_saved') });
    } catch (err) {
      setPasswordNotice({ type: 'error', text: err?.message || t('settings.save_error') });
    } finally {
      setPasswordSaving(false);
    }
  };

  const handleRemovePassword = async () => {
    setPasswordSaving(true);
    setPasswordNotice({ type: '', text: '' });
    try {
      await api.removeBackupPassword(currentPassword);
      setCurrentPassword('');
      setNewPassword('');
      setConfirmPassword('');
      onUpdate?.({ ...currentUser, has_password: false });
      setPasswordNotice({ type: 'success', text: t('settings.password_removed') });
    } catch (err) {
      setPasswordNotice({ type: 'error', text: err?.message || t('settings.save_error') });
    } finally {
      setPasswordSaving(false);
    }
  };

  return (
    <section className="settings-section glass-panel" style={{ marginTop: '1.2rem' }} aria-labelledby="settings-password-heading">
      <div className="section-title" id="settings-password-heading" style={{ justifyContent: 'space-between' }}>
        <span style={{ display: 'inline-flex', alignItems: 'center', gap: 8 }}>
          <KeyRound size={18} color="var(--primary)" aria-hidden="true" />
          <span>{t('settings.password_section')}</span>
        </span>
        <span
          style={{
            fontSize: '0.74rem',
            fontWeight: 700,
            padding: '3px 9px',
            borderRadius: 999,
            background: currentUser?.has_password ? 'var(--success-soft)' : 'var(--bg-subtle)',
            color: currentUser?.has_password ? 'var(--success)' : 'var(--text-muted)',
          }}
        >
          {currentUser?.has_password ? t('settings.password_active') : t('settings.password_inactive')}
        </span>
      </div>

      {!currentUser?.phone ? (
        <p className="section-desc" style={{ marginTop: 0, marginBottom: 0 }}>
          {t('settings.password_need_phone')}
        </p>
      ) : !currentUser?.is_verified ? (
        <p className="section-desc" style={{ marginTop: 0, marginBottom: 0 }}>
          {t('settings.password_need_verify')}
        </p>
      ) : (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
          {currentUser?.has_password && (
            <div className="form-group">
              <label htmlFor="settings-password-current">{t('settings.password_current')}</label>
              <input
                id="settings-password-current"
                type="password"
                autoComplete="current-password"
                value={currentPassword}
                onChange={(e) => { setPasswordNotice({ type: '', text: '' }); setCurrentPassword(e.target.value); }}
              />
            </div>
          )}
          <div className="form-group">
            <label htmlFor="settings-password-new">{t('settings.password_new')}</label>
            <input
              id="settings-password-new"
              type="password"
              autoComplete="new-password"
              value={newPassword}
              onChange={(e) => { setPasswordNotice({ type: '', text: '' }); setNewPassword(e.target.value); }}
            />
          </div>
          <div className="form-group">
            <label htmlFor="settings-password-confirm">{t('settings.password_confirm')}</label>
            <input
              id="settings-password-confirm"
              type="password"
              autoComplete="new-password"
              value={confirmPassword}
              onChange={(e) => { setPasswordNotice({ type: '', text: '' }); setConfirmPassword(e.target.value); }}
            />
            <p style={{ fontSize: '0.75rem', color: 'var(--text-muted)', margin: '4px 0 0 2px' }}>
              {t('settings.password_hint')}
            </p>
          </div>

          {passwordNotice.text && (
            <div
              className={`privacy-feedback ${passwordNotice.type === 'error' ? 'is-error' : 'is-success'}`}
              role={passwordNotice.type === 'error' ? 'alert' : 'status'}
            >
              {passwordNotice.text}
            </div>
          )}

          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            <button
              type="button"
              className="secondary-btn"
              disabled={passwordSaving || !newPassword}
              onClick={handleSavePassword}
            >
              {currentUser?.has_password ? t('settings.password_update') : t('settings.password_save')}
            </button>

            {currentUser?.has_password && (
              <button
                type="button"
                className="delete-account-trigger-btn"
                disabled={passwordSaving || !currentPassword}
                onClick={handleRemovePassword}
              >
                {t('settings.password_remove')}
              </button>
            )}
          </div>
        </div>
      )}
    </section>
  );
}
