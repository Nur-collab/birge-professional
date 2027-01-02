import React, { useEffect, useRef, useState } from 'react';
import {
  ArrowLeft,
  Car,
  ChevronRight,
  CreditCard,
  FileText,
  Globe,
  KeyRound,
  Link2,
  Save,
  Shield,
  ShieldAlert,
  ShieldCheck,
  Smartphone,
  Trash2,
  Upload,
} from 'lucide-react';
import { useTranslation } from 'react-i18next';
import UserAvatar from '../components/UserAvatar';
import { api } from '../utils/api';
import { CAR_COLOR_PRESETS, KG_PAYMENT_PRESETS, findCarColorPreset } from '../utils/carColors';
import { isAllowedUploadImage, prepareUploadImage } from '../utils/imageUpload';
import { oauthAnyEnabled, oauthConfig } from '../utils/oauth';
import { isNativeApp } from '../utils/platform';
import AdminModerationPanel from './AdminModerationPanel';
import AccountSecuritySection from './settings/AccountSecuritySection';
import LinkedOAuthSection from './settings/LinkedOAuthSection';
import PhoneBindSection from './settings/PhoneBindSection';
import PrivacySection, { DeleteAccountModal } from './settings/PrivacySection';
import './Settings.css';

function formatDisplayPhone(rawPhone) {
  if (typeof rawPhone !== 'string' || !rawPhone.trim()) return '';
  if (/^\+996\d{9}$/.test(rawPhone)) {
    return `${rawPhone.slice(0, 4)} ${rawPhone.slice(4, 7)} ${rawPhone.slice(7, 10)} ${rawPhone.slice(10, 13)}`;
  }
  return rawPhone;
}

const SECTION_FIELDS = {
  profile: ['name', 'photo', 'bio', 'whatsapp_phone', 'telegram_username', 'instagram_handle', 'show_socials_in_profile'],
  car: ['car_model', 'car_color', 'car_plate', 'car_photo'],
  payment: ['payment_bank', 'payment_details'],
};

const FIELD_TO_SECTION = Object.entries(SECTION_FIELDS).reduce((acc, [sec, fields]) => {
  for (const field of fields) acc[field] = sec;
  return acc;
}, {});

function buildInitialForm(user) {
  return {
    name: user?.name || '',
    photo: user?.photo || '',
    car_model: user?.car_model || '',
    car_color: user?.car_color || '',
    car_plate: user?.car_plate || '',
    car_photo: user?.car_photo || '',
    bio: user?.bio || '',
    whatsapp_phone: user?.whatsapp_phone || '',
    telegram_username: user?.telegram_username || '',
    instagram_handle: user?.instagram_handle || '',
    show_socials_in_profile: Boolean(user?.show_socials_in_profile),
    payment_bank: user?.payment_bank || '',
    payment_details: user?.payment_details || '',
  };
}

