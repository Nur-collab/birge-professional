import React, { useState, useEffect, useMemo } from 'react';
import {
  ArrowLeft,
  Camera,
  Car,
  ChevronRight,
  Clock,
  ExternalLink,
  Loader,
  Lock,
  RotateCw,
  Settings,
  ShieldAlert,
  ShieldCheck,
  Star,
} from 'lucide-react';
import { useTranslation } from 'react-i18next';
import UserAvatar from '../components/UserAvatar';
import { api } from '../utils/api';
import { isAllowedUploadImage, prepareUploadImage } from '../utils/imageUpload';
import { isNativeApp, openExternalUrl, showSystemNotificationSafely } from '../utils/platform';
import { formatUserRating } from '../utils/rating';
import './Profile.css';

const INITIAL_REVIEWS_VISIBLE = 3;

export default function Profile({ currentUser: userProp, onUpdate, onShowSettings, onShowHistory, onBack }) {
  const { t } = useTranslation();
  const [user, setUser] = useState(userProp || null);
  const [error, setError] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState('');
  const [verifyLoading, setVerifyLoading] = useState(false);
  const [verifyResult, setVerifyResult] = useState(null);
  const [showAllReviews, setShowAllReviews] = useState(false);

  const handlePhotoUpload = async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;

    setUploadError('');
    if (!isAllowedUploadImage(file)) {
      setUploadError(t('profile.err_image_type'));
      e.target.value = '';
      return;
    }
    if (file.size > 5 * 1024 * 1024) {
      setUploadError(t('profile.err_image_size'));
      e.target.value = '';
      return;
    }

    setUploading(true);
    try {
      const preparedFile = await prepareUploadImage(file);
      const updatedUser = await api.uploadProfilePhoto(preparedFile);
      setUser(updatedUser);
      onUpdate?.(updatedUser);
      showSystemNotificationSafely('Birge', { body: t('profile.photo_updated') });
    } catch (err) {
      setUploadError(err.message || t('profile.err_image_upload'));
    } finally {
      setUploading(false);
      e.target.value = '';
    }
  };

  const handleVerify = async () => {
    setVerifyLoading(true);
    setVerifyResult(null);
    try {
      const result = await api.verifyAccount();
      setVerifyResult(result || { status: 'error', message: t('profile.err_connection') });
      if (result?.status === 'verified') {
        setUser((prev) => {
          const next = prev ? { ...prev, is_verified: true } : prev;
          if (next) onUpdate?.(next);
          return next;
        });
      }
    } catch (e) {
      setVerifyResult({ status: 'error', message: e.message || t('profile.err_connection') });
    } finally {
      setVerifyLoading(false);
    }
  };

  useEffect(() => {
    if (userProp) {
      setUser(userProp);
      setError(false);
    } else {
      setError(false);
      api.getCurrentUser().then((data) => {
        if (data) setUser(data);
        else setError(true);
      }).catch(() => setError(true));
    }
  }, [userProp]);

  const sortedReviews = useMemo(() => {
    const list = Array.isArray(user?.reviews) ? [...user.reviews] : [];
    // Prefer reviews with actual text first among equally recent entries, keeping newest first overall.
    return list.sort((a, b) => (Number(b?.id) || 0) - (Number(a?.id) || 0));
  }, [user?.reviews]);

  const visibleReviews = showAllReviews
    ? sortedReviews
    : sortedReviews.slice(0, INITIAL_REVIEWS_VISIBLE);
  const hiddenCount = Math.max(0, sortedReviews.length - INITIAL_REVIEWS_VISIBLE);

  if (!user && error) {
    return (
      <div className="profile screen-content profile-center-state">
        <ShieldAlert size={40} color="var(--danger)" aria-hidden="true" />
        <p className="profile-state-text">{t('profile.backend_unavailable')}<br />{t('profile.try_later')}</p>
        <button
          type="button"
          className="primary-btn profile-retry-btn"
          onClick={() => {
            setError(false);
            api.getCurrentUser().then((data) => { if (data) setUser(data); else setError(true); }).catch(() => setError(true));
          }}
        >
          {t('common.retry')}
        </button>
      </div>
    );
  }

  if (!user) {
    return (
      <div className="profile screen-content profile-center-state">
        <Loader className="spin-loader" size={32} color="var(--primary)" aria-hidden="true" />
      </div>
    );
  }

  const formattedPhone = typeof user.phone === 'string' && /^\+996\d{9}$/.test(user.phone)
    ? `${user.phone.slice(0, 4)} ${user.phone.slice(4, 7)} ${user.phone.slice(7, 10)} ${user.phone.slice(10, 13)}`
    : user.phone;

  const hasReviews = sortedReviews.length > 0;
  const ratingText = formatUserRating(user.trust_rating, sortedReviews.length) || t('rating.new');

  return (
    <div className="profile screen-content">
      {(onBack || onShowSettings) && (
        <div className="profile-top-bar">
          {onBack ? (
            <button type="button" className="back-btn" onClick={onBack} aria-label={t('back')}>
              <ArrowLeft size={22} aria-hidden="true" />
            </button>
          ) : (
            <div style={{ width: 42 }} aria-hidden="true" />
          )}
          <h2 className="profile-top-title">{t('profile.title')}</h2>
          {onShowSettings ? (
            <button
              type="button"
              className="profile-icon-action"
              onClick={onShowSettings}
              aria-label={t('profile.settings')}
              title={t('profile.settings')}
            >
              <Settings size={20} aria-hidden="true" />
            </button>
          ) : (
            <div style={{ width: 42 }} aria-hidden="true" />
          )}
        </div>
      )}

      <div className="profile-header glass-panel">
        <label htmlFor="profile-photo-input" className="avatar-container">
          <div className="avatar-clip">
            {uploading ? (
              <div className="avatar-loader">
                <Loader size={24} color="var(--on-primary)" className="spin-loader" aria-hidden="true" />
              </div>
            ) : (
              <UserAvatar
                photo={user.photo}
                name={user.name}
                size={88}
                className="profile-avatar"
              />
            )}
          </div>
          <span className="avatar-camera-badge" aria-hidden="true">
            <Camera size={14} />
          </span>
        </label>
        <input
          id="profile-photo-input"
          type="file"
          className="sr-only"
          disabled={uploading}
          onChange={handlePhotoUpload}
          accept="image/jpeg,image/png,image/webp"
          aria-label={t('profile.choose_photo_aria')}
        />

        <div className="profile-name-row">
          <h2>{user.name}</h2>
          {user.is_verified && (
            <span
              className="profile-name-verified"
              role="img"
              title={t('profile.verified_badge')}
              aria-label={t('profile.verified_badge')}
            >
              <ShieldCheck size={17} aria-hidden="true" />
            </span>
          )}
        </div>

        <p className="user-phone">
          <span>{formattedPhone}</span>
          <span className="user-phone-private">
            <Lock size={11} aria-hidden="true" />
            <span>{t('profile.phone_private')}</span>
          </span>
        </p>

        {user.bio && (
          <p className="profile-bio">{user.bio}</p>
        )}

        {uploadError && (
          <p role="alert" className="profile-upload-err">{uploadError}</p>
        )}

        <div className="stats-row">
          <div className="stat-item">
            <div className="stat-value">
              <Star size={15} fill="var(--warning)" color="var(--warning)" aria-hidden="true" />
              <span>{ratingText}</span>
            </div>
            <div className="stat-label">{t('profile.rating')}</div>
          </div>
          <div className="stat-divider" aria-hidden="true" />
          <div className="stat-item">
            <div className="stat-value">{sortedReviews.length}</div>
            <div className="stat-label">{t('profile.reviews')}</div>
          </div>
          <div className="stat-divider" aria-hidden="true" />
          <div className="stat-item">
            <div className="stat-value">{user.registered_since}</div>
            <div className="stat-label">{t('profile.since')}</div>
          </div>
        </div>
      </div>

      {(user.car_model || (user.trips_today || 0) > 0 || (user.late_cancellations || 0) > 0) && (
        <div className="limits-card glass-panel">
          <div className="limits-header">
            <div className="limits-title">
              <Car size={17} color="var(--primary)" aria-hidden="true" />
              <span>{t('profile.trips_today')}</span>
            </div>
            <div className="limits-count">{user.trips_today || 0} / 3</div>
          </div>
          <div
            className="progress-bar"
            role="progressbar"
            aria-label={t('profile.trips_today_aria')}
            aria-valuemin={0}
            aria-valuemax={3}
            aria-valuenow={Math.min(user.trips_today || 0, 3)}
          >
            <div
              className="progress-fill"
              style={{
                width: `${Math.min(100, ((user.trips_today || 0) / 3) * 100)}%`,
                background: (user.trips_today || 0) >= 3 ? 'var(--danger)' : 'var(--primary)',
              }}
            />
          </div>
          <p className="limits-hint">{t('profile.trips_hint')}</p>
          {(user.late_cancellations || 0) > 0 && (
            <p className="limits-hint is-warn">
              {t('profile.late_cancels', { count: user.late_cancellations })}
            </p>
          )}
        </div>
      )}

      {/* Карточка машины */}
      <button type="button" className="car-card glass-panel" onClick={onShowSettings}>
        <div className="car-card-head">
          <span className="car-card-title">
            <Car size={17} color={(user.car_model || user.car_photo) ? 'var(--warning)' : 'var(--text-subtle)'} aria-hidden="true" />
            <span>{t('profile.my_car')}</span>
          </span>
          {!user.car_model && !user.car_photo && (
            <span className="car-add-cta">{t('profile.add_car_cta')}</span>
          )}
        </div>

        {user.car_model || user.car_photo ? (
          <div className="car-card-body">
            {user.car_photo ? (
              <img
                src={user.car_photo}
                alt={t('profile_modal.car_photo_alt')}
                className="car-card-thumb"
              />
            ) : (
              <div className="car-card-thumb-fallback" aria-hidden="true">
                <Car size={22} />
              </div>
            )}
            <div className="car-card-info">
              <div className="car-card-model">
                {user.car_model || t('settings.car_photo_label')}
              </div>
              <div className="car-card-badges">
                {user.car_color && (
                  <span className="car-color-pill">{user.car_color}</span>
                )}
                {user.car_plate && (
                  <span className="car-plate-pill">{user.car_plate.toUpperCase()}</span>
                )}
              </div>
            </div>
            <ChevronRight size={18} color="var(--text-subtle)" aria-hidden="true" />
          </div>
        ) : (
          <div className="car-empty-box">
            <p>{t('profile.add_car_hint')}</p>
          </div>
        )}
      </button>

      {/* Показываем карточку верификации ТОЛЬКО когда аккаунт ещё не подтверждён */}
      {!user.is_verified && (
        <div className="glass-panel profile-verify-card">
          <div className="profile-verify-head">
            <div className="profile-verify-icon" aria-hidden="true">
              <ShieldCheck size={19} />
            </div>
            <div>
              <div className="profile-verify-title">{t('profile.verify_title')}</div>
              <div className="profile-verify-desc">{t('profile.verify_desc')}</div>
            </div>
          </div>

          {verifyResult && (
            <div
              role="status"
              aria-live="polite"
              className={`profile-verify-status is-${verifyResult.status === 'verified' ? 'ok' : verifyResult.status === 'need_telegram' ? 'warn' : 'err'}`}
            >
              {verifyResult.message}
            </div>
          )}

          {verifyResult?.status === 'need_telegram' && verifyResult.bot_url && (
            <a
              href={verifyResult.bot_url}
              target="_blank"
              rel="noopener noreferrer"
              onClick={(e) => {
                if (isNativeApp()) {
                  e.preventDefault();
                  void openExternalUrl(verifyResult.bot_url);
                }
              }}
              className="profile-verify-bot-link"
            >
              <ExternalLink size={15} aria-hidden="true" />
              <span>{t('profile.open_tg_bot')}</span>
            </a>
          )}

          {verifyResult?.status !== 'verified' && (
            <button
              type="button"
              onClick={handleVerify}
              disabled={verifyLoading}
              aria-busy={verifyLoading}
              className="primary-btn profile-verify-btn"
            >
              {verifyLoading ? (
                <><Loader size={16} className="spin-loader" aria-hidden="true" /> {t('profile.verifying')}</>
              ) : verifyResult?.status === 'need_telegram' ? (
                <><RotateCw size={15} aria-hidden="true" /> {t('profile.check_again')}</>
              ) : (
                <><ShieldCheck size={16} aria-hidden="true" /> {t('profile.verify_via_tg')}</>
              )}
            </button>
          )}
        </div>
      )}

      {/* Компактная строка перехода в Историю поездок выше отзывов */}
      {onShowHistory && (
        <button type="button" className="profile-nav-row glass-panel" onClick={onShowHistory}>
          <span className="profile-nav-icon" aria-hidden="true">
            <Clock size={17} />
          </span>
          <span className="profile-nav-label">{t('profile.history')}</span>
          <ChevronRight size={17} color="var(--text-subtle)" aria-hidden="true" />
        </button>
      )}

      {/* Отзывы — без пустых кавычек, компактные карточки, до 3 по умолчанию */}
      <div className="reviews-section">
        <div className="reviews-section-head">
          <h3>{t('profile.reviews_title')}</h3>
          {hasReviews && <span className="reviews-count-pill">{sortedReviews.length}</span>}
        </div>

        {!hasReviews ? (
          <p className="no-reviews">{t('profile.no_reviews')}</p>
        ) : (
          <>
            <div className="reviews-list">
              {visibleReviews.map((review) => {
                const stars = Math.max(0, Math.min(5, Math.floor(Number(review.rating) || 0)));
                const cleanText = String(review.text || '').trim();
                return (
                  <div key={review.id} className="review-card glass-panel">
                    <div className="review-header">
                      <UserAvatar
                        photo=""
                        name={review.author_name || t('feed.anonymous')}
                        size={28}
                        className="review-avatar"
                      />
                      <span className="review-author">{review.author_name}</span>
                      <div className="review-rating" aria-label={`${stars} / 5`}>
                        {[...Array(stars)].map((_, i) => (
                          <Star key={i} size={12} fill="var(--warning)" color="var(--warning)" aria-hidden="true" />
                        ))}
                      </div>
                    </div>
                    {cleanText && <p className="review-text">{cleanText}</p>}
                  </div>
                );
              })}
            </div>

            {hiddenCount > 0 && (
              <button
                type="button"
                className="reviews-toggle-btn"
                onClick={() => setShowAllReviews((prev) => !prev)}
              >
                {showAllReviews
                  ? t('profile.collapse_reviews')
                  : t('profile.show_all_reviews', { count: sortedReviews.length })}
              </button>
            )}
          </>
        )}
      </div>
    </div>
  );
}
