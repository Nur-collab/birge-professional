import React from 'react';
import { Navigation, Trash2, RotateCcw, Clock, Car, User } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import './ResumeTripBanner.css';

/**
 * ResumeTripBanner — всплывает снизу если у пользователя есть
 * незавершённая active-поездка (закрыл приложение во время поиска).
 *
 * Props:
 *  trip     {object}   — данные поездки из /users/me/active-trip
 *  onResume {function} — возобновить поиск
 *  onDiscard {function} — удалить и начать заново
 */
export default function ResumeTripBanner({ trip, onResume, onDiscard }) {
  const { t } = useTranslation();
  if (!trip?.found) return null;

  const isDriver = trip.role === 'driver';
  const roleLabel = isDriver ? t('dash.role_driver') : t('dash.role_passenger');
  const roleColor = isDriver ? 'var(--warning)' : 'var(--primary)';
  const roleSurface = isDriver ? 'var(--warning-soft)' : 'var(--accent-soft)';

  return (
    <div className="resume-banner" role="region" aria-label={t('resume.aria')}>
      <div className="resume-banner-card">
        {/* Иконка */}
        <div
          className="resume-banner-icon"
          style={{ background: roleSurface, color: roleColor }}
        >
          <RotateCcw size={20} aria-hidden="true" />
        </div>

        {/* Текст */}
        <div className="resume-banner-body">
          <div className="resume-banner-title">{t('resume.title')}</div>
          <div className="resume-banner-role">
            {isDriver ? <Car size={13} aria-hidden="true" /> : <User size={13} aria-hidden="true" />}
            <span>{roleLabel}</span>
          </div>
          <div className="resume-banner-route">
            <span className="resume-banner-place">{trip.origin}</span>
            <span className="resume-banner-arrow" aria-hidden="true">→</span>
            <span className="resume-banner-place">{trip.destination}</span>
          </div>
          <div className="resume-banner-time">
            <Clock size={12} aria-hidden="true" />
            <span>{trip.time}</span>
          </div>
        </div>

        {/* Кнопки */}
        <div className="resume-banner-actions">
          <button
            type="button"
            className="resume-banner-btn"
            onClick={onResume}
            title={t('resume.continue_title')}
          >
            <Navigation size={15} aria-hidden="true" />
            {t('resume.continue')}
          </button>
          <button
            type="button"
            className="resume-banner-discard"
            onClick={onDiscard}
            title={t('resume.discard_title')}
            aria-label={t('resume.discard_aria')}
          >
            <Trash2 size={14} aria-hidden="true" />
          </button>
        </div>
      </div>
    </div>
  );
}
