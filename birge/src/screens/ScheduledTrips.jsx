import React, { useState, useEffect, useCallback, useMemo, useRef } from 'react';
import {
  ArrowRight,
  Calendar,
  Car,
  ChevronRight,
  Clock,
  MessageCircle,
  Plus,
  Repeat,
  ShieldCheck,
  Star,
  Trash2,
  Users,
} from 'lucide-react';
import { useTranslation } from 'react-i18next';
import ReviewModal from '../components/ReviewModal';
import SkeletonCard from '../components/SkeletonCard';
import StatePanel from '../components/StatePanel';
import UserAvatar from '../components/UserAvatar';
import { api } from '../utils/api';
import { diffBishkekDays, formatTripDateShort, localDateStr } from '../utils/date';
import { triggerHaptic } from '../utils/platform';
import { formatUserRating } from '../utils/rating';
import './ScheduledTrips.css';

const SEGMENTS = ['all', 'live', 'planned', 'completed'];

function TripRoute({ origin, destination }) {
  return (
    <div className="sched-route">
      <div className="sched-route-row">
        <div className="sched-dot green" aria-hidden="true" />
        <span className="sched-loc">{origin}</span>
      </div>
      <div className="sched-route-line" aria-hidden="true" />
      <div className="sched-route-row">
        <div className="sched-dot red" aria-hidden="true" />
        <span className="sched-loc">{destination}</span>
      </div>
    </div>
  );
}

function PassengerIdentity({ person, newLabel }) {
  return (
    <>
      <UserAvatar
        photo={person.photo}
        name={person.name}
        size={30}
        className="sched-pass-photo"
      />
      <div className="sched-pass-info">
        <span className="sched-pass-name">{person.name}</span>
        <div className="sched-pass-rating">
          <Star size={10} fill="var(--warning)" color="var(--warning)" aria-hidden="true" />
          <span>{formatUserRating(person.trust_rating, person.reviews_count) || newLabel}</span>
          {person.is_verified && <ShieldCheck size={10} color="var(--primary)" aria-hidden="true" />}
        </div>
      </div>
    </>
  );
}

function needsReview(trip) {
  if (!trip) return false;
  if (trip.role === 'driver') {
    return Array.isArray(trip.passengers) && trip.passengers.some((p) => !p.reviewed);
  }
  return Boolean(trip.driver && !trip.driver.reviewed);
}

