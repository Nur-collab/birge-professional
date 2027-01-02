import React, { useRef, useState } from 'react';
import { ArrowRight, Car, RotateCcw, User, X } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { useModalFocusTrap } from '../hooks/useModalFocusTrap';
import './ResumeTripBanner.css';

/**
 * Compact 2-line banner shown when the user has an unfinished search or
 * confirmed active trip. Row 1 holds status + outlined action + dismiss ×;
 * Row 2 gives the route full width so addresses stay readable on 390px screens.
 */
export default function ResumeTripBanner({ trip, onResume, onDiscard }) {
  const { t } = useTranslation();
  const [confirmDiscard, setConfirmDiscard] = useState(false);
  const [discarding, setDiscarding] = useState(false);
  const dialogRef = useRef(null);

  useModalFocusTrap({
    enabled: confirmDiscard,
    containerRef: dialogRef,
    onClose: () => {
      if (!discarding) setConfirmDiscard(false);
    },
  });

  if (!trip?.found) return null;

  const isDriver = trip.role === 'driver';
  const isConfirmedRide = Boolean(
    trip.driver_id != null
    || trip.status === 'matched'
    || trip.status === 'in_progress'
  );
  const statusLabel = isConfirmedRide ? t('resume.active_title') : t('resume.title');
  const roleLabel = isDriver ? t('dash.role_driver') : t('dash.role_passenger');
  const actionLabel = isConfirmedRide ? t('resume.open_ride') : t('resume.continue');
  const discardTitle = isConfirmedRide ? t('resume.discard_active_title') : t('resume.discard_modal_title');
  const discardDesc = isConfirmedRide ? t('resume.discard_active_desc') : t('resume.discard_modal_desc');

  const handleConfirmDiscard = async () => {
    if (discarding) return;
    setDiscarding(true);
    try {
      await onDiscard?.();
      setConfirmDiscard(false);
    } finally {
      setDiscarding(false);
    }
  };

  return (
    <>
      <div className="resume-banner" role="region" aria-label={statusLabel}>
        <div className={`resume-banner-card${isConfirmedRide ? ' is-confirmed' : ''}`}>
          <div className="resume-banner-top">
            <span className="resume-banner-icon" aria-hidden="true">
              {isConfirmedRide ? (isDriver ? <Car size={13} /> : <User size={13} />) : <RotateCcw size={13} />}
            </span>
            <div className="resume-banner-meta">
              <span className="resume-banner-title">{statusLabel}</span>
            </div>
            <button
              type="button"
              className="resume-banner-link"
              onClick={onResume}
              title={isConfirmedRide ? t('resume.open_ride_title') : t('resume.continue_title')}
            >
              <span>{actionLabel}</span>
              <ArrowRight size={13} aria-hidden="true" />
            </button>
            <button
              type="button"
              className="resume-banner-dismiss"
              onClick={() => setConfirmDiscard(true)}
              title={isConfirmedRide ? t('resume.discard_active_aria') : t('resume.discard_title')}
              aria-label={isConfirmedRide ? t('resume.discard_active_aria') : t('resume.discard_aria')}
            >
              <X size={15} aria-hidden="true" />
            </button>
          </div>

          <div className="resume-banner-route-row">
            <span className="resume-banner-role">{roleLabel}</span>
            {trip.time && (
              <>
                <span className="resume-banner-sep" aria-hidden="true">·</span>
                <span className="resume-banner-time">{trip.time}</span>
              </>
            )}
            <span className="resume-banner-sep" aria-hidden="true">·</span>
            <span className="resume-banner-place">{trip.origin}</span>
            <span className="resume-banner-arrow" aria-hidden="true">→</span>
            <span className="resume-banner-place">{trip.destination}</span>
          </div>
        </div>
      </div>

      {confirmDiscard && (
        <div
          className="resume-confirm-backdrop"
          onClick={(e) => {
            if (e.target === e.currentTarget && !discarding) setConfirmDiscard(false);
          }}
        >
          <div
            ref={dialogRef}
            className="resume-confirm-dialog"
            role="dialog"
            aria-modal="true"
            aria-labelledby="resume-confirm-title"
          >
            <h3 id="resume-confirm-title">{discardTitle}</h3>
            <p>{discardDesc}</p>
            <div className="resume-confirm-actions">
              <button
                type="button"
                className="secondary-btn"
                disabled={discarding}
                onClick={() => setConfirmDiscard(false)}
              >
                {t('cancel')}
              </button>
              <button
                type="button"
                className="resume-confirm-danger"
                disabled={discarding}
                onClick={handleConfirmDiscard}
              >
                {discarding ? t('loading') : t('resume.discard_confirm_btn')}
              </button>
            </div>
          </div>
        </div>
      )}
    </>
  );
}
