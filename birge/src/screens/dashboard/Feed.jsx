import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  ArrowRight,
  Calendar,
  Car,
  ChevronDown,
  MessageCircle,
  Plus,
  ShieldCheck,
  Star,
  User,
  Users,
  X,
} from 'lucide-react';
import { useTranslation } from 'react-i18next';
import PublicProfileModal from '../../components/PublicProfileModal';
import SkeletonCard from '../../components/SkeletonCard';
import TripInquiryModal from '../../components/TripInquiryModal';
import UserAvatar from '../../components/UserAvatar';
import { useModalFocusTrap } from '../../hooks/useModalFocusTrap';
import { api } from '../../utils/api';
import { formatTripDateShort, localDateStr } from '../../utils/date';
import { formatUserRating } from '../../utils/rating';
import { triggerHaptic } from '../../utils/platform';
import './Feed.css';

const ROLE_FILTERS = ['all', 'driver', 'passenger'];
const FILTER_KEYS = {
  all: 'feed.filter_all',
  driver: 'feed.filter_driver',
  passenger: 'feed.filter_passenger',
};

function FeedCard({ trip, onAction, onOpenProfile, onOpenInquiry, t, language }) {
  const isDriver = trip.role === 'driver';
  const totalSeats = Math.max(1, Number(trip.seats || 1));
  const seatsLeft = Math.max(0, Number(trip.seats || 0) - Number(trip.seats_taken || 0));
  const name = trip.user?.name?.trim() || t('feed.anonymous');
  const ratingLabel = formatUserRating(trip.user?.trust_rating, trip.user?.reviews_count);
  const price = Number(trip.price_per_seat || 0);
  const isToday = trip.date === localDateStr();
  const locale = language?.startsWith('ky') ? 'ky-KG' : 'ru-RU';
  const dateLabel = trip.date ? formatTripDateShort(trip.date, locale, t) : t('common.no_date');

  const priceLabel = trip.price_negotiable
    ? t('common.by_agreement')
    : price > 0
      ? t('feed.price', { price })
      : t('common.free');
  const isFree = !trip.price_negotiable && price <= 0;

  return (
    <article className={`feed-card${isToday ? ' is-today' : ''}`}>
      <div className="feed-card-top">
        <span className={`feed-role-badge ${isDriver ? 'driver' : 'passenger'}`}>
          {isDriver ? <Car size={11} aria-hidden="true" /> : <User size={11} aria-hidden="true" />}
          {isDriver ? t('feed.driver') : t('feed.passenger')}
        </span>
        <span className={`feed-when${isToday ? ' is-today' : ''}`}>
          {dateLabel}{trip.time ? ` · ${trip.time}` : ''}
        </span>
      </div>

      <div className="feed-route-vertical">
        <div className="feed-route-row">
          <span className="feed-route-dot origin" aria-hidden="true" />
          <span className="feed-route-text">{trip.origin}</span>
        </div>
        <div className="feed-route-line" aria-hidden="true" />
        <div className="feed-route-row">
          <span className="feed-route-dot dest" aria-hidden="true" />
          <span className="feed-route-text">{trip.destination}</span>
        </div>
      </div>

      <div className="feed-meta-row">
        <button
          type="button"
          className="feed-person-btn"
          onClick={() => onOpenProfile(trip)}
          aria-label={t('feed.view_profile', { name })}
        >
          <UserAvatar
            photo={trip.user?.photo}
            name={name}
            size={28}
            className="feed-avatar-img"
          />
          <span className="feed-person-meta">
            <span className="feed-person-line">
              <span className="feed-person-name">{name}</span>
              {trip.user?.is_verified && (
                <ShieldCheck size={12} className="feed-verified-icon" aria-hidden="true" />
              )}
              <span
                className="feed-rating"
                aria-label={ratingLabel ? t('feed.rating', { rating: ratingLabel }) : undefined}
              >
                <Star size={11} fill="var(--warning)" color="var(--warning)" aria-hidden="true" />
                {ratingLabel || t('rating.new')}
              </span>
            </span>
            <span className="feed-sub-meta">
              {isDriver ? (
                <>
                  {trip.user?.car_model && <span>{trip.user.car_model} · </span>}
                  <span>{t('feed.seats_left', { count: seatsLeft })}</span>
                </>
              ) : (
                <>
                  <Users size={11} aria-hidden="true" />
                  <span>{t('feed.pax_count', { count: totalSeats })}</span>
                </>
              )}
            </span>
          </span>
        </button>

        <span className={`feed-price-pill${isFree ? ' is-free' : ''}`}>
          {priceLabel}
        </span>
      </div>

      <div className="feed-actions-row">
        <button type="button" className="feed-action" onClick={() => onAction(trip)}>
          <span>{t('feed.use_route')}</span>
          <ArrowRight size={14} aria-hidden="true" />
        </button>
        <button
          type="button"
          className="feed-inquiry-btn"
          onClick={() => onOpenInquiry(trip)}
        >
          <MessageCircle size={14} aria-hidden="true" />
          <span>{t('feed.ask_btn')}</span>
        </button>
      </div>
    </article>
  );
}