export default function ScheduledTrips({
  currentUser,
  activeTrip = null,
  onOpenTrip,
  onOpenActiveTrip,
  onAddTrip,
  onActiveTripCleared,
  onCancel,
}) {
  const { t, i18n } = useTranslation();
  const [trips, setTrips] = useState([]);
  const [serverActive, setServerActive] = useState(null);
  const [segment, setSegment] = useState('all');
  const [loading, setLoading] = useState(true);
  const [cancellingId, setCancellingId] = useState(null);
  const [confirmCancelId, setConfirmCancelId] = useState(null);
  const [error, setError] = useState('');
  const [reviewTarget, setReviewTarget] = useState(null);
  const reviewCloseTimerRef = useRef(null);

  useEffect(() => () => {
    clearTimeout(reviewCloseTimerRef.current);
  }, []);

  useEffect(() => {
    if (!confirmCancelId) return undefined;
    const timer = setTimeout(() => setConfirmCancelId(null), 4000);
    return () => clearTimeout(timer);
  }, [confirmCancelId]);

  const today = localDateStr();
  const tomorrow = localDateStr(1);
  const locale = i18n.language?.startsWith('ky') ? 'ky-KG' : 'ru-RU';

  const formatDate = (d) => formatTripDateShort(d, locale, t);

  const daysUntil = (d) => {
    if (!d) return null;
    const diff = diffBishkekDays(d, today);
    if (diff == null) return null;
    if (diff <= 0) return t('common.today').toLowerCase();
    if (diff === 1) return t('common.tomorrow').toLowerCase();
    return t('sched.days_in', { days: diff });
  };

  const formatPriceBadge = (trip) => {
    if (trip.price_negotiable) return t('payment.negotiable');
    if (trip.price_per_seat > 0) return `${trip.price_per_seat} ${t('common.som')}`;
    return null;
  };

  const loadSeqRef = useRef(0);
  const mountedRef = useRef(true);
  useEffect(() => {
    mountedRef.current = true;
    return () => { mountedRef.current = false; };
  }, []);

  const load = useCallback(async () => {
    const seq = ++loadSeqRef.current;
    try {
      const activePromise = typeof api.getActiveTrip === 'function'
        ? api.getActiveTrip().catch(() => null)
        : Promise.resolve(null);
      const [scheduledData, activeData] = await Promise.all([
        api.getScheduledTrips(),
        activePromise,
      ]);
      if (!mountedRef.current || seq !== loadSeqRef.current) return;
      setTrips(Array.isArray(scheduledData) ? scheduledData : []);
      setServerActive(activeData?.found ? activeData : null);
      setError('');
    } catch (e) {
      if (mountedRef.current && seq === loadSeqRef.current) setError(e.message);
    } finally {
      if (mountedRef.current) setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
    const interval = setInterval(() => {
      if (typeof document !== 'undefined' && document.visibilityState === 'hidden') return;
      load();
    }, 30000);
    return () => clearInterval(interval);
  }, [load]);

  const liveTrip = useMemo(() => {
    const isTodayOrOngoing = (candidate) => {
      if (!candidate) return false;
      if (candidate.status === 'in_progress') return true;
      const d = candidate.date && candidate.date !== 'Сегодня' ? candidate.date : today;
      return d <= today;
    };

    if (activeTrip && isTodayOrOngoing(activeTrip)) {
      const isOwner = activeTrip.user_id != null && currentUser?.id != null
        ? Number(activeTrip.user_id) === Number(currentUser.id)
        : null;
      const derivedIsDriver = isOwner === false
        ? false
        : (activeTrip.isDriver ?? (activeTrip.role === 'driver'));
      return {
        ...activeTrip,
        trip_id: activeTrip.trip_id || activeTrip.id,
        id: activeTrip.id || activeTrip.trip_id,
        origin: activeTrip.origin || activeTrip.from || '',
        destination: activeTrip.destination || activeTrip.to || '',
        isDriver: derivedIsDriver,
      };
    }
    if (serverActive?.found && isTodayOrOngoing(serverActive)) {
      const role = serverActive.my_role || serverActive.role || (serverActive.is_driver ? 'driver' : 'passenger');
      return {
        id: serverActive.trip_id,
        trip_id: serverActive.trip_id,
        role,
        isDriver: Boolean(serverActive.is_driver ?? (role === 'driver')),
        origin: serverActive.origin,
        destination: serverActive.destination,
        from: serverActive.origin,
        to: serverActive.destination,
        time: serverActive.time,
        date: serverActive.date || today,
        seats: serverActive.seats || 3,
        status: serverActive.status || 'active',
        user_id: serverActive.driver_id || currentUser?.id,
      };
    }
    return null;
  }, [activeTrip, serverActive, currentUser?.id, today]);

  const completedTrips = useMemo(
    () => trips.filter((item) => item.status === 'completed'),
    [trips],
  );

  const awaitingReviewTrips = useMemo(
    () => completedTrips.filter((item) => needsReview(item)),
    [completedTrips],
  );

  const historyTrips = useMemo(
    () => completedTrips.filter((item) => !needsReview(item)),
    [completedTrips],
  );

  const plannedTrips = useMemo(() => {
    const liveId = liveTrip ? Number(liveTrip.trip_id || liveTrip.id) : null;
    return trips.filter(
      (item) => item.status !== 'completed'
        && (liveId == null || Number(item.trip_id) !== liveId),
    );
  }, [trips, liveTrip]);

  const liveCount = liveTrip ? 1 : 0;
  const totalCount = liveCount + plannedTrips.length + completedTrips.length;
  const hasNoActiveOrPlanned = !liveTrip && plannedTrips.length === 0;

  const handleAddAction = (preferredMode = null) => {
    void triggerHaptic('light');
    if (typeof onAddTrip === 'function') {
      const mode = preferredMode || (segment === 'planned' ? 'planned' : 'active');
      onAddTrip({
        date: mode === 'planned' ? tomorrow : today,
      });
      return;
    }
    onCancel?.();
  };

  const handleCancelPlanned = async (trip) => {
    if (confirmCancelId !== trip.trip_id) {
      setConfirmCancelId(trip.trip_id);
      return;
    }
    setConfirmCancelId(null);
    setCancellingId(trip.trip_id);
    try {
      if (trip.role === 'driver') {
        await api.updateTripStatus(trip.trip_id, 'cancelled');
      } else {
        await api.updateTripStatus(trip.trip_id, 'passenger_cancelled');
      }
      setTrips((prev) => prev.filter((item) => item.trip_id !== trip.trip_id));
      if (Number(activeTrip?.id) === Number(trip.trip_id)) {
        onActiveTripCleared?.();
      }
      setError('');
    } catch (e) {
      setError(e.message);
    } finally {
      setCancellingId(null);
    }
  };

  const handleOpenLive = () => {
    if (!liveTrip) return;
    void triggerHaptic('light');
    if (typeof onOpenActiveTrip === 'function') {
      onOpenActiveTrip(liveTrip);
      return;
    }
    onOpenTrip?.(liveTrip);
  };

  const getLiveStatusLabel = () => {
    if (!liveTrip) return '';
    if (liveTrip.status === 'in_progress') return t('sched.live_in_progress');
    if (
      (liveTrip.seats_taken && liveTrip.seats_taken > 0)
      || (liveTrip.participants && liveTrip.participants > 1)
      || liveTrip.status === 'matched'
    ) {
      return t('sched.live_matched');
    }
    return t('sched.live_waiting');
  };

  const renderCompletedCard = (trip, isReviewed = false) => {
    const priceLabel = formatPriceBadge(trip);
    return (
      <div
        key={`completed-${trip.trip_id}`}
        className={`sched-card sched-card-compact${isReviewed ? ' is-reviewed' : ''}`}
      >
        <div className={`sched-card-accent ${trip.role === 'driver' ? 'accent-driver' : 'accent-passenger'}`} />

        <div className="sched-card-top">
          <span className={`sched-role-chip ${trip.role === 'driver' ? 'driver' : 'passenger'}`}>
            {trip.role === 'driver' ? (
              <><Car size={11} aria-hidden="true" /> {t('matches.driver')}</>
            ) : (
              <><Users size={11} aria-hidden="true" /> {t('matches.passenger')}</>
            )}
          </span>
          <div className="sched-top-meta">
            {priceLabel && <span className="sched-price-chip">{priceLabel}</span>}
            <span className="sched-date-text">
              {formatDate(trip.date)}{trip.time ? ` · ${trip.time}` : ''}
            </span>
          </div>
        </div>

        <TripRoute origin={trip.origin} destination={trip.destination} />

        {trip.role === 'driver' && trip.passengers && trip.passengers.length > 0 && (
          <div className="sched-inline-partners">
            {trip.passengers.map((p) => (
              <div key={p.id} className="sched-partner-row">
                <PassengerIdentity person={p} newLabel={t('rating.new')} />
                {p.reviewed ? (
                  <span className="sched-reviewed-label">{t('sched.reviewed')}</span>
                ) : (
                  <button
                    type="button"
                    className="sched-review-btn"
                    onClick={() => setReviewTarget({ ...p, trip_id: trip.trip_id })}
                    title={t('sched.rate_passenger_title')}
                    aria-label={t('sched.rate_passenger_aria', { name: p.name })}
                  >
                    <Star size={12} fill="var(--warning)" color="var(--warning)" aria-hidden="true" />
                    <span>{t('sched.rate_btn')}</span>
                  </button>
                )}
              </div>
            ))}
          </div>
        )}

        {trip.role === 'passenger' && trip.driver && (
          <div className="sched-inline-partners">
            <div className="sched-partner-row">
              <PassengerIdentity person={trip.driver} newLabel={t('rating.new')} />
              {trip.driver.reviewed ? (
                <span className="sched-reviewed-label">{t('sched.reviewed')}</span>
              ) : (
                <button
                  type="button"
                  className="sched-review-btn"
                  onClick={() => setReviewTarget({ ...trip.driver, trip_id: trip.trip_id })}
                  title={t('sched.rate_driver_title')}
                >
                  <Star size={12} fill="var(--warning)" color="var(--warning)" aria-hidden="true" />
                  <span>{t('sched.rate_btn')}</span>
                </button>
              )}
            </div>
          </div>
        )}
      </div>
    );
  };

  const renderCompletedSections = () => {
    if (completedTrips.length === 0) {
      return (
        <StatePanel
          titleAs="h3"
          icon={<Star size={22} />}
          title={t('sched.completed_empty_title')}
          text={t('sched.completed_empty_desc')}
        />
      );
    }
    return (
      <>
        {awaitingReviewTrips.length > 0 && (
          <section className="sched-section" aria-label={t('sched.awaiting_review_section')}>
            <div className="sched-section-label is-warn">
              <Star size={13} aria-hidden="true" />
              <span>{t('sched.awaiting_review_section')}</span>
            </div>
            <div className="sched-list">
              {awaitingReviewTrips.map((trip) => renderCompletedCard(trip, false))}
            </div>
          </section>
        )}
        {historyTrips.length > 0 && (
          <section className="sched-section" aria-label={t('sched.history_section')}>
            <div className="sched-section-label">
              <Clock size={13} aria-hidden="true" />
              <span>{t('sched.history_section')}</span>
            </div>
            <div className="sched-list">
              {historyTrips.map((trip) => renderCompletedCard(trip, true))}
            </div>
          </section>
        )}
      </>
    );
  };

  return (
    <div className="sched-screen">
      {error && (
        <div role="alert" className="sched-error-banner">
          {error}
        </div>
      )}

      <div className="sched-header">
        <div className="sched-header-copy">
          <h2 className="sched-title">{t('sched.title')}</h2>
        </div>

        <button
          type="button"
          className="sched-add-btn"
          onClick={() => handleAddAction()}
        >
          <Plus size={16} aria-hidden="true" />
          <span>{t('sched.add_btn')}</span>
        </button>
      </div>

      {/* Сегментированный переключатель: Все | Активные | По плану | Завершённые */}
      <div className="sched-segments" role="tablist" aria-label={t('sched.segments_aria')}>
        {SEGMENTS.map((seg) => {
          const count = seg === 'all'
            ? totalCount
            : seg === 'live'
              ? liveCount
              : seg === 'planned'
                ? plannedTrips.length
                : completedTrips.length;
          return (
            <button
              key={seg}
              type="button"
              role="tab"
              aria-selected={segment === seg}
              className={`sched-seg-btn${segment === seg ? ' active' : ''}`}
              onClick={() => {
                void triggerHaptic('light');
                setSegment(seg);
              }}
            >
              {seg === 'live' && liveCount > 0 && <span className="sched-seg-live-dot" aria-hidden="true" />}
              <span>{t(`sched.seg_${seg}`)}</span>
              {!loading && <span className="sched-seg-count">{count}</span>}
            </button>
          );
        })}
      </div>

      {loading ? (
        <div className="sched-list" aria-busy="true">
          <SkeletonCard />
          <SkeletonCard />
        </div>
      ) : (
        <>
          {/* Вкладка «Все» при пустом списке совсем */}
          {segment === 'all' && totalCount === 0 && (
            <StatePanel
              titleAs="h3"
              icon={<Calendar size={22} />}
              title={t('sched.empty_title')}
              text={t('sched.empty_desc')}
            />
          )}

          {/* Вкладка «Все» — компактная строка вместо большой заглушки «Пока пусто», когда есть история */}
          {segment === 'all' && hasNoActiveOrPlanned && completedTrips.length > 0 && (
            <div className="sched-status-strip" role="status">
              <Calendar size={14} aria-hidden="true" />
              <span>{t('sched.no_active_inline')}</span>
            </div>
          )}

          {/* Активная поездка (LIVE) */}
          {((segment === 'all' && Boolean(liveTrip)) || segment === 'live') && (
            <section className="sched-section" aria-label={t('sched.live_section')}>
              {segment === 'all' && (
                <div className="sched-section-label">
                  <span className="sched-live-dot" aria-hidden="true" />
                  <span>{t('sched.live_section')}</span>
                </div>
              )}

              {liveTrip ? (
                <div className="sched-card sched-card-live">
                  <div className="sched-card-top">
                    <span className="sched-live-badge">
                      <span className="sched-live-dot" aria-hidden="true" />
                      {t('sched.live_badge')}
                    </span>
                    <span className="sched-live-status">{getLiveStatusLabel()}</span>
                  </div>

                  <div className="sched-live-meta-row">
                    <span className={`sched-role-chip ${liveTrip.isDriver ? 'driver' : 'passenger'}`}>
                      {liveTrip.isDriver ? <Car size={11} aria-hidden="true" /> : <Users size={11} aria-hidden="true" />}
                      {liveTrip.isDriver ? t('matches.driver') : t('matches.passenger')}
                    </span>
                    <span className="sched-date-text">
                      <Clock size={12} aria-hidden="true" />
                      <span>{formatDate(liveTrip.date)} · {liveTrip.time || '—'}</span>
                    </span>
                  </div>

                  <TripRoute origin={liveTrip.origin} destination={liveTrip.destination} />

                  <button
                    type="button"
                    className="sched-open-live-btn"
                    onClick={handleOpenLive}
                  >
                    <MessageCircle size={16} aria-hidden="true" />
                    <span>{t('sched.open_chat')}</span>
                    <ArrowRight size={15} aria-hidden="true" />
                  </button>
                </div>
              ) : (
                <StatePanel
                  titleAs="h3"
                  icon={<Car size={22} />}
                  title={t('sched.no_live_title')}
                  text={t('sched.no_live_desc')}
                />
              )}
            </section>
          )}

          {/* Запланированные поездки */}
          {((segment === 'all' && plannedTrips.length > 0) || segment === 'planned') && (
            <section className="sched-section" aria-label={t('sched.planned_section')}>
              {segment === 'all' && (
                <div className="sched-section-label">
                  <Calendar size={13} aria-hidden="true" />
                  <span>{t('sched.planned_section')}</span>
                </div>
              )}

              {plannedTrips.length === 0 ? (
                <StatePanel
                  titleAs="h3"
                  icon={<Calendar size={22} />}
                  title={t('sched.empty_title')}
                  text={t('sched.empty_desc')}
                />
              ) : (
                <div className="sched-list">
                  {plannedTrips.map((trip, idx) => {
                    const priceLabel = formatPriceBadge(trip);
                    return (
                      <div key={`${trip.trip_id}-${idx}`} className="sched-card">
                        <div className={`sched-card-accent ${trip.role === 'driver' ? 'accent-driver' : 'accent-passenger'}`} />

                        <div className="sched-card-top">
                          <span className={`sched-role-chip ${trip.role === 'driver' ? 'driver' : 'passenger'}`}>
                            {trip.role === 'driver' ? (
                              <><Car size={11} aria-hidden="true" /> {t('matches.driver')}</>
                            ) : (
                              <><Users size={11} aria-hidden="true" /> {t('matches.passenger')}</>
                            )}
                          </span>
                          <div className="sched-top-meta">
                            {priceLabel && <span className="sched-price-chip">{priceLabel}</span>}
                            <span className="sched-date-text">
                              {formatDate(trip.date)}
                              {trip.date && trip.date !== today && trip.date !== tomorrow && (
                                <span className="sched-days-until"> ({daysUntil(trip.date)})</span>
                              )}
                            </span>
                          </div>
                        </div>

                        <TripRoute origin={trip.origin} destination={trip.destination} />

                        <div className="sched-time-row">
                          <Clock size={13} color="var(--info)" aria-hidden="true" />
                          <span className="sched-time">{trip.time}</span>
                          {trip.role === 'driver' && (
                            <div className="sched-seats-mini">
                              <Users size={12} color="var(--primary)" aria-hidden="true" />
                              <span>{trip.seats_taken} / {trip.seats}</span>
                            </div>
                          )}
                          {trip.recurrence_days && (
                            <div className="sched-seats-mini" title={t('dash.repeat_days')}>
                              <Repeat size={12} color="var(--primary)" aria-hidden="true" />
                              <span>
                                {trip.recurrence_days
                                  .split(',')
                                  .filter(Boolean)
                                  .map((d) => t(`dash.weekday_${d.trim()}`))
                                  .join(', ')}
                              </span>
                            </div>
                          )}
                        </div>

                        {trip.role === 'driver' && trip.passengers && trip.passengers.length > 0 && (
                          <div className="sched-inline-partners">
                            {trip.passengers.map((p) => (
                              <div key={p.id} className="sched-partner-row">
                                <PassengerIdentity person={p} newLabel={t('rating.new')} />
                              </div>
                            ))}
                          </div>
                        )}

                        {trip.role === 'passenger' && trip.driver && (
                          <div className="sched-inline-partners">
                            <div className="sched-partner-row">
                              <PassengerIdentity person={trip.driver} newLabel={t('rating.new')} />
                              {trip.driver.car_model && (
                                <span className="sched-car-mini">
                                  {trip.driver.car_model}
                                  {trip.driver.car_plate ? ` · ${trip.driver.car_plate}` : ''}
                                </span>
                              )}
                            </div>
                          </div>
                        )}

                        <div className="sched-actions">
                          <button
                            type="button"
                            className="sched-open-btn"
                            onClick={() => onOpenTrip?.(trip)}
                          >
                            {t('sched.open_trip')} <ChevronRight size={15} aria-hidden="true" />
                          </button>
                          <button
                            type="button"
                            className={`sched-cancel-btn ${cancellingId === trip.trip_id ? 'loading' : ''}${confirmCancelId === trip.trip_id ? ' is-confirming' : ''}`}
                            onClick={() => handleCancelPlanned(trip)}
                            disabled={cancellingId === trip.trip_id}
                            title={
                              confirmCancelId === trip.trip_id
                                ? t('trip.cancel_confirm')
                                : trip.role === 'driver'
                                  ? t('sched.cancel')
                                  : t('sched.decline_trip')
                            }
                            aria-label={
                              confirmCancelId === trip.trip_id
                                ? t('trip.cancel_confirm')
                                : trip.role === 'driver'
                                  ? t('sched.cancel')
                                  : t('sched.decline_trip')
                            }
                            aria-busy={cancellingId === trip.trip_id}
                          >
                            <Trash2 size={15} aria-hidden="true" />
                          </button>
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </section>
          )}

          {/* Завершённые поездки — разнесены на «Ждут оценки» и приглушённую «История» */}
          {segment === 'all' && completedTrips.length > 0 && renderCompletedSections()}
          {segment === 'completed' && renderCompletedSections()}
        </>
      )}

      {reviewTarget && (
        <ReviewModal
          partner={reviewTarget}
          onSubmit={async (rating, text) => {
            try {
              await api.submitReview(reviewTarget.id, rating, text, reviewTarget.trip_id);
              setError('');
              setTrips((prev) => prev.map((item) => {
                if (item.trip_id !== reviewTarget.trip_id) return item;
                const next = { ...item };
                if (Array.isArray(next.passengers)) {
                  next.passengers = next.passengers.map((p) => (
                    p.id === reviewTarget.id ? { ...p, reviewed: true } : p
                  ));
                }
                if (next.driver && next.driver.id === reviewTarget.id) {
                  next.driver = { ...next.driver, reviewed: true };
                }
                return next;
              }));
              clearTimeout(reviewCloseTimerRef.current);
              reviewCloseTimerRef.current = setTimeout(() => setReviewTarget(null), 1500);
              return true;
            } catch (e) {
              return { ok: false, error: e.message };
            }
          }}
          onSkip={() => {
            clearTimeout(reviewCloseTimerRef.current);
            setReviewTarget(null);
          }}
        />
      )}
    </div>
  );
}
