import React, { useEffect, useRef, useState } from 'react';
import { ArrowLeft, Save, Car, User, Camera, ShieldAlert, Globe, CreditCard, Smartphone, FileText, Upload } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { api } from '../utils/api';
import { isAllowedUploadImage, prepareUploadImage } from '../utils/imageUpload';
import { CAR_COLOR_PRESETS, KG_PAYMENT_PRESETS } from '../utils/carColors';
import AdminModerationPanel from './AdminModerationPanel';
import AccountSecuritySection from './settings/AccountSecuritySection';
import LinkedOAuthSection from './settings/LinkedOAuthSection';
import PhoneBindSection from './settings/PhoneBindSection';
import PrivacySection from './settings/PrivacySection';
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
  const savedTimerRef = useRef(null);
  const dirtyRef = useRef(false);
  const editSeqRef = useRef(0);

  useEffect(() => () => {
    clearTimeout(savedTimerRef.current);
  }, []);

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

  const handleLanguageChange = (e) => {
    i18n.changeLanguage(e.target.value);
  };

  const setField = (name, value) => {
    editSeqRef.current += 1;
    dirtyRef.current = true;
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
    setLoading(true);
    setError('');
    const submitSeq = editSeqRef.current;

    try {
      const updatedUser = await api.updateProfile(formData);
      if (editSeqRef.current === submitSeq) {
        dirtyRef.current = false;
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
              value={i18n.language?.startsWith('ky') ? 'ky' : 'ru'}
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
                key={formData.photo}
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
                <span>{uploadingField === 'photo' ? t('settings.uploading') : t('settings.upload_photo')}</span>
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
              className="settings-textarea"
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

          <div className="form-group">
            <div className="settings-pair-row">
              <div className="settings-pair-col">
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
              <div className="settings-pair-col">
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
            <div className="settings-preset-chips" role="group" aria-label={t('settings.car_colors_aria')}>
              {CAR_COLOR_PRESETS.map((preset) => {
                const label = i18n.language?.startsWith('ky') ? preset.ky : preset.ru;
                const active = formData.car_color.trim().toLowerCase() === label.toLowerCase();
                return (
                  <button
                    key={preset.key}
                    type="button"
                    className={`settings-preset-chip${active ? ' is-active' : ''}`}
                    aria-pressed={active}
                    onClick={() => setField('car_color', label)}
                  >
                    <span className="settings-color-dot" style={{ background: preset.hex }} aria-hidden="true" />
                    <span>{label}</span>
                  </button>
                );
              })}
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
                key={formData.car_photo}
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
                <span>{uploadingField === 'car_photo' ? t('settings.uploading') : t('settings.upload_car_photo')}</span>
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
            <div className="settings-preset-chips" role="group" aria-label={t('settings.payment_rails_aria')}>
              {KG_PAYMENT_PRESETS.map((rail) => {
                const active = formData.payment_bank.trim().toLowerCase() === rail.toLowerCase();
                return (
                  <button
                    key={rail}
                    type="button"
                    className={`settings-preset-chip${active ? ' is-active' : ''}`}
                    aria-pressed={active}
                    onClick={() => setField('payment_bank', rail)}
                  >
                    {rail}
                  </button>
                );
              })}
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
            {t('settings.your_phone')}{' '}
            <b>
              {typeof currentUser?.phone === 'string' && /^\+996\d{9}$/.test(currentUser.phone)
                ? `${currentUser.phone.slice(0, 4)} ${currentUser.phone.slice(4, 7)} ${currentUser.phone.slice(7, 10)} ${currentUser.phone.slice(10, 13)}`
                : currentUser?.phone}
            </b>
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

      <AccountSecuritySection currentUser={currentUser} onUpdate={onUpdate} />

      <PhoneBindSection currentUser={currentUser} onUpdate={onUpdate} />

      <LinkedOAuthSection userId={currentUser?.id} />

      <PrivacySection onAccountDeleted={onAccountDeleted} />

      {currentUser?.is_admin && <AdminModerationPanel />}

    </div>
  );
}
