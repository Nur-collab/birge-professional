import React, { useEffect, useRef, useState } from 'react';
import { ArrowLeft, Save, Car, User, Camera, ShieldAlert, Globe, CreditCard, Smartphone, Download, Trash2, FileText, KeyRound } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { api } from '../utils/api';
import { prepareUploadImage } from '../utils/imageUpload';
import { exportJsonFile, isNativeApp, openExternalUrl } from '../utils/platform';
import AdminModerationPanel from './AdminModerationPanel';
import OAuthButtons from '../components/OAuthButtons';
import { oauthAnyEnabled } from '../utils/oauth';
import './Settings.css';

export default function Settings({ currentUser, onBack, onUpdate, onAccountDeleted }) {
  const { t, i18n } = useTranslation();
  const [formData, setFormData] = useState({
    name: currentUser?.name || '',
    photo: currentUser?.photo || '',
    car_model: currentUser?.car_model || '',
    car_color: currentUser?.car_color || '',
    car_plate: currentUser?.car_plate || '',
    car_photo: currentUser?.car_photo || '',
    bio: currentUser?.bio || '',
    whatsapp_phone: currentUser?.whatsapp_phone || '',
    telegram_username: currentUser?.telegram_username || '',
    instagram_handle: currentUser?.instagram_handle || '',
    show_socials_in_profile: Boolean(currentUser?.show_socials_in_profile),
    payment_bank: currentUser?.payment_bank || '',
    payment_details: currentUser?.payment_details || '',
  });
  const [loading, setLoading] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState('');
  const [uploadingField, setUploadingField] = useState('');
  const avatarInputRef = useRef(null);
  const carPhotoInputRef = useRef(null);
  const [exporting, setExporting] = useState(false);
  const [privacyNotice, setPrivacyNotice] = useState({ type: '', text: '' });
  const [showDeleteModal, setShowDeleteModal] = useState(false);
  const [deleteConfirmed, setDeleteConfirmed] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState('');
  const [currentPassword, setCurrentPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [passwordSaving, setPasswordSaving] = useState(false);
  const [passwordNotice, setPasswordNotice] = useState({ type: '', text: '' });
  const [linkedProviders, setLinkedProviders] = useState([]);
  const [linkedLoaded, setLinkedLoaded] = useState(false);
  const [linkedNotice, setLinkedNotice] = useState('');
  const [linkedError, setLinkedError] = useState('');
  const [linkedReloadKey, setLinkedReloadKey] = useState(0);
  const [unlinkingProvider, setUnlinkingProvider] = useState('');
  const [phoneForm, setPhoneForm] = useState({ phone: '', code: '' });
  const [phoneStep, setPhoneStep] = useState('idle');
  const [phoneBusy, setPhoneBusy] = useState(false);
  const [phoneNotice, setPhoneNotice] = useState({ type: '', text: '' });
  const savedTimerRef = useRef(null);
  const deleteCancelRef = useRef(null);
  const dirtyRef = useRef(false);
  const editSeqRef = useRef(0);
  const unlinkingRef = useRef(false);

  useEffect(() => () => {
    clearTimeout(savedTimerRef.current);
  }, []);

  useEffect(() => {
    if (!currentUser?.id || !oauthAnyEnabled) return undefined;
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
  }, [currentUser?.id, linkedReloadKey, t]);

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

  useEffect(() => {
    if (!currentUser || dirtyRef.current) return;
    setFormData({
      name: currentUser.name || '',
      photo: currentUser.photo || '',
      car_model: currentUser.car_model || '',
      car_color: currentUser.car_color || '',
      car_plate: currentUser.car_plate || '',
      car_photo: currentUser.car_photo || '',
      bio: currentUser.bio || '',
      whatsapp_phone: currentUser.whatsapp_phone || '',
      telegram_username: currentUser.telegram_username || '',
      instagram_handle: currentUser.instagram_handle || '',
      show_socials_in_profile: Boolean(currentUser.show_socials_in_profile),
      payment_bank: currentUser.payment_bank || '',
      payment_details: currentUser.payment_details || '',
    });
  }, [currentUser]);

  useEffect(() => {
    if (!showDeleteModal) return undefined;
    deleteCancelRef.current?.focus();
    const handleKeyDown = (e) => {
      if (e.key === 'Escape' && !deleting) {
        setShowDeleteModal(false);
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [showDeleteModal, deleting]);

  const handleLanguageChange = (e) => {
    i18n.changeLanguage(e.target.value);
  };

  const handleChange = (e) => {
    const val = e.target.type === 'checkbox' ? e.target.checked : e.target.value;
    editSeqRef.current += 1;
    dirtyRef.current = true;
    setFormData((prev) => ({ ...prev, [e.target.name]: val }));
    setSaved(false);
  };

  const handleImageFileUpload = async (field, e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setError('');
    if (!file.type.startsWith('image/')) {
      setError(t('profile.err_image_type'));
      e.target.value = '';
      return;
    }
    if (file.size > 5 * 1024 * 1024) {
      setError(t('profile.err_image_size'));
      e.target.value = '';
      return;
    }
    const uploader = field === 'car_photo' ? api.uploadCarPhoto : api.uploadProfilePhoto;
    if (typeof uploader !== 'function') return;
    setUploadingField(field);
    try {
      const preparedFile = await prepareUploadImage(file);
      const updatedUser = await uploader(preparedFile);
      if (updatedUser) {
        setFormData((prev) => ({
          ...prev,
          photo: updatedUser.photo || prev.photo,
          car_photo: updatedUser.car_photo || prev.car_photo,
        }));
        if (onUpdate) onUpdate(updatedUser);
      }
    } catch (err) {
      setError(err?.message || t('profile.err_image_upload'));
    } finally {
      setUploadingField('');
      e.target.value = '';
    }
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    setLoading(true);
    setError('');
    const submitSeq = editSeqRef.current;

    try {
      const updatedUser = await api.updateProfile(formData);
      if (editSeqRef.current === submitSeq) {
        dirtyRef.current = false;
      }
      setSaved(true);
      if (onUpdate) onUpdate(updatedUser);
      clearTimeout(savedTimerRef.current);
      savedTimerRef.current = setTimeout(() => setSaved(false), 3000);
    } catch (err) {
      setError(err?.message || t('settings.save_error'));
    } finally {
      setLoading(false);
    }
  };

  const handleExportData = async () => {
    if (exporting) return;
    setExporting(true);
    setPrivacyNotice({ type: '', text: '' });
    try {
      const payload = await api.exportMyData();
      const dateStamp = new Date().toISOString().slice(0, 10);
      await exportJsonFile(`birge-data-export-${dateStamp}.json`, payload);
      setPrivacyNotice({ type: 'success', text: t('settings.export_success') });
    } catch (err) {
      setPrivacyNotice({ type: 'error', text: err?.message || t('settings.export_error') });
    } finally {
      setExporting(false);
    }
  };

  const handleDeleteAccount = async () => {
    if (!deleteConfirmed || deleting) return;
    setDeleting(true);
    setDeleteError('');
    try {
      await api.deleteAccount();
      setShowDeleteModal(false);
      if (onAccountDeleted) onAccountDeleted();
    } catch (err) {
      const msg = err?.status === 409
        ? t('settings.delete_active_trip_error')
        : (err?.message || t('settings.delete_error'));
      setDeleteError(msg);
    } finally {
      setDeleting(false);
    }
  };

  return (
    <div className="settings screen-content">
      <div className="settings-header">
        <button type="button" className="back-btn" onClick={onBack} aria-label={t('back')}>
          <ArrowLeft size={24} aria-hidden="true" />
        </button>
        <h2>{t('settings.title')}</h2>
        <div style={{ width: 24 }}></div>
      </div>

      <form onSubmit={handleSubmit} className="settings-form">

        {/* Блок Язык приложения */}
        <div className="settings-section glass-panel">
          <div className="section-title">
            <Globe size={18} color="var(--primary)" />
            <span>{t('settings.language')}</span>
          </div>
          <div className="form-group">
            <select
              aria-label={t('settings.language')}
              value={i18n.language}
              onChange={handleLanguageChange}
              className="language-select"
            >
              <option value="ru">Русский</option>
              <option value="ky">Кыргызча</option>
            </select>
          </div>
        </div>

        {/* Блок Личные данные */}
        <div className="settings-section glass-panel">
          <div className="section-title">
            <User size={18} color="var(--primary)" />
            <span>{t('settings.personal')}</span>
          </div>

          <div className="form-group">
            <label htmlFor="settings-name">{t('settings.name')}</label>
            <input
              id="settings-name"
              type="text"
              name="name"
              value={formData.name}
              onChange={handleChange}
              required
            />
          </div>

          <div className="form-group">
            <label htmlFor="settings-photo">{t('settings.photo_url')}</label>
            <div className="input-with-icon">
              <Camera size={18} color="var(--text-subtle)" aria-hidden="true" />
              <input
                id="settings-photo"
                type="text"
                name="photo"
                value={formData.photo}
                onChange={handleChange}
                placeholder="https://..."
              />
            </div>
            {formData.photo && (
              <img
                src={formData.photo}
                alt={t('settings.photo_preview')}
                style={{ width: 60, height: 60, borderRadius: '50%', objectFit: 'cover', marginTop: 10, border: '2px solid var(--bg-card)', boxShadow: '0 2px 4px var(--shadow-medium)' }}
                onError={(e) => (/** @type {HTMLImageElement} */ (e.target).style.display = 'none')}
              />
            )}
            <div style={{ marginTop: 8 }}>
              <input
                id="settings-photo-file"
                ref={avatarInputRef}
                type="file"
                accept="image/*"
                className="sr-only"
                disabled={Boolean(uploadingField)}
                onChange={(e) => handleImageFileUpload('photo', e)}
              />
              <label
                htmlFor="settings-photo-file"
                className="secondary-btn"
                aria-disabled={Boolean(uploadingField)}
                style={{ width: 'auto', padding: '7px 12px', fontSize: '0.8rem', opacity: uploadingField ? 0.6 : 1 }}
              >
                {uploadingField === 'photo' ? t('settings.uploading') : t('settings.upload_photo')}
              </label>
            </div>
          </div>

          <div className="form-group">
            <label htmlFor="settings-bio">{t('settings.bio_label')}</label>
            <textarea
              id="settings-bio"
              name="bio"
              rows={3}
              maxLength={500}
              value={formData.bio}
              onChange={handleChange}
              placeholder={t('settings.bio_placeholder')}
              style={{
                width: '100%',
                padding: '10px 12px',
                borderRadius: 12,
                border: '1px solid var(--border-subtle)',
                background: 'var(--bg-subtle)',
                color: 'var(--text-main)',
                fontSize: '0.9rem',
                fontFamily: 'inherit',
                resize: 'vertical',
                boxSizing: 'border-box',
              }}
            />
          </div>
        </div>

        {/* Блок Контакты и соцсети */}
        <div className="settings-section glass-panel">
          <div className="section-title">
            <Smartphone size={18} color="var(--primary)" />
            <span>{t('settings.contacts_title')}</span>
          </div>

          <div className="form-group">
            <label htmlFor="settings-whatsapp">{t('settings.whatsapp')}</label>
            <input
              id="settings-whatsapp"
              type="text"
              name="whatsapp_phone"
              value={formData.whatsapp_phone}
              onChange={handleChange}
              placeholder="+996 555 000 000"
            />
          </div>

          <div className="form-group" style={{ display: 'flex', gap: '10px' }}>
            <div style={{ flex: 1 }}>
              <label htmlFor="settings-telegram">{t('settings.telegram')}</label>
              <input
                id="settings-telegram"
                type="text"
                name="telegram_username"
                value={formData.telegram_username}
                onChange={handleChange}
                placeholder="username"
              />
            </div>
            <div style={{ flex: 1 }}>
              <label htmlFor="settings-instagram">{t('settings.instagram')}</label>
              <input
                id="settings-instagram"
                type="text"
                name="instagram_handle"
                value={formData.instagram_handle}
                onChange={handleChange}
                placeholder="username"
              />
            </div>
          </div>

          <label style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: '0.82rem', color: 'var(--text-muted)', cursor: 'pointer', marginTop: 4 }}>
            <input
              type="checkbox"
              name="show_socials_in_profile"
              checked={Boolean(formData.show_socials_in_profile)}
              onChange={handleChange}
            />
            <span>{t('settings.show_socials_public')}</span>
          </label>
        </div>

        {/* Блок Данные машины */}
        <div className="settings-section glass-panel">
          <div className="section-title">
            <Car size={18} color="var(--primary)" />
            <span>{t('settings.driver_info')}</span>
          </div>

          <div className="form-group">
            <label htmlFor="settings-car-model">{t('settings.car_model')}</label>
            <input
              id="settings-car-model"
              type="text"
              name="car_model"
              value={formData.car_model}
              onChange={handleChange}
              placeholder="e.g. Toyota Camry"
            />
          </div>

          <div className="form-group" style={{ display: 'flex', gap: '10px' }}>
            <div style={{ flex: 1 }}>
              <label htmlFor="settings-car-color">{t('settings.car_color')}</label>
              <input
                id="settings-car-color"
                type="text"
                name="car_color"
                value={formData.car_color}
                onChange={handleChange}
                placeholder={t('settings.car_color_placeholder')}
              />
            </div>
            <div style={{ flex: 1 }}>
              <label htmlFor="settings-car-plate">{t('settings.car_plate')}</label>
              <input
                id="settings-car-plate"
                type="text"
                name="car_plate"
                value={formData.car_plate}
                onChange={handleChange}
                placeholder="01KG 123 ABC"
                style={{ textTransform: 'uppercase' }}
              />
            </div>
          </div>

          <div className="form-group" style={{ marginTop: 8 }}>
            <label htmlFor="settings-car-photo">{t('settings.car_photo_url')}</label>
            <input
              id="settings-car-photo"
              type="text"
              name="car_photo"
              value={formData.car_photo}
              onChange={handleChange}
              placeholder="https://..."
            />
            {formData.car_photo && (
              <img
                src={formData.car_photo}
                alt={t('settings.car_photo_preview')}
                style={{ width: '100%', maxHeight: 150, borderRadius: 12, objectFit: 'cover', marginTop: 8, border: '1px solid var(--border-subtle)' }}
                onError={(e) => (/** @type {HTMLImageElement} */ (e.target).style.display = 'none')}
              />
            )}
            <div style={{ marginTop: 8 }}>
              <input
                id="settings-car-photo-file"
                ref={carPhotoInputRef}
                type="file"
                accept="image/*"
                className="sr-only"
                disabled={Boolean(uploadingField)}
                onChange={(e) => handleImageFileUpload('car_photo', e)}
              />
              <label
                htmlFor="settings-car-photo-file"
                className="secondary-btn"
                aria-disabled={Boolean(uploadingField)}
                style={{ width: 'auto', padding: '7px 12px', fontSize: '0.8rem', opacity: uploadingField ? 0.6 : 1 }}
              >
                {uploadingField === 'car_photo' ? t('settings.uploading') : t('settings.upload_car_photo')}
              </label>
            </div>
          </div>
        </div>

        {/* Блок Реквизиты оплаты */}
        <div className="settings-section glass-panel">
          <div className="section-title">
            <CreditCard size={18} color="var(--primary)" />
            <span>{t('settings.payment_info')}</span>
          </div>

          <div className="form-group">
            <label htmlFor="settings-payment-bank">{t('settings.payment_bank')}</label>
            <div className="input-with-icon">
              <CreditCard size={18} color="var(--text-subtle)" aria-hidden="true" />
              <input
                id="settings-payment-bank"
                type="text"
                name="payment_bank"
                value={formData.payment_bank}
                onChange={handleChange}
                placeholder={t('settings.payment_bank_placeholder')}
                maxLength={80}
              />
            </div>
          </div>

          <div className="form-group">
            <label htmlFor="settings-payment-details">{t('settings.payment_details')}</label>
            <div className="input-with-icon">
              <FileText size={18} color="var(--text-subtle)" aria-hidden="true" />
              <input
                id="settings-payment-details"
                type="text"
                name="payment_details"
                value={formData.payment_details}
                onChange={handleChange}
                placeholder={t('settings.payment_details_placeholder')}
                maxLength={120}
              />
            </div>
            <p style={{ fontSize: '0.75rem', color: 'var(--text-muted)', margin: '4px 0 0 2px' }}>
              {t('settings.payment_hint')}
            </p>
          </div>
        </div>

        {/* Блок Безопасность */}
        <div className="settings-section glass-panel" style={{ borderLeft: '4px solid var(--warning)' }}>
          <div className="section-title" style={{ color: 'var(--warning)' }}>
            <ShieldAlert size={18} />
            <span>{t('settings.verification_section')}</span>
          </div>
          <p style={{ fontSize: '0.85rem', color: 'var(--text-muted)', marginTop: '8px' }}>
            {t('settings.your_phone')} <b>{currentUser?.phone}</b>
          </p>
          <p style={{ fontSize: '0.85rem', color: 'var(--text-muted)', marginTop: '4px' }}>
            {t('settings.status_label')} {currentUser?.is_verified ? <span style={{ color: 'var(--primary)', fontWeight: 600 }}>{t('settings.status_verified')}</span> : <span style={{ color: 'var(--warning)', fontWeight: 600 }}>{t('settings.status_basic')}</span>}
          </p>
        </div>

        {error && <div className="error-msg" role="alert">{error}</div>}

        <button
          type="submit"
          className="primary-btn save-btn"
          disabled={loading || saved}
          aria-busy={loading}
        >
          {loading ? <div className="loader-small" aria-hidden="true"></div> : <Save size={20} aria-hidden="true" />}
          <span>{saved ? t('settings.saved_success') : t('save')}</span>
        </button>

      </form>

      {/* Блок Резервный пароль (AUD-017 Level 2: вход без Telegram) */}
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
                onClick={async () => {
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
                    setPasswordNotice({ type: 'error', text: err.message || t('settings.save_error') });
                  } finally {
                    setPasswordSaving(false);
                  }
                }}
              >
                {currentUser?.has_password ? t('settings.password_update') : t('settings.password_save')}
              </button>

              {currentUser?.has_password && (
                <button
                  type="button"
                  className="delete-account-trigger-btn"
                  disabled={passwordSaving || !currentPassword}
                  onClick={async () => {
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
                      setPasswordNotice({ type: 'error', text: err.message || t('settings.save_error') });
                    } finally {
                      setPasswordSaving(false);
                    }
                  }}
                >
                  {t('settings.password_remove')}
                </button>
              )}
            </div>
          </div>
        )}
      </section>

      {/* Телефон для аккаунта без номера (OAuth) */}
      {currentUser && !currentUser.phone && (
        <section className="settings-section glass-panel" style={{ marginTop: '1.2rem' }} aria-labelledby="settings-phone-heading">
          <div className="section-title" id="settings-phone-heading">
            <Smartphone size={18} color="var(--primary)" aria-hidden="true" />
            <span>{t('settings.phone_section')}</span>
          </div>
          <p className="section-desc" style={{ marginTop: 0 }}>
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
        </section>
      )}

      {/* Блок связанных аккаунтов */}
      {oauthAnyEnabled && (!isNativeApp() || linkedProviders.length > 0) && (
        <section className="settings-section glass-panel" style={{ marginTop: '1.2rem' }} aria-labelledby="settings-oauth-heading">
          <div className="section-title" id="settings-oauth-heading">
            <KeyRound size={18} color="var(--primary)" aria-hidden="true" />
            <span>{t('settings.linked_accounts')}</span>
          </div>
          <p className="section-desc" style={{ marginTop: 0 }}>
            {t('settings.linked_accounts_desc')}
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
      )}

      {/* Блок Данные и конфиденциальность */}
      <section className="settings-section glass-panel" style={{ marginTop: '1.2rem' }} aria-labelledby="settings-privacy-heading">
        <div className="section-title" id="settings-privacy-heading">
          <FileText size={18} color="var(--primary)" aria-hidden="true" />
          <span>{t('settings.privacy_section')}</span>
        </div>
        <p className="section-desc" style={{ marginTop: 0 }}>
          {t('settings.privacy_desc')}
        </p>
        <div className="privacy-links">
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
          </a>
        </div>

        <div className="privacy-actions">
          <button
            type="button"
            className="export-data-btn"
            onClick={handleExportData}
            disabled={exporting}
            aria-busy={exporting}
          >
            <Download size={17} aria-hidden="true" />
            <span>{exporting ? t('settings.exporting') : t('settings.export_data')}</span>
          </button>

          <button
            type="button"
            className="delete-account-trigger-btn"
            onClick={() => {
              setDeleteConfirmed(false);
              setDeleteError('');
              setShowDeleteModal(true);
            }}
          >
            <Trash2 size={17} aria-hidden="true" />
            <span>{t('settings.delete_account')}</span>
          </button>
        </div>

        {privacyNotice.text && (
          <div
            className={`privacy-feedback ${privacyNotice.type === 'success' ? 'is-success' : 'is-error'}`}
            role={privacyNotice.type === 'error' ? 'alert' : 'status'}
          >
            {privacyNotice.text}
          </div>
        )}
      </section>

      {currentUser?.is_admin && <AdminModerationPanel />}

      {showDeleteModal && (
        <div
          className="delete-modal-overlay"
          onClick={() => !deleting && setShowDeleteModal(false)}
        >
          <div
            className="delete-modal-card"
            role="dialog"
            aria-modal="true"
            aria-labelledby="delete-account-title"
            aria-describedby="delete-account-desc"
            onClick={(e) => e.stopPropagation()}
          >
            <h3 id="delete-account-title" className="delete-modal-title">
              {t('settings.delete_modal_title')}
            </h3>
            <p id="delete-account-desc" className="delete-modal-desc">
              {t('settings.delete_modal_desc')}
            </p>

            <label className="delete-confirm-checkbox" htmlFor="confirm-delete-account">
              <input
                id="confirm-delete-account"
                type="checkbox"
                checked={deleteConfirmed}
                onChange={(e) => setDeleteConfirmed(e.target.checked)}
                disabled={deleting}
              />
              <span>{t('settings.delete_confirm_checkbox')}</span>
            </label>

            {deleteError && (
              <div className="privacy-feedback is-error" role="alert">
                {deleteError}
              </div>
            )}

            <div className="delete-modal-actions">
              <button
                ref={deleteCancelRef}
                type="button"
                className="delete-cancel-btn"
                onClick={() => setShowDeleteModal(false)}
                disabled={deleting}
              >
                {t('cancel')}
              </button>
              <button
                type="button"
                className="delete-confirm-btn"
                onClick={handleDeleteAccount}
                disabled={!deleteConfirmed || deleting}
                aria-busy={deleting}
              >
                {deleting ? t('settings.deleting') : t('settings.delete_confirm_btn')}
              </button>
            </div>
          </div>
        </div>
      )}

    </div>
  );
}