export default function Settings({
  currentUser,
  onBack,
  onUpdate,
  onAccountDeleted,
  onRegisterBackHandler = null,
}) {
  const { t, i18n } = useTranslation();
  const isKy = Boolean(i18n.language?.startsWith('ky'));
  const [section, setSection] = useState('root');
  const [formData, setFormData] = useState(() => buildInitialForm(currentUser));
  const [loading, setLoading] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState('');
  const [uploadingField, setUploadingField] = useState('');
  const [showPhotoUrl, setShowPhotoUrl] = useState(false);
  const [showCarPhotoUrl, setShowCarPhotoUrl] = useState(false);
  const [showCustomColor, setShowCustomColor] = useState(false);
  const [showCustomBank, setShowCustomBank] = useState(false);
  const [showDeleteModal, setShowDeleteModal] = useState(false);
  const [deleteConfirmed, setDeleteConfirmed] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState('');
  const avatarInputRef = useRef(null);
  const carPhotoInputRef = useRef(null);
  const savedTimerRef = useRef(null);
  const dirtySectionsRef = useRef(new Set());
  const editSeqRef = useRef(0);

  useEffect(() => () => {
    clearTimeout(savedTimerRef.current);
  }, []);

  useEffect(() => {
    if (!currentUser) return;
    const incoming = buildInitialForm(currentUser);
    setFormData((prev) => {
      if (dirtySectionsRef.current.size === 0) return incoming;
      const next = { ...prev };
      for (const [sec, fields] of Object.entries(SECTION_FIELDS)) {
        if (dirtySectionsRef.current.has(sec)) continue;
        for (const field of fields) {
          next[field] = incoming[field];
        }
      }
      return next;
    });
  }, [currentUser]);

  // Register Android hardware Back so sub-screens return to Settings root first.
  useEffect(() => {
    if (typeof onRegisterBackHandler !== 'function') return undefined;
    if (section === 'root') {
      onRegisterBackHandler(null);
      return undefined;
    }
    onRegisterBackHandler(() => {
      setError('');
      setSaved(false);
      setSection('root');
      return true;
    });
    return () => onRegisterBackHandler(null);
  }, [section, onRegisterBackHandler]);

  const openSection = (next) => {
    setError('');
    setSaved(false);
    setSection(next);
  };

  const handleHeaderBack = () => {
    if (section !== 'root') {
      openSection('root');
      return;
    }
    onBack?.();
  };

  const handleLanguageChange = (e) => {
    i18n.changeLanguage(e.target.value);
  };

  const setField = (name, value) => {
    editSeqRef.current += 1;
    const fieldSection = FIELD_TO_SECTION[name];
    if (fieldSection) dirtySectionsRef.current.add(fieldSection);
    setFormData((prev) => ({ ...prev, [name]: value }));
    setSaved(false);
  };

  const handleChange = (e) => {
    const val = e.target.type === 'checkbox' ? e.target.checked : e.target.value;
    setField(e.target.name, val);
  };

  const handleImageFileUpload = async (field, e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setError('');
    if (!isAllowedUploadImage(file)) {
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
    const activeSection = section;
    const fields = SECTION_FIELDS[activeSection];
    if (!fields) return;

    const payload = {};
    for (const field of fields) {
      payload[field] = formData[field];
    }

    setLoading(true);
    setError('');
    const submitSeq = editSeqRef.current;

    try {
      const updatedUser = await api.updateProfile(payload);
      if (editSeqRef.current === submitSeq) {
        dirtySectionsRef.current.delete(activeSection);
      }
      setSaved(true);
      if (onUpdate && updatedUser) onUpdate(updatedUser);
      clearTimeout(savedTimerRef.current);
      savedTimerRef.current = setTimeout(() => setSaved(false), 3000);
    } catch (err) {
      setError(err?.message || t('settings.save_error'));
    } finally {
      setLoading(false);
    }
  };

  const handleDeleteAccount = async () => {
    if (!deleteConfirmed || deleting) return;
    setDeleting(true);
    setDeleteError('');
    try {
      await api.deleteAccount();
      setShowDeleteModal(false);
      onAccountDeleted?.();
    } catch (err) {
      const msg = err?.status === 409
        ? t('settings.delete_active_trip_error')
        : (err?.message || t('settings.delete_error'));
      setDeleteError(msg);
    } finally {
      setDeleting(false);
    }
  };

  const hasPhone = Boolean(currentUser?.phone);
  const formattedPhone = formatDisplayPhone(currentUser?.phone);
  const isVerified = Boolean(hasPhone && currentUser?.is_verified);
  const phoneStatusLabel = !hasPhone
    ? t('settings.value_no_phone')
    : isVerified
      ? t('settings.value_verified')
      : t('settings.value_phone_verify');

  const whatsappSameAsPhone = Boolean(
    hasPhone
    && formData.whatsapp_phone.replace(/\D/g, '') === String(currentUser.phone).replace(/\D/g, ''),
  );

  const matchedColorPreset = findCarColorPreset(formData.car_color);
  const isCustomColor = Boolean(formData.car_color.trim() && !matchedColorPreset);
  const isCustomBank = Boolean(
    formData.payment_bank.trim()
    && !KG_PAYMENT_PRESETS.some((rail) => rail.toLowerCase() === formData.payment_bank.trim().toLowerCase()),
  );

  const showOAuthRow = oauthAnyEnabled && !isNativeApp();
  const oauthProvidersLabel = [
    oauthConfig.google.enabled ? t('settings.linked_google') : null,
    oauthConfig.apple.enabled ? t('settings.linked_apple') : null,
  ].filter(Boolean).join(', ');

  const sectionTitles = {
    root: t('settings.title'),
    profile: t('settings.profile_sub_title'),
    car: t('settings.car_sub_title'),
    payment: t('settings.payment_sub_title'),
    security: t('settings.security_sub_title'),
    oauth: t('settings.row_oauth'),
    privacy: t('settings.row_privacy'),
    admin: t('settings.row_admin'),
  };

  const renderSaveFooter = () => (
    <>
      {error && <div className="error-msg" role="alert">{error}</div>}
      <button
        type="submit"
        className="primary-btn save-btn"
        disabled={loading || saved}
        aria-busy={loading}
      >
        {loading ? <div className="loader-small" aria-hidden="true" /> : <Save size={18} aria-hidden="true" />}
        <span>{saved ? t('settings.saved_success') : t('save')}</span>
      </button>
    </>
  );

  return (
    <div className="settings screen-content">
      <div className="settings-header">
        <button type="button" className="back-btn" onClick={handleHeaderBack} aria-label={t('back')}>
          <ArrowLeft size={24} aria-hidden="true" />
        </button>
        <h2>{sectionTitles[section] || t('settings.title')}</h2>
        <div style={{ width: 24 }} aria-hidden="true" />
      </div>

      {/* Корневой компактный экран-оглавление */}
      {section === 'root' && (
        <div className="settings-hub">
          <button
            type="button"
            className="settings-profile-row glass-panel"
            onClick={() => openSection('profile')}
          >
            <UserAvatar
              photo={formData.photo}
              name={formData.name || currentUser?.name}
              size={52}
              className="settings-hub-avatar"
            />
            <span className="settings-profile-meta">
              <strong className="settings-profile-name">{formData.name || currentUser?.name || t('nav.profile')}</strong>
              <span className="settings-profile-sub">
                {formattedPhone || phoneStatusLabel}
                {isVerified && (
                  <ShieldCheck size={13} color="var(--primary)" aria-hidden="true" />
                )}
              </span>
            </span>
            <ChevronRight size={18} className="settings-row-chevron" aria-hidden="true" />
          </button>

          <div className="settings-group">
            <h3 className="settings-group-label">{t('settings.group_trips')}</h3>
            <div className="settings-group-card glass-panel">
              <button type="button" className="settings-nav-row" onClick={() => openSection('car')}>
                <span className="settings-row-icon"><Car size={17} aria-hidden="true" /></span>
                <span className="settings-row-label">{t('settings.row_car')}</span>
                <span className="settings-row-value">{formData.car_model.trim() || t('settings.value_not_set')}</span>
                <ChevronRight size={16} className="settings-row-chevron" aria-hidden="true" />
              </button>
              <button type="button" className="settings-nav-row" onClick={() => openSection('payment')}>
                <span className="settings-row-icon"><CreditCard size={17} aria-hidden="true" /></span>
                <span className="settings-row-label">{t('settings.row_payment')}</span>
                <span className="settings-row-value">{formData.payment_bank.trim() || t('settings.value_not_set_pl')}</span>
                <ChevronRight size={16} className="settings-row-chevron" aria-hidden="true" />
              </button>
            </div>
          </div>

          <div className="settings-group">
            <h3 className="settings-group-label">{t('settings.group_security')}</h3>
            <div className="settings-group-card glass-panel">
              <button type="button" className="settings-nav-row" onClick={() => openSection('security')}>
                <span className="settings-row-icon"><Shield size={17} aria-hidden="true" /></span>
                <span className="settings-row-label">{t('settings.row_security')}</span>
                <span className={`settings-row-value${isVerified ? ' is-positive' : ' is-warn'}`}>
                  {phoneStatusLabel}
                </span>
                <ChevronRight size={16} className="settings-row-chevron" aria-hidden="true" />
              </button>
              {showOAuthRow && (
                <button type="button" className="settings-nav-row" onClick={() => openSection('oauth')}>
                  <span className="settings-row-icon"><Link2 size={17} aria-hidden="true" /></span>
                  <span className="settings-row-label">{t('settings.row_oauth')}</span>
                  <span className="settings-row-value">{oauthProvidersLabel}</span>
                  <ChevronRight size={16} className="settings-row-chevron" aria-hidden="true" />
                </button>
              )}
            </div>
          </div>

          <div className="settings-group">
            <h3 className="settings-group-label">{t('settings.group_app')}</h3>
            <div className="settings-group-card glass-panel">
              <div className="settings-nav-row is-static">
                <span className="settings-row-icon"><Globe size={17} aria-hidden="true" /></span>
                <label htmlFor="settings-lang-select" className="settings-row-label">
                  {t('settings.language')}
                </label>
                <select
                  id="settings-lang-select"
                  aria-label={t('settings.language')}
                  value={isKy ? 'ky' : 'ru'}
                  onChange={handleLanguageChange}
                  className="settings-inline-select"
                >
                  <option value="ru">Русский</option>
                  <option value="ky">Кыргызча</option>
                </select>
              </div>
              <button type="button" className="settings-nav-row" onClick={() => openSection('privacy')}>
                <span className="settings-row-icon"><FileText size={17} aria-hidden="true" /></span>
                <span className="settings-row-label">{t('settings.row_privacy')}</span>
                <ChevronRight size={16} className="settings-row-chevron" aria-hidden="true" />
              </button>
              {currentUser?.is_admin && (
                <button type="button" className="settings-nav-row" onClick={() => openSection('admin')}>
                  <span className="settings-row-icon"><KeyRound size={17} aria-hidden="true" /></span>
                  <span className="settings-row-label">{t('settings.row_admin')}</span>
                  <ChevronRight size={16} className="settings-row-chevron" aria-hidden="true" />
                </button>
              )}
            </div>
          </div>

          <button
            type="button"
            className="settings-delete-link"
            onClick={() => {
              setDeleteConfirmed(false);
              setDeleteError('');
              setShowDeleteModal(true);
            }}
          >
            <Trash2 size={15} aria-hidden="true" />
            <span>{t('settings.delete_account')}</span>
          </button>
        </div>
      )}

      {/* Подэкран: Профиль и контакты */}
      {section === 'profile' && (
        <form onSubmit={handleSubmit} className="settings-form">
          <div className="settings-section glass-panel">
            <div className="settings-media-row">
              <UserAvatar
                photo={formData.photo}
                name={formData.name || currentUser?.name}
                size={68}
                className="settings-profile-avatar-lg"
              />
              <div className="settings-media-actions">
                <input
                  id="settings-photo-file"
                  ref={avatarInputRef}
                  type="file"
                  accept="image/jpeg,image/png,image/webp"
                  className="sr-only"
                  disabled={Boolean(uploadingField)}
                  onChange={(e) => handleImageFileUpload('photo', e)}
                />
                <label
                  htmlFor="settings-photo-file"
                  className={`settings-upload-btn${uploadingField ? ' is-disabled' : ''}`}
                  aria-disabled={Boolean(uploadingField)}
                >
                  <Upload size={15} aria-hidden="true" />
                  <span>
                    {uploadingField === 'photo'
                      ? t('settings.uploading')
                      : (formData.photo ? t('settings.replace_photo') : t('settings.upload_photo'))}
                  </span>
                </label>
                <button
                  type="button"
                  className="settings-url-toggle"
                  onClick={() => setShowPhotoUrl((prev) => !prev)}
                >
                  {showPhotoUrl ? t('settings.hide_link') : t('settings.paste_link')}
                </button>
              </div>
            </div>

            {showPhotoUrl && (
              <div className="form-group">
                <label htmlFor="settings-photo">{t('settings.photo_url')}</label>
                <input
                  id="settings-photo"
                  type="text"
                  name="photo"
                  value={formData.photo}
                  onChange={handleChange}
                  placeholder="https://..."
                />
              </div>
            )}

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
              <label htmlFor="settings-bio">{t('settings.bio_label')}</label>
              <textarea
                id="settings-bio"
                name="bio"
                rows={3}
                maxLength={500}
                value={formData.bio}
                onChange={handleChange}
                placeholder={t('settings.bio_placeholder')}
                className="settings-textarea"
              />
            </div>
          </div>

          <div className="settings-section glass-panel">
            <div className="section-title">
              <Smartphone size={18} color="var(--primary)" aria-hidden="true" />
              <span>{t('settings.contacts_title')}</span>
            </div>

            {hasPhone && (
              <label className="settings-check-row">
                <input
                  type="checkbox"
                  checked={whatsappSameAsPhone}
                  onChange={(e) => {
                    setField('whatsapp_phone', e.target.checked ? formattedPhone : '');
                  }}
                />
                <span>{t('settings.whatsapp_same_phone')}</span>
              </label>
            )}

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

            <div className="form-group settings-pair-row">
              <div className="settings-pair-col">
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
              <div className="settings-pair-col">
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

            <label className="settings-check-row">
              <input
                type="checkbox"
                name="show_socials_in_profile"
                checked={Boolean(formData.show_socials_in_profile)}
                onChange={handleChange}
              />
              <span>{t('settings.show_socials_public')}</span>
            </label>
          </div>

          {renderSaveFooter()}
        </form>
      )}

      {/* Подэкран: Данные автомобиля */}
      {section === 'car' && (
        <form onSubmit={handleSubmit} className="settings-form">
          <div className="settings-section glass-panel">
            <div className="form-group">
              <label htmlFor="settings-car-model">{t('settings.car_model')}</label>
              <input
                id="settings-car-model"
                type="text"
                name="car_model"
                value={formData.car_model}
                onChange={handleChange}
                placeholder={t('settings.car_model_placeholder')}
              />
            </div>

            <div className="form-group">
              <span className="settings-field-label" id="settings-car-color-label">{t('settings.car_color')}</span>
              <div className="settings-preset-chips" role="group" aria-labelledby="settings-car-color-label">
                {CAR_COLOR_PRESETS.map((preset) => {
                  const label = isKy ? preset.ky : preset.ru;
                  const active = matchedColorPreset?.key === preset.key;
                  return (
                    <button
                      key={preset.key}
                      type="button"
                      className={`settings-preset-chip${active ? ' is-active' : ''}`}
                      aria-pressed={active}
                      onClick={() => {
                        setShowCustomColor(false);
                        // Store canonical RU label so RU<->KY switches keep chip matching
                        // and existing app surfaces render a readable color name.
                        setField('car_color', preset.ru);
                      }}
                    >
                      <span className="settings-color-dot" style={{ background: preset.hex }} aria-hidden="true" />
                      <span>{label}</span>
                    </button>
                  );
                })}
                <button
                  type="button"
                  className={`settings-preset-chip${(showCustomColor || isCustomColor) ? ' is-active' : ''}`}
                  aria-pressed={showCustomColor || isCustomColor}
                  onClick={() => setShowCustomColor((prev) => !prev)}
                >
                  {t('settings.other_option')}
                </button>
              </div>
              {(showCustomColor || isCustomColor) && (
                <input
                  id="settings-car-color"
                  type="text"
                  name="car_color"
                  aria-label={t('settings.car_color')}
                  value={formData.car_color}
                  onChange={handleChange}
                  placeholder={t('settings.car_color_placeholder')}
                  style={{ marginTop: 8 }}
                />
              )}
            </div>

            <div className="form-group">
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

            <div className="form-group">
              <span className="settings-field-label">{t('settings.car_photo_label')}</span>
              {formData.car_photo && (
                <img
                  key={formData.car_photo}
                  src={formData.car_photo}
                  alt={t('settings.car_photo_preview')}
                  className="settings-car-preview"
                  onError={(e) => { /** @type {HTMLImageElement} */ (e.target).style.display = 'none'; }}
                />
              )}
              <div className="settings-media-inline">
                <input
                  id="settings-car-photo-file"
                  ref={carPhotoInputRef}
                  type="file"
                  accept="image/jpeg,image/png,image/webp"
                  className="sr-only"
                  disabled={Boolean(uploadingField)}
                  onChange={(e) => handleImageFileUpload('car_photo', e)}
                />
                <label
                  htmlFor="settings-car-photo-file"
                  className={`settings-upload-btn${uploadingField ? ' is-disabled' : ''}`}
                  aria-disabled={Boolean(uploadingField)}
                >
                  <Upload size={15} aria-hidden="true" />
                  <span>
                    {uploadingField === 'car_photo'
                      ? t('settings.uploading')
                      : (formData.car_photo ? t('settings.replace_photo') : t('settings.upload_car_photo'))}
                  </span>
                </label>
                <button
                  type="button"
                  className="settings-url-toggle"
                  onClick={() => setShowCarPhotoUrl((prev) => !prev)}
                >
                  {showCarPhotoUrl ? t('settings.hide_link') : t('settings.paste_link')}
                </button>
              </div>
              {showCarPhotoUrl && (
                <input
                  id="settings-car-photo"
                  type="text"
                  name="car_photo"
                  value={formData.car_photo}
                  onChange={handleChange}
                  placeholder="https://..."
                  style={{ marginTop: 8 }}
                />
              )}
            </div>
          </div>

          {renderSaveFooter()}
        </form>
      )}

      {/* Подэкран: Реквизиты */}
      {section === 'payment' && (
        <form onSubmit={handleSubmit} className="settings-form">
          <div className="settings-section glass-panel">
            <div className="form-group">
              <span className="settings-field-label" id="settings-payment-bank-label">{t('settings.payment_bank')}</span>
              <div className="settings-preset-chips" role="group" aria-labelledby="settings-payment-bank-label">
                {KG_PAYMENT_PRESETS.map((rail) => {
                  const active = formData.payment_bank.trim().toLowerCase() === rail.toLowerCase();
                  return (
                    <button
                      key={rail}
                      type="button"
                      className={`settings-preset-chip${active ? ' is-active' : ''}`}
                      aria-pressed={active}
                      onClick={() => {
                        setShowCustomBank(false);
                        setField('payment_bank', rail);
                      }}
                    >
                      {rail}
                    </button>
                  );
                })}
                <button
                  type="button"
                  className={`settings-preset-chip${(showCustomBank || isCustomBank) ? ' is-active' : ''}`}
                  aria-pressed={showCustomBank || isCustomBank}
                  onClick={() => setShowCustomBank((prev) => !prev)}
                >
                  {t('settings.other_option')}
                </button>
              </div>
              {(showCustomBank || isCustomBank) && (
                <input
                  id="settings-payment-bank"
                  type="text"
                  name="payment_bank"
                  aria-label={t('settings.payment_bank')}
                  value={formData.payment_bank}
                  onChange={handleChange}
                  placeholder={t('settings.payment_bank_placeholder')}
                  maxLength={80}
                  style={{ marginTop: 8 }}
                />
              )}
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
              <p className="settings-field-hint">{t('settings.payment_hint')}</p>
            </div>
          </div>

          {renderSaveFooter()}
        </form>
      )}

      {/* Подэкран: Телефон, верификация и резервный пароль (правильный порядок!) */}
      {section === 'security' && (
        <div className="settings-stack">
          <section
            className={`settings-section glass-panel settings-verify-card${isVerified ? ' is-verified' : ' is-needs-action'}`}
            aria-labelledby="settings-phone-heading"
          >
            <div className="section-title" id="settings-phone-heading">
              {isVerified ? (
                <ShieldCheck size={18} color="var(--primary)" aria-hidden="true" />
              ) : (
                <ShieldAlert size={18} color="var(--warning)" aria-hidden="true" />
              )}
              <span>{t('settings.phone_and_verification')}</span>
            </div>

            {hasPhone ? (
              <div className="settings-phone-summary">
                <div className="settings-phone-row">
                  <span className="settings-phone-label">{t('settings.your_phone')}</span>
                  <strong>{formattedPhone}</strong>
                </div>
                <div className="settings-phone-row">
                  <span className="settings-phone-label">{t('settings.status_label')}</span>
                  <span className={`settings-status-pill${isVerified ? ' is-verified' : ' is-warn'}`}>
                    {isVerified ? t('settings.status_verified') : t('settings.status_basic')}
                  </span>
                </div>
              </div>
            ) : (
              <PhoneBindSection currentUser={currentUser} onUpdate={onUpdate} embedded />
            )}
          </section>

          <AccountSecuritySection currentUser={currentUser} onUpdate={onUpdate} />
        </div>
      )}

      {/* Подэкран: Связанные аккаунты */}
      {section === 'oauth' && (
        <div className="settings-stack">
          <LinkedOAuthSection userId={currentUser?.id} />
        </div>
      )}

      {/* Подэкран: Данные и конфиденциальность (без кнопки удаления рядом с JSON) */}
      {section === 'privacy' && (
        <div className="settings-stack">
          <PrivacySection onAccountDeleted={onAccountDeleted} showDeleteButton={false} />
        </div>
      )}

      {/* Подэкран: Модерация (только для админов) */}
      {section === 'admin' && currentUser?.is_admin && (
        <div className="settings-stack">
          <AdminModerationPanel />
        </div>
      )}

      {showDeleteModal && (
        <DeleteAccountModal
          confirmed={deleteConfirmed}
          deleting={deleting}
          error={deleteError}
          onToggleConfirm={setDeleteConfirmed}
          onClose={() => setShowDeleteModal(false)}
          onConfirm={handleDeleteAccount}
        />
      )}
    </div>
  );
}
