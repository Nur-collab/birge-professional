import React from 'react';
import {
  Calendar,
  Car,
  CheckCircle,
  CheckCircle2,
  Clock,
  Loader,
  MessageCircle,
  Navigation,
  Send,
  Star,
  Users,
  X,
} from 'lucide-react';
import { useTranslation } from 'react-i18next';
import UserAvatar from '../../components/UserAvatar';
import { formatUserRating } from '../../utils/rating';
import { formatChipLabel } from './matchHelpers';

export default function MatchCard({
  trip,
  status,
  isDriver,
  myTripId,
  driverUnread,
  onOpenProfile,
  onOpenDriverInquiry,
  onOpenPassengerInquiry,
  onSendRequest,
}) {
  const { t, i18n } = useTranslation();

  const ratingLabel = formatUserRating(trip.user.trust_rating, trip.user.reviews_count);
  const paxUid = trip.user?.id ?? trip.user_id;
  const paxUnreadCnt = paxUid != null ? (driverUnread?.senders?.[paxUid]?.count || 0) : 0;

  return (
    <article className="match-card">
      <div className="match-card-top">
        <button
          type="button"
          className="match-person"
          onClick={() => onOpenProfile(trip)}
          aria-label={t('feed.view_profile', { name: trip.user.name })}
          style={{ border: 'none', background: 'transparent', padding: 0, textAlign: 'left', cursor: 'pointer', font: 'inherit', color: 'inherit' }}
        >
          <UserAvatar photo={trip.user.photo} name={trip.user.name} size={44} className="user-avatar" />
          <div className="match-person-info">
            <div className="user-name">
              <span>{trip.user.name}</span>
              {trip.user.is_verified && (
                <CheckCircle size={14} className="match-verified-icon" aria-label={t('matches.verified_aria')} />
              )}
            </div>
            <div className="user-meta">
              <span>
                <Star size={13} className="match-rating-icon" fill="currentColor" aria-hidden="true" />
                {ratingLabel || t('rating.new')}
              </span>
              {trip.role === 'driver' && trip.user.car_model && (
                <span>
                  <Car size={13} aria-hidden="true" />
                  {trip.user.car_model}
                </span>
              )}
            </div>
          </div>
        </button>

        {trip.role === 'driver' ? (
          trip.price_negotiable ? (
            <span className="match-price-free">{t('common.by_agreement')}</span>
          ) : trip.price_per_seat > 0 ? (
            <div className="match-price">
              <span className="match-price-value">{trip.price_per_seat}</span>
              <span className="match-price-unit">{t('matches.price_unit')}</span>
            </div>
          ) : (
            <span className="match-price-free">{t('common.free')}</span>
          )
        ) : (
          <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'flex-end', gap: 3 }}>
            <span className="match-role-badge">{t('matches.passenger')}</span>
            {trip.price_negotiable ? (
              <span className="match-price-free">{t('matches.pax_budget_negotiable')}</span>
            ) : (trip.price_per_seat || trip.price || 0) > 0 ? (
              <span className="match-price-free">{t('matches.pax_budget', { price: trip.price_per_seat || trip.price })}</span>
            ) : null}
          </div>
        )}
      </div>

      <div className="match-route-card">
        <div className="match-route-row">
          <span className="match-route-node match-route-node-from" aria-hidden="true" />
          <div>
            <span className="match-route-label">{t('search.from')}</span>
            <span className="match-route-place">{trip.from}</span>
          </div>
        </div>
        <div className="match-route-line" aria-hidden="true" />
        <div className="match-route-row">
          <span className="match-route-node match-route-node-to" aria-hidden="true" />
          <div>
            <span className="match-route-label">{t('search.to')}</span>
            <span className="match-route-place">{trip.to}</span>
          </div>
        </div>
      </div>

      <div className="match-meta-row">
        <span className="match-meta-chip">
          <Clock size={13} aria-hidden="true" />
          {trip.time}
        </span>
        {trip.match_type === 'corridor' && (
          <span className="match-meta-chip match-meta-corridor">
            <Navigation size={13} aria-hidden="true" />
            {t('matches.corridor_badge')}
          </span>
        )}
        {trip.detour_km != null && (
          <span className="match-meta-chip">
            {trip.detour_km <= 0.1
              ? t('matches.detour_on_route')
              : trip.detour_km < 1
                ? t('matches.detour_meters', { meters: Math.round(trip.detour_km * 1000) })
                : t('matches.detour_km', { km: trip.detour_km.toFixed(1) })}
          </span>
        )}
        {trip.eta_minutes != null && (
          <span className="match-meta-chip">
            {t('map.eta_badge', {
              distance: trip.distance_km ?? '—',
              minutes: trip.eta_minutes,
            })}
          </span>
        )}
        {trip.role === 'driver' && (
          <span className="match-meta-chip">
            <Users size={13} aria-hidden="true" />
            {t('matches.seats_left', {
              free: Math.max(0, (trip.seats ?? 3) - (trip.seats_taken ?? 0)),
              total: trip.seats ?? 3,
            })}
          </span>
        )}
        {trip.date && (
          <span className="match-meta-chip">
            <Calendar size={13} aria-hidden="true" />
            {formatChipLabel(trip.date, t, i18n.language)}
          </span>
        )}
      </div>

      {isDriver ? (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
          <div className="match-note">
            <CheckCircle2 size={16} aria-hidden="true" />
            <span>{t('matches.driver_wait_note')}</span>
          </div>
          {myTripId && (
            <button
              type="button"
              className="secondary-btn"
              style={{
                width: 'auto',
                alignSelf: 'flex-start',
                padding: '0 12px',
                display: 'inline-flex',
                alignItems: 'center',
                gap: 5,
                fontSize: '0.82rem',
                ...(paxUnreadCnt > 0 ? { borderColor: 'var(--primary)', color: 'var(--primary)' } : {}),
              }}
              onClick={() => onOpenDriverInquiry(trip)}
            >
              <MessageCircle size={15} aria-hidden="true" />
              <span>{t('feed.ask_btn')}</span>
              {paxUnreadCnt > 0 && (
                <span className="inquiry-unread-pill">
                  {t('inquiry.new_badge', { count: paxUnreadCnt })}
                </span>
              )}
            </button>
          )}
        </div>
      ) : (
        <div style={{ display: 'flex', gap: 8, alignItems: 'stretch' }}>
          <button
            type="button"
            className={'primary-btn match-btn' + (status ? ' is-' + status : '')}
            style={{ flex: 1 }}
            onClick={() => { if (!status) onSendRequest(trip); }}
            disabled={!!status}
            aria-busy={status === 'sending'}
          >
            {status === 'sending' && (
              <>
                <Loader size={16} className="spin" aria-hidden="true" />
                <span>{t('matches.btn_sending')}</span>
              </>
            )}
            {status === 'pending' && (
              <>
                <Clock size={15} aria-hidden="true" />
                <span>{t('matches.btn_pending')}</span>
              </>
            )}
            {status === 'accepted' && (
              <>
                <CheckCircle2 size={15} aria-hidden="true" />
                <span>{t('matches.btn_accepted')}</span>
              </>
            )}
            {status === 'declined' && (
              <>
                <X size={15} aria-hidden="true" />
                <span>{t('matches.btn_declined')}</span>
              </>
            )}
            {!status && (
              <>
                <Send size={15} aria-hidden="true" />
                <span>{t('matches.btn_request')}</span>
              </>
            )}
          </button>
          <button
            type="button"
            className="secondary-btn"
            style={{ width: 'auto', padding: '0 12px', display: 'inline-flex', alignItems: 'center', gap: 5, fontSize: '0.82rem' }}
            onClick={() => onOpenPassengerInquiry(trip)}
          >
            <MessageCircle size={15} aria-hidden="true" />
            <span>{t('feed.ask_btn')}</span>
          </button>
        </div>
      )}
    </article>
  );
}
