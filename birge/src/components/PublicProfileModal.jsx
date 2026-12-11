import React, { useEffect, useRef, useState } from 'react';
import {
  Car,
  ExternalLink,
  MessageCircle,
  Phone,
  ShieldCheck,
  Star,
  User as UserIcon,
  X,
} from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { api } from '../utils/api';
import { openExternalUrl } from '../utils/platform';
import './ReviewModal.css';
import './PublicProfileModal.css';

function buildWhatsAppUrl(phone) {
  const digits = String(phone || '').replace(/\D/g, '');
  return digits ? `https://wa.me/${digits}` : null;
}

function buildTelegramUrl(username) {
  const clean = String(username || '').trim().replace(/^@+/, '');
  return /^[A-Za-z0-9_]{3,64}$/.test(clean) ? `https://t.me/${clean}` : null;
}

function buildInstagramUrl(handle) {
  const clean = String(handle || '').trim().replace(/^@+/, '');
  return /^[A-Za-z0-9._]{1,64}$/.test(clean) ? `https://instagram.com/${clean}` : null;
}

export default function PublicProfileModal({
  userId,
  initialUser = null,
  trip = null,
  onClose,
  onAskTrip = null,
}) {
  const { t } = useTranslation();
  const [profile, setProfile] = useState(initialUser);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(false);
  const dialogRef = useRef(null);
  const onCloseRef = useRef(onClose);

  useEffect(() => {
    onCloseRef.current = onClose;
  }, [onClose]);

  useEffect(() => {
    const prev = /** @type {HTMLElement | null} */ (document.activeElement);
    const focusTarget = /** @type {HTMLElement | null} */ (
      dialogRef.current?.querySelector('button:not(.public-profile-close), a[href], input, button')
    );
    focusTarget?.focus();
    const onKeyDown = (event) => {
      if (event.key === 'Escape') {
        event.preventDefault();
        onCloseRef.current?.();
      }
    };
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('keydown', onKeyDown);
      prev?.focus?.();
    };
  }, []);

  useEffect(() => {
    let cancelled = false;
    if (!userId || typeof api.getUserPublicProfile !== 'function') {
      setLoading(false);
      return undefined;
    }
    setLoading(true);
    setError(false);
    api.getUserPublicProfile(userId)
      .then((data) => {
        if (!cancelled && data) setProfile(data);
      })
      .catch(() => {
        if (!cancelled) setError(true);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => { cancelled = true; };
  }, [userId]);

  const name = profile?.name?.trim() || t('feed.anonymous');
  const avatarSrc = profile?.photo || `https://i.pravatar.cc/150?u=${userId}`;
  const rating = Number(profile?.trust_rating ?? 5.0);
  const waUrl = buildWhatsAppUrl(profile?.whatsapp_phone);
  const tgUrl = buildTelegramUrl(profile?.telegram_username);
  const igUrl = buildInstagramUrl(profile?.instagram_handle);
  const hasSocials = Boolean(waUrl || tgUrl || igUrl);

  return (
    <div
      className="modal-overlay"
      onClick={(e) => {
        if (/** @type {HTMLElement} */ (e.target).classList?.contains('modal-overlay')) onClose();
      }}
    >
      <div
        ref={dialogRef}
        className="review-modal public-profile-modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="public-profile-title"
      >
        <div className="public-profile-topbar">
          <div className="public-profile-identity">
            <img src={avatarSrc} alt={name} className="public-profile-avatar" />
            <div className="public-profile-headcopy">
              <div className="public-profile-name-row">
                <h3 id="public-profile-title">{name}</h3>
                {profile?.is_verified && (
                  <span className="public-profile-verified" title={t('profile_modal.verified')}>
                    <ShieldCheck size={14} aria-hidden="true" />
                  </span>
                )}
              </div>
              <div className="public-profile-sub">
                <span className="public-profile-rating">
                  <Star size={13} fill="currentColor" aria-hidden="true" />
                  {Number.isFinite(rating) ? rating.toFixed(1) : '5.0'}
                </span>
                {profile?.registered_since && (
                  <span>· {t('profile_modal.since', { year: profile.registered_since })}</span>
                )}
                {typeof profile?.reviews_count === 'number' && (
                  <span>· {t('profile_modal.reviews_count', { count: profile.reviews_count })}</span>
                )}
              </div>
            </div>
          </div>

          <button
            type="button"
            className="public-profile-close"
            onClick={onClose}
            aria-label={t('common.close')}
          >
            <X size={18} aria-hidden="true" />
          </button>
        </div>

        <div className="public-profile-body">
          {loading && !profile && (
            <p className="public-profile-status">{t('profile_modal.loading')}</p>
          )}
          {!loading && error && !profile && (
            <p className="public-profile-status error">{t('profile_modal.load_error')}</p>
          )}

          {profile?.bio && (
            <div className="public-profile-block">
              <div className="public-profile-label">
                <UserIcon size={13} aria-hidden="true" />
                <span>{t('profile_modal.bio_title')}</span>
              </div>
              <p className="public-profile-bio">{profile.bio}</p>
            </div>
          )}

          {(profile?.car_model || profile?.car_photo || profile?.car_color) && (
            <div className="public-profile-block">
              <div className="public-profile-label">
                <Car size={13} aria-hidden="true" />
                <span>{t('profile_modal.car_title')}</span>
              </div>
              {profile.car_photo && (
                <img
                  src={profile.car_photo}
                  alt={t('profile_modal.car_photo_alt')}
                  className="public-profile-car-photo"
                  onError={(e) => { e.currentTarget.style.display = 'none'; }}
                />
              )}
              <div className="public-profile-car-tags">
                {profile.car_model && <span className="public-profile-chip">{profile.car_model}</span>}
                {profile.car_color && <span className="public-profile-chip">{profile.car_color}</span>}
                {profile.car_plate && (
                  <span className="public-profile-chip plate">{profile.car_plate.toUpperCase()}</span>
                )}
              </div>
            </div>
          )}

          <div className="public-profile-block">
            <div className="public-profile-label">
              <Phone size={13} aria-hidden="true" />
              <span>{t('profile_modal.contacts_title')}</span>
            </div>
            {hasSocials ? (
              <div className="public-profile-socials">
                {waUrl && (
                  <button
                    type="button"
                    className="public-profile-social-btn"
                    onClick={() => openExternalUrl(waUrl)}
                  >
                    <span>WhatsApp: {profile.whatsapp_phone}</span>
                    <ExternalLink size={12} aria-hidden="true" />
                  </button>
                )}
                {tgUrl && (
                  <button
                    type="button"
                    className="public-profile-social-btn"
                    onClick={() => openExternalUrl(tgUrl)}
                  >
                    <span>Telegram: @{profile.telegram_username}</span>
                    <ExternalLink size={12} aria-hidden="true" />
                  </button>
                )}
                {igUrl && (
                  <button
                    type="button"
                    className="public-profile-social-btn"
                    onClick={() => openExternalUrl(igUrl)}
                  >
                    <span>Instagram: @{profile.instagram_handle}</span>
                    <ExternalLink size={12} aria-hidden="true" />
                  </button>
                )}
              </div>
            ) : (
              <p className="public-profile-muted">{t('profile_modal.contacts_hidden')}</p>
            )}
          </div>

          <div className="public-profile-block">
            <div className="public-profile-label">
              <Star size={13} aria-hidden="true" />
              <span>{t('profile_modal.reviews_title')}</span>
            </div>
            {Array.isArray(profile?.recent_reviews) && profile.recent_reviews.length > 0 ? (
              <ul className="public-profile-reviews">
                {profile.recent_reviews.map((rev) => (
                  <li key={rev.id} className="public-profile-review">
                    <div className="public-profile-review-top">
                      <strong>{rev.author_name || t('feed.anonymous')}</strong>
                      <span>★ {rev.rating || 5}</span>
                    </div>
                    {rev.text && <p>{rev.text}</p>}
                  </li>
                ))}
              </ul>
            ) : (
              <p className="public-profile-muted">{t('profile_modal.no_reviews')}</p>
            )}
          </div>
        </div>

        {trip && typeof onAskTrip === 'function' && (
          <button
            type="button"
            className="primary-btn public-profile-ask-btn"
            onClick={() => {
              onClose();
              onAskTrip(trip);
            }}
          >
            <MessageCircle size={16} aria-hidden="true" />
            <span>{t('profile_modal.ask_trip_btn')}</span>
          </button>
        )}
      </div>
    </div>
  );
}