export default function Feed({
  onUseRoute,
  onAddTrip,
  currentUserId = null,
  standalone = true,
}) {
  const { t, i18n } = useTranslation();
  const [role, setRole] = useState('all');
  const [dateFilter, setDateFilter] = useState('all');
  const [dateSheetOpen, setDateSheetOpen] = useState(false);
  const [expanded, setExpanded] = useState(standalone);
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(false);
  const [reloadKey, setReloadKey] = useState(0);
  const [pollKey, setPollKey] = useState(0);
  const [profileTrip, setProfileTrip] = useState(null);
  const [inquiryTrip, setInquiryTrip] = useState(null);
  const lastFilterKeyRef = useRef('');
  const lastManualReloadKeyRef = useRef(0);
  const dateSheetRef = useRef(null);

  useModalFocusTrap({
    enabled: dateSheetOpen,
    containerRef: dateSheetRef,
    onClose: () => setDateSheetOpen(false),
  });

  const isVisible = standalone || expanded;
  const locale = i18n.language?.startsWith('ky') ? 'ky-KG' : 'ru-RU';
  const todayStr = localDateStr();
  const tomorrowStr = localDateStr(1);

  const selectedDateLabel = useMemo(() => {
    if (dateFilter === 'all') return t('feed.date_all');
    return formatTripDateShort(dateFilter, locale, t);
  }, [dateFilter, locale, t]);

  const selectDateFilter = (nextDate) => {
    void triggerHaptic('light');
    setDateFilter(nextDate || 'all');
    setDateSheetOpen(false);
  };

  useEffect(() => {
    if (!isVisible) return undefined;
    let cancelled = false;
    const filterKey = `${role}:${dateFilter}`;
    const isManualReload = reloadKey !== lastManualReloadKeyRef.current;
    const isSilentPoll = lastFilterKeyRef.current === filterKey && !isManualReload && pollKey > 0;
    const filterChanged = lastFilterKeyRef.current !== '' && lastFilterKeyRef.current !== filterKey;
    lastFilterKeyRef.current = filterKey;
    lastManualReloadKeyRef.current = reloadKey;
    if (!isSilentPoll) {
      if (filterChanged) setItems([]);
      setLoading(true);
      setError(false);
    }

    if (typeof api.getFeed !== 'function') {
      if (!isSilentPoll) {
        setLoading(false);
        setError(true);
      }
      return undefined;
    }

    const queryParams = { role };
    if (dateFilter !== 'all') queryParams.date = dateFilter;

    api.getFeed(queryParams)
      .then((rows) => {
        if (!cancelled) {
          setItems(Array.isArray(rows) ? rows : []);
          setError(false);
        }
      })
      .catch(() => {
        if (!cancelled && !isSilentPoll) {
          setItems([]);
          setError(true);
        }
      })
      .finally(() => {
        if (!cancelled && !isSilentPoll) setLoading(false);
      });

    const timer = setInterval(() => {
      if (typeof document !== 'undefined' && document.visibilityState === 'hidden') return;
      setPollKey((key) => key + 1);
    }, 30000);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, [isVisible, role, dateFilter, reloadKey, pollKey]);

  const handleAction = (trip) => {
    if (typeof onUseRoute !== 'function') return;
    void triggerHaptic('light');
    onUseRoute({
      role: trip.role === 'driver' ? 'passenger' : 'driver',
      from: trip.origin,
      to: trip.destination,
      origin_lat: trip.origin_lat ?? null,
      origin_lng: trip.origin_lng ?? null,
      dest_lat: trip.dest_lat ?? null,
      dest_lng: trip.dest_lng ?? null,
      time: trip.time,
      date: trip.date || localDateStr(),
    });
  };

  const handleAddOwn = () => {
    void triggerHaptic('light');
    onAddTrip?.({
      date: dateFilter !== 'all' ? dateFilter : localDateStr(),
    });
  };

  return (
    <section className={`feed-section${standalone ? ' feed-standalone screen-content' : ''}`} aria-label={t('feed.title')}>
      <div className="feed-header">
        {standalone ? (
          <div className="feed-title-row">
            <h2 className="feed-title feed-title-lg">{t('feed.title')}</h2>
            {items.length > 0 && (
              <span className="feed-count" aria-hidden="true">{items.length}</span>
            )}
          </div>
        ) : (
          <button
            type="button"
            className="feed-toggle"
            onClick={() => setExpanded((open) => !open)}
            aria-expanded={expanded}
            aria-controls={expanded ? 'dashboard-feed-panel' : undefined}
          >
            <span className="feed-title">{t('feed.title')}</span>
            {items.length > 0 && (
              <span className="feed-count" aria-hidden="true">{items.length}</span>
            )}
            <ChevronDown
              size={18}
              className={`feed-chevron${expanded ? ' open' : ''}`}
              aria-hidden="true"
            />
          </button>
        )}

        {standalone && typeof onAddTrip === 'function' && (
          <button type="button" className="feed-add-btn" onClick={handleAddOwn}>
            <Plus size={15} aria-hidden="true" />
            <span>{t('feed.add_own')}</span>
          </button>
        )}
      </div>

      {isVisible && (
        <div className="feed-panel" id="dashboard-feed-panel">
          <div className="feed-controls-row">
            <div className="feed-filters" role="group" aria-label={t('feed.filters_aria')}>
              {ROLE_FILTERS.map((filter) => (
                <button
                  key={filter}
                  type="button"
                  className={`feed-filter ${role === filter ? 'active' : ''}`}
                  onClick={() => {
                    void triggerHaptic('light');
                    setRole(filter);
                  }}
                  aria-pressed={role === filter}
                >
                  {t(FILTER_KEYS[filter])}
                </button>
              ))}
            </div>

            {standalone && (
              <button
                type="button"
                className={`feed-date-trigger${dateFilter !== 'all' ? ' active' : ''}`}
                aria-label={`${selectedDateLabel} — ${t('feed.date_filters_aria')}`}
                aria-haspopup="dialog"
                aria-expanded={dateSheetOpen}
                onClick={() => {
                  void triggerHaptic('light');
                  setDateSheetOpen(true);
                }}
              >
                <Calendar size={13} aria-hidden="true" />
                <span>{selectedDateLabel}</span>
                <ChevronDown size={13} aria-hidden="true" />
              </button>
            )}
          </div>

          <p className="feed-privacy-strip">
            <ShieldCheck size={13} aria-hidden="true" />
            <span>{t('feed.privacy')}</span>
          </p>

          {loading && items.length === 0 && (
            standalone ? (
              <div className="feed-list" aria-busy="true">
                <SkeletonCard />
                <SkeletonCard />
              </div>
            ) : (
              <div className="feed-state">{t('feed.loading')}</div>
            )
          )}

          {!loading && error && items.length === 0 && (
            <div className="feed-state feed-state-error">
              <span>{t('feed.error')}</span>
              <button type="button" onClick={() => setReloadKey((key) => key + 1)}>
                {t('common.retry')}
              </button>
            </div>
          )}

          {!loading && !error && items.length === 0 && (
            <div className="feed-state feed-state-empty">
              <span>{t('feed.empty')}</span>
            </div>
          )}

          {items.length > 0 && (
            <div className="feed-list">
              {items.map((trip) => (
                <FeedCard
                  key={trip.id}
                  trip={trip}
                  onAction={handleAction}
                  onOpenProfile={setProfileTrip}
                  onOpenInquiry={setInquiryTrip}
                  t={t}
                  language={i18n.language}
                />
              ))}
            </div>
          )}
        </div>
      )}

      {dateSheetOpen && (
        <div
          className="feed-date-backdrop"
          onClick={(e) => {
            if (e.target === e.currentTarget) setDateSheetOpen(false);
          }}
        >
          <div
            ref={dateSheetRef}
            className="feed-date-sheet"
            role="dialog"
            aria-modal="true"
            aria-labelledby="feed-date-sheet-title"
          >
            <div className="feed-date-sheet-handle" aria-hidden="true" />
            <div className="feed-date-sheet-head">
              <h3 id="feed-date-sheet-title">{t('feed.date_filters_aria')}</h3>
              <button
                type="button"
                className="feed-date-sheet-close"
                aria-label={t('common.close')}
                onClick={() => setDateSheetOpen(false)}
              >
                <X size={18} aria-hidden="true" />
              </button>
            </div>

            <div className="feed-date-quick-row">
              {[
                { value: 'all', label: t('feed.date_all') },
                { value: todayStr, label: t('common.today') },
                { value: tomorrowStr, label: t('common.tomorrow') },
              ].map((opt) => (
                <button
                  key={opt.value}
                  type="button"
                  className={`feed-date-quick-btn${dateFilter === opt.value ? ' active' : ''}`}
                  aria-pressed={dateFilter === opt.value}
                  onClick={() => selectDateFilter(opt.value)}
                >
                  {opt.label}
                </button>
              ))}
            </div>

            <label className="feed-date-input-group">
              <span className="feed-date-input-label">{t('feed.pick_date_label')}</span>
              <input
                type="date"
                className="feed-date-native-input"
                aria-label={t('feed.pick_date_label')}
                min={todayStr}
                value={dateFilter !== 'all' ? dateFilter : ''}
                onChange={(e) => {
                  const val = e.target.value;
                  if (val) selectDateFilter(val);
                }}
              />
            </label>
          </div>
        </div>
      )}

      {profileTrip && (
        <PublicProfileModal
          userId={profileTrip.user?.id || profileTrip.user_id}
          initialUser={profileTrip.user}
          trip={profileTrip}
          onClose={() => setProfileTrip(null)}
          onAskTrip={setInquiryTrip}
        />
      )}

      {inquiryTrip && (
        <TripInquiryModal
          trip={inquiryTrip}
          currentUserId={currentUserId}
          onClose={() => setInquiryTrip(null)}
        />
      )}
    </section>
  );
}
