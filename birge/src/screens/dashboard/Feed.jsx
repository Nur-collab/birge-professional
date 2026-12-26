import React, { useEffect, useRef, useState } from 'react';
import {
  ArrowRight,
  Calendar,
  Car,
  ChevronDown,
  MessageCircle,
  Plus,
  RefreshCw,
  ShieldCheck,
  Star,
  User,
  Users,
} from 'lucide-react';
import { useTranslation } from 'react-i18next';
import PublicProfileModal from '../../components/PublicProfileModal';
import SkeletonCard from '../../components/SkeletonCard';
import TripInquiryModal from '../../components/TripInquiryModal';
import { api } from '../../utils/api';
import { formatBishkekDate, localDateStr } from '../../utils/date';
import { formatUserRating } from '../../utils/rating';
import { triggerHaptic } from '../../utils/platform';
import './Feed.css';

const ROLE_FILTERS = ['all', 'driver', 'passenger'];
const FILTER_KEYS = {
  all: 'feed.filter_all',
  driver: 'feed.filter_driver',
  passenger: 'feed.filter_passenger',
};

const DATE_FILTERS = ['all', 'today', 'tomorrow'];
const DATE_FILTER_KEYS = {
  all: 'feed.date_all',
  today: 'common.today',
  tomorrow: 'common.tomorrow',
};

function formatFeedDate(value, t, language) {
  if (!value) return t('common.no_date');
  if (value === localDateStr()) return t('common.today');
  if (value === localDateStr(1)) return t('common.tomorrow');
  return formatBishkekDate(value, language?.startsWith('ky') ? 'ky-KG' : 'ru-RU', {
    day: 'numeric',
    month: 'short',
  });
}

function FeedCard({ trip, onAction, onOpenProfile, onOpenInquiry, t, language }) {
  const isDriver = trip.role === 'driver';
  const seatsLeft = Math.max(0, Number(trip.seats || 0) - Number(trip.seats_taken || 0));
  const name = trip.user?.name?.trim() || t('feed.anonymous');
  const ratingLabel = formatUserRating(trip.user?.trust_rating, trip.user?.reviews_count);
  const price = Number(trip.price_per_seat || 0);
  const hasRealPhoto = Boolean(trip.user?.photo && !trip.user.photo.includes('i.pravatar.cc'));
  const isToday = trip.date === localDateStr();

  return (
    <article className={`feed-card${isToday ? ' is-today' : ''}`}>
      <div className="feed-card-top">
        <span className={`feed-role-badge ${isDriver ? 'driver' : 'passenger'}`}>
          {isDriver ? <Car size={13} aria-hidden="true" /> : <User size={13} aria-hidden="true" />}
          {isDriver ? t('feed.driver') : t('feed.passenger')}
        </span>
        <span className={`feed-when${isToday ? ' is-today' : ''}`}>
          <Calendar size={11} aria-hidden="true" />
          <span>{formatFeedDate(trip.date, t, language)} · {trip.time}</span>
        </span>
      </div>

      <div className="feed-route">
        <span>{trip.origin}</span>
        <ArrowRight size={15} aria-hidden="true" />
        <span>{trip.destination}</span>
      </div>

      <div className="feed-card-bottom">
        <button
          type="button"
          className="feed-person feed-person-btn"
          onClick={() => onOpenProfile(trip)}
          aria-label={t('feed.view_profile', { name })}
        >
          {hasRealPhoto ? (
            <img src={trip.user.photo} alt="" className="feed-avatar-img" />
          ) : (
            <span className="feed-avatar" aria-hidden="true">{name.slice(0, 1).toUpperCase()}</span>
          )}
          <span className="feed-person-name">{name}</span>
          {trip.user?.is_verified && (
            <ShieldCheck size={12} className="feed-verified-icon" aria-hidden="true" />
          )}
          {ratingLabel ? (
            <span className="feed-rating" aria-label={t('feed.rating', { rating: ratingLabel })}>
              <Star size={12} aria-hidden="true" />
              {ratingLabel}
            </span>
          ) : (
            <span className="feed-rating">{t('rating.new')}</span>
          )}
        </button>

        <div className="feed-tags">
          {isDriver && trip.user?.car_model && (
            <span className="feed-tag">
              <Car size={11} aria-hidden="true" />
              {trip.user.car_model}
            </span>
          )}
          {isDriver && seatsLeft > 0 && (
            <span className="feed-tag">
              <Users size={12} aria-hidden="true" />
              {t('feed.seats_left', { count: seatsLeft })}
            </span>
          )}
          <span className={`feed-tag ${price > 0 || trip.price_negotiable ? '' : 'free'}`}>
            {trip.price_negotiable
              ? t('common.by_agreement')
              : price > 0
                ? t('feed.price', { price })
                : t('common.free')}
          </span>
        </div>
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

  const isVisible = standalone || expanded;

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
    if (dateFilter === 'today') queryParams.date = localDateStr();
    else if (dateFilter === 'tomorrow') queryParams.date = localDateStr(1);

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

  // Only prefill the form; the user explicitly confirms the search themselves.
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
      date: dateFilter === 'tomorrow' ? localDateStr(1) : localDateStr(),
    });
  };

  return (
    <section className={`feed-section${standalone ? ' feed-standalone screen-content' : ''}`} aria-label={t('feed.title')}>
      <div className="feed-header">
        {standalone ? (
          <div className="feed-title-block">
            <div className="feed-title-row">
              <h2 className="feed-title feed-title-lg">{t('feed.title')}</h2>
              {items.length > 0 && (
                <span className="feed-count" aria-hidden="true">{items.length}</span>
              )}
            </div>
            <p className="feed-subtitle">{t('feed.subtitle')}</p>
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

        <div className="feed-header-actions">
          {standalone && typeof onAddTrip === 'function' && items.length > 0 && (
            <button type="button" className="feed-add-btn" onClick={handleAddOwn}>
              <Plus size={15} aria-hidden="true" />
              <span>{t('feed.add_own')}</span>
            </button>
          )}
          {isVisible && (
            <button
              type="button"
              className="feed-refresh"
              onClick={() => {
                void triggerHaptic('light');
                setReloadKey((key) => key + 1);
              }}
              aria-label={t('feed.refresh')}
              title={t('feed.refresh')}
            >
              <RefreshCw size={16} className={loading ? 'spin' : ''} aria-hidden="true" />
            </button>
          )}
        </div>
      </div>

      {isVisible && (
        <div className="feed-panel" id="dashboard-feed-panel">
          <div className="feed-filters-stack">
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
              <div className="feed-filters" role="group" aria-label={t('feed.date_filters_aria')}>
                {DATE_FILTERS.map((d) => (
                  <button
                    key={d}
                    type="button"
                    className={`feed-filter feed-filter-date ${dateFilter === d ? 'active' : ''}`}
                    onClick={() => {
                      void triggerHaptic('light');
                      setDateFilter(d);
                    }}
                    aria-pressed={dateFilter === d}
                  >
                    {t(DATE_FILTER_KEYS[d])}
                  </button>
                ))}
              </div>
            )}
          </div>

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
              {standalone && typeof onAddTrip === 'function' && (
                <button type="button" className="feed-empty-add-btn" onClick={handleAddOwn}>
                  <Plus size={15} aria-hidden="true" />
                  <span>{t('feed.empty_add')}</span>
                </button>
              )}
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

          {items.length > 0 && <p className="feed-privacy">{t('feed.privacy')}</p>}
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
