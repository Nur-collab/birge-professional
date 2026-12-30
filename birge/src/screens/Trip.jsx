import React, { Suspense, lazy, useState, useEffect, useMemo, useRef } from 'react';
import {
  AlertTriangle, ArrowLeft, ArrowRight, CheckCircle2, Navigation, MessageCircle, Star, ShieldCheck,
  Car, Zap, Users, Calendar, XCircle,
  Map as MapIcon, ChevronDown, Flag
} from 'lucide-react';
import { useTranslation } from 'react-i18next';
import Chat from '../components/Chat';
import ReportModal from '../components/ReportModal';
import SafetySheetModal from '../components/SafetySheetModal';
import TripInquiryModal from '../components/TripInquiryModal';
import UserAvatar from '../components/UserAvatar';
import { api } from '../utils/api';
import { localDateStr } from '../utils/date';
import { buildPassengerColorMap } from '../utils/pickupColors';
import { formatUserRating } from '../utils/rating';
import TripAcceptedCard from '../components/TripAcceptedCard';
import TripPaymentCard from './trip/TripPaymentCard';
import TripPickupPlanSection from './trip/TripPickupPlanSection';
import './Trip.css';

const RealMap = lazy(() => import('../components/RealMap'));

export default function Trip({
  trip,
  currentUser,
  onPanic,
  onFinish,
  onCancelled,
  onStatusChange = null,
  onNewMessage,
  onBack,
  inquiryUnread = null,
  onMarkInquiryRead = null,
}) {
  const { t } = useTranslation();
  const [goingNotified, setGoingNotified] = useState(false);
  const [goingError, setGoingError] = useState('');
  const [passengers, setPassengers] = useState([]);
  const [seats, setSeats] = useState(trip?.seats || 3);
  const [cancelConfirm, setCancelConfirm] = useState(false); // шаг подтверждения отмены
  const [cancelling, setCancelling] = useState(false);
  const [cancelError, setCancelError] = useState('');
  const [showMap, setShowMap] = useState(false);
  const [reportTarget, setReportTarget] = useState(null);
  const [showSafetySheet, setShowSafetySheet] = useState(false);
  const [showInquiries, setShowInquiries] = useState(false);
  const closeInquiries = React.useCallback(() => setShowInquiries(false), []);
  const tripInquiryUnread = trip?.id ? inquiryUnread?.byTrip?.[trip.id] || null : null;
  const [shareLocation, setShareLocation] = useState(false);
  const [liveLocations, setLiveLocations] = useState([]);
  const [locationError, setLocationError] = useState('');
  const [pickupPlan, setPickupPlan] = useState(null);
  const [pickupSent, setPickupSent] = useState(false);
  const [pickupShareError, setPickupShareError] = useState('');
  const [tripStarted, setTripStarted] = useState(trip?.status === 'in_progress');
  const [startingTrip, setStartingTrip] = useState(false);
  const [startError, setStartError] = useState('');
  const [selectedPassengerId, setSelectedPassengerId] = useState(null);
  const lastLocationSentRef = useRef(0);
  const cancelTimerRef = useRef(null);
  const chatSectionRef = useRef(null);

  // Определяем: поездка запланирована (дата в будущем) и роль текущего пользователя.
  const today = localDateStr();
  const tripDate = trip?.date && trip.date !== 'Сегодня' ? trip.date : today;
  const isTerminal = ['completed', 'cancelled', 'passenger_cancelled'].includes(trip?.status);
  const isCompleted = trip?.status === 'completed';
  const isScheduled = !isTerminal && tripDate > today;
  const isDriver = trip?.isDriver ?? (trip?.role === 'driver' && (!currentUser?.id || trip?.user_id === currentUser?.id || trip?.userId === currentUser?.id));
  const tripOwnerId = trip?.user_id ?? trip?.userId;
  const isTripOwner = tripOwnerId != null
    && currentUser?.id != null
    && Number(tripOwnerId) === Number(currentUser.id);
  const canOpenInquiries = isDriver || isTripOwner;
  const tripId = trip?.id;

  useEffect(() => () => {
    clearTimeout(cancelTimerRef.current);
  }, []);

  // Другая сторона может завершить поездку, пока этот экран открыт (например,
  // водитель нажал «Завершить»). Без polling пассажир оставался на экране
  // активной поездки до ручного обновления страницы.
  const onFinishRef = useRef(onFinish);
  const onCancelledRef = useRef(onCancelled);
  const onStatusChangeRef = useRef(onStatusChange);
  const remoteStatusHandledRef = useRef(null);
  const tRef = useRef(t);
  tRef.current = t;

  useEffect(() => {
    onFinishRef.current = onFinish;
  }, [onFinish]);

  useEffect(() => {
    onCancelledRef.current = onCancelled;
  }, [onCancelled]);

  useEffect(() => {
    onStatusChangeRef.current = onStatusChange;
  }, [onStatusChange]);

  useEffect(() => {
    if (!trip?.id || isScheduled || isDriver || isTerminal) return undefined;
    let cancelled = false;
    const checkRemoteStatus = async () => {
      if (cancelled || remoteStatusHandledRef.current === trip.id) return;
      if (typeof document !== 'undefined' && document.visibilityState === 'hidden') return;
      try {
        const fresh = await api.getTrip(trip.id);
        if (cancelled || remoteStatusHandledRef.current === trip.id || !fresh) return;
        if (fresh.status === 'completed') {
          remoteStatusHandledRef.current = trip.id;
          await onFinishRef.current?.({ alreadyCompleted: true });
        } else if (fresh.status === 'cancelled') {
          remoteStatusHandledRef.current = trip.id;
          onCancelledRef.current?.();
        } else if (fresh.status === 'in_progress') {
          setTripStarted(true);
          onStatusChangeRef.current?.(trip.id, 'in_progress');
        }
      } catch (err) {
        if (!cancelled && Number(err?.status) === 404 && remoteStatusHandledRef.current !== trip.id) {
          remoteStatusHandledRef.current = trip.id;
          onCancelledRef.current?.();
        }
      }
    };
    const interval = setInterval(checkRemoteStatus, 12000);
    document.addEventListener('visibilitychange', checkRemoteStatus);
    checkRemoteStatus();
    return () => {
      cancelled = true;
      clearInterval(interval);
      document.removeEventListener('visibilitychange', checkRemoteStatus);
    };
  }, [trip?.id, isScheduled, isDriver, isTerminal]);

  // Opt-in live GPS sharing during an active/scheduled trip.
  useEffect(() => {
    if (!shareLocation || !trip?.id || isTerminal) return undefined;
    if (typeof navigator === 'undefined' || !navigator.geolocation) {
      setLocationError(tRef.current('trip.live_geo_unavailable'));
      setShareLocation(false);
      return undefined;
    }
    setLocationError('');
    let cancelled = false;
    const pushPos = (pos) => {
      const now = Date.now();
      if (now - lastLocationSentRef.current < 4500) return;
      lastLocationSentRef.current = now;
      api.updateTripLocation?.(trip.id, {
        lat: pos.coords.latitude,
        lng: pos.coords.longitude,
        accuracy_m: pos.coords.accuracy,
      }).then((res) => {
        if (!cancelled && Array.isArray(res?.locations)) setLiveLocations(res.locations);
      }).catch(() => {});
    };
    const watchId = navigator.geolocation.watchPosition(
      pushPos,
      (err) => {
        // Keep sharing enabled across transient GPS timeouts (code 3) indoors/tunnels.
        if (!cancelled && err?.code !== 3) {
          setLocationError(tRef.current('trip.live_geo_unavailable'));
          setShareLocation(false);
        }
      },
      { enableHighAccuracy: true, maximumAge: 5000, timeout: 10000 },
    );
    return () => {
      cancelled = true;
      navigator.geolocation.clearWatch?.(watchId);
      api.clearTripLocation?.(trip.id)?.catch?.(() => {});
    };
  }, [shareLocation, trip?.id, isTerminal]);

  // Poll companions' live locations while map is open or sharing is active.
  useEffect(() => {
    if (!trip?.id || isTerminal || (!showMap && !shareLocation)) return undefined;
    let cancelled = false;
    const pull = () => {
      if (typeof document !== 'undefined' && document.visibilityState === 'hidden') return;
      api.getTripLocations?.(trip.id).then((res) => {
        if (!cancelled && Array.isArray(res?.locations)) {
          setLiveLocations(res.locations);
        }
      }).catch(() => {});
    };
    pull();
    const timer = setInterval(pull, 5000);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, [trip?.id, showMap, shareLocation, isTerminal]);

  // Load and periodically sync pickup cluster / optimal meeting point plan for all participants.
  useEffect(() => {
    if (!trip?.id) return undefined;
    if (isDriver && passengers.length === 0) {
      setPickupPlan(null);
      return undefined;
    }
    let cancelled = false;
    const pullPlan = () => {
      if (typeof document !== 'undefined' && document.visibilityState === 'hidden') return;
      api.getPickupPlan?.(trip.id).then((plan) => {
        if (!cancelled && plan) setPickupPlan(plan);
      }).catch(() => {});
    };
    pullPlan();
    if (isScheduled || isTerminal) {
      return () => { cancelled = true; };
    }
    const timer = setInterval(pullPlan, 30000);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, [trip?.id, isDriver, isScheduled, isTerminal, passengers.length]);

  useEffect(() => {
    setTripStarted(trip?.status === 'in_progress');
  }, [trip?.status]);

  const handleSharePickupInChat = async () => {
    if (!pickupPlan?.stops?.length || !trip?.id) return;
    const lines = pickupPlan.stops.map((s) => {
      const paxNames = (s.passengers || []).map((p) => `${p.name || ''} (${p.walk_distance_m} м)`).join(', ');
      return `${s.index}. ${s.label}${paxNames ? ` — ${paxNames}` : ''}`;
    });
    const text = `${t('trip.pickup_chat_prefix')}: ${lines.join(' | ')}`;
    setPickupShareError('');
    try {
      await api.sendChatMessage(trip.id, text);
      setPickupSent(true);
    } catch {
      setPickupShareError(t('trip.pickup_share_error'));
    }
  };

  // Для пассажира: показываем карточку "Поездка принята" при первом входе
  // Ключ хранится в sessionStorage чтобы не показывать повторно при переключении вкладок
  const [showAcceptedCard, setShowAcceptedCard] = useState(() => {
    if (isDriver || !tripId) return false;
    try {
      return !sessionStorage.getItem(`birge_trip_card_shown_${tripId}`);
    } catch {
      return false;
    }
  });

  useEffect(() => {
    if (!showAcceptedCard || isDriver || !tripId) return;
    try {
      sessionStorage.setItem(`birge_trip_card_shown_${tripId}`, '1');
    } catch {
      // Ignore storage access or quota failures.
    }
  }, [showAcceptedCard, isDriver, tripId]);

  // Загружаем список пассажиров для водителя (и обновляем каждые 5 сек)
  useEffect(() => {
    if (!trip?.id || !isDriver) return undefined;
    let cancelled = false;
    const load = () => {
      if (typeof document !== 'undefined' && document.visibilityState === 'hidden') return;
      api.getTripPassengers(trip.id).then(data => {
        if (cancelled || !data) return;
        setPassengers(data.passengers || []);
        setSeats(data.seats || 3);
      }).catch(() => {});
    };
    load();
    if (isTerminal) {
      return () => {
        cancelled = true;
      };
    }
    const interval = setInterval(load, 5000);
    return () => {
      cancelled = true;
      clearInterval(interval);
    };
  }, [trip?.id, isDriver, isTerminal]);

  const mapFromCoords = useMemo(() => (
    pickupPlan?.driver_origin_lat != null && pickupPlan?.driver_origin_lng != null
      ? [pickupPlan.driver_origin_lat, pickupPlan.driver_origin_lng]
      : (trip?.origin_lat != null && trip?.origin_lng != null ? [trip.origin_lat, trip.origin_lng] : null)
  ), [
    pickupPlan?.driver_origin_lat,
    pickupPlan?.driver_origin_lng,
    trip?.origin_lat,
    trip?.origin_lng,
  ]);
  const mapToCoords = useMemo(() => (
    pickupPlan?.driver_dest_lat != null && pickupPlan?.driver_dest_lng != null
      ? [pickupPlan.driver_dest_lat, pickupPlan.driver_dest_lng]
      : (trip?.dest_lat != null && trip?.dest_lng != null ? [trip.dest_lat, trip.dest_lng] : null)
  ), [
    pickupPlan?.driver_dest_lat,
    pickupPlan?.driver_dest_lng,
    trip?.dest_lat,
    trip?.dest_lng,
  ]);
  const companionLocations = useMemo(
    () => liveLocations.filter((loc) => Number(loc.user_id) !== Number(currentUser?.id)),
    [liveLocations, currentUser?.id],
  );

  if (!trip) return null;

  const chatRoomId = trip.id;
  const fromLocation = trip.from || trip.origin || '';
  const toLocation = trip.to || trip.destination || '';
  const pickupColorMap = buildPassengerColorMap(pickupPlan?.stops || []);
  const myPickupEntry = !isDriver && currentUser?.id != null
    ? (() => {
      for (const stop of pickupPlan?.stops || []) {
        const pax = (stop.passengers || []).find((p) => Number(p.user_id) === Number(currentUser.id));
        if (pax) return { stop, pax };
      }
      return null;
    })()
    : null;
  const mapFrom = pickupPlan?.driver_origin || fromLocation;
  const mapTo = pickupPlan?.driver_destination || toLocation;

  const handleSelectPassengerOnMap = (uid) => {
    const numericId = Number(uid);
    setSelectedPassengerId((prev) => (prev === numericId ? null : numericId));
    setShowMap(true);
  };

  // Для пассажира — партнёр-водитель
  const partner = trip.user || {};
  const partnerName = isDriver
    ? (passengers.length > 0 ? t('trip.passengers_many', { count: passengers.length }) : t('trip.waiting_passengers_short'))
    : (partner.name || t('matches.driver'));
  const partnerPhoto = partner.photo || null;
  const partnerRating = formatUserRating(partner.trust_rating, partner.reviews_count);
  const partnerVerified = partner.is_verified || false;

  // Данные машины (только для пассажира)
  const carModel = trip.driverCarModel;
  const carPlate = trip.driverCarPlate;
  const carColor = trip.driverCarColor;

  const sendGoingMessage = async () => {
    setGoingError('');
    try {
      await api.sendChatMessage(chatRoomId, t('trip.going_chat_msg'));
      setGoingNotified(true);
    } catch {
      setGoingError(t('trip.going_send_error'));
    }
  };

  const handleStartTrip = async () => {
    if (!trip?.id || startingTrip) return;
    setStartingTrip(true);
    setStartError('');
    try {
      await api.updateTripStatus(trip.id, 'in_progress');
      setTripStarted(true);
      onStatusChangeRef.current?.(trip.id, 'in_progress');
    } catch (e) {
      setStartError(e?.message || t('trip.start_trip_error'));
    } finally {
      setStartingTrip(false);
    }
  };

  /** Отмена поездки водителем или пассажиром */
  const handleCancelTrip = async () => {
    if (!cancelConfirm) {
      // Первый тап — показываем кнопку подтверждения
      setCancelConfirm(true);
      clearTimeout(cancelTimerRef.current);
      // Авто-сброс через 4 сек (не нажал — передумал)
      cancelTimerRef.current = setTimeout(() => setCancelConfirm(false), 4000);
      return;
    }
    // Второй тап — подтверждение получено, отменяем
    clearTimeout(cancelTimerRef.current);
    setCancelling(true);
    setCancelError('');
    try {
      await api.updateTripStatus(trip.id, isDriver ? 'cancelled' : 'passenger_cancelled');
      // Отмена — это не завершение поездки: не показываем модал отзыва.
      if (onCancelled) onCancelled();
      else onFinish();
    } catch (e) {
      // Не закрываем экран, если сервер не подтвердил отмену.
      setCancelError(e.message);
    } finally {
      setCancelling(false);
    }
  };

  const focusChat = () => {
    const section = chatSectionRef.current;
    if (!section) return;
    section.scrollIntoView?.({ behavior: 'smooth', block: 'start' });
    section.querySelector('input')?.focus?.({ preventScroll: true });
  };

  return (
    <div className="trip screen-content">
      {typeof onBack === 'function' && (
        <div className="trip-back-bar">
          <button type="button" className="trip-back-btn" onClick={onBack}>
            <ArrowLeft size={16} aria-hidden="true" />
            <span>{t('trip.back_to_trips')}</span>
          </button>
        </div>
      )}

      {/* Карточка "Поездка принята" — только для пассажира, только при первом открытии */}
      {showAcceptedCard && !isDriver && (
        <TripAcceptedCard
          trip={trip}
          onDismiss={() => setShowAcceptedCard(false)}
        />
      )}

      {/* Компактная sticky-строка: только маршрут и статус */}
      <div className="trip-sticky-bar glass-panel">
        <div className="trip-sticky-main">
          <h2 className="trip-route-title">
            <span>{fromLocation}</span>
            <ArrowRight size={14} aria-hidden="true" />
            <span>{toLocation}</span>
          </h2>
          <div className="trip-sticky-meta">
            <span className="trip-kicker">
              {trip.date || t('common.today')} · {trip.time}
            </span>
            <div className={`trip-status-pill ${isTerminal ? 'is-terminal' : isScheduled ? 'is-scheduled' : 'is-active'}`}>
              {isTerminal ? (
                <span>{isCompleted ? t('trip.status_completed') : t('trip.status_cancelled')}</span>
              ) : isScheduled ? (
                <><Calendar size={11} aria-hidden="true" /> {t('trip.status_scheduled')}</>
              ) : (
                <><span className="trip-status-dot" aria-hidden="true" /> {t('trip.status_active')}</>
              )}
            </div>
          </div>
        </div>
        {!isScheduled && !isTerminal && (
          <button type="button" className="panic-btn" onClick={() => setShowSafetySheet(true)} title={t('trip.panic_title')} aria-label={t('trip.panic_aria')}>
            <AlertTriangle size={18} aria-hidden="true" />
          </button>
        )}
      </div>

      <div className="trip-layout">
        <div className="trip-col-main">
      {/* Карточка поездки: участники и действия остаются в обычном потоке */}
      <div className="trip-header glass-panel">
        {!isDriver && !isTerminal && (
          <button type="button" className="trip-chat-cta" onClick={focusChat}>
            <MessageCircle size={15} aria-hidden="true" />
            <span>{t('trip.message_driver')}</span>
          </button>
        )}

        {/* Для ВОДИТЕЛЯ — счётчик мест + список пассажиров */}
        {isDriver ? (
          <div className="passengers-section">
            <div className="seats-counter">
              <Users size={14} color="var(--primary)" />
              <span style={{ fontSize: '0.85rem', fontWeight: 600, color: 'var(--text-muted)' }}>
                {t('trip.passengers_count', { count: passengers.length, seats })}
              </span>
              <div className="seats-dots">
                {Array.from({ length: seats }).map((_, i) => (
                  <div key={i} className={`seat-dot ${i < passengers.length ? 'taken' : 'free'}`} />
                ))}
              </div>
            </div>

            {passengers.length === 0 ? (
              !isTerminal && (
                <p style={{ color: 'var(--text-muted)', fontSize: '0.82rem', textAlign: 'center', margin: '8px 0' }}>
                  {t('trip.waiting_passengers')}
                </p>
              )
            ) : (
              <div className="passengers-list">
                {passengers.map(p => (
                  <div key={p.id} className="passenger-row">
                    <UserAvatar photo={p.photo} name={p.name} size={34}
                      style={{ width: 34, height: 34, borderRadius: '50%', objectFit: 'cover', border: '2px solid var(--accent-soft)' }} />
                    <div style={{ flex: 1 }}>
                      <div style={{ fontWeight: 600, fontSize: '0.85rem', color: 'var(--text-main)' }}>{p.name}</div>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 3 }}>
                        <Star size={10} fill="var(--warning)" color="var(--warning)" />
                        <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>
                          {formatUserRating(p.trust_rating, p.reviews_count) || t('rating.new')}
                        </span>
                        {p.is_verified && <ShieldCheck size={11} color="var(--primary)" />}
                      </div>
                    </div>
                    <button
                      type="button"
                      className="trip-report-mini-btn"
                      onClick={() => setReportTarget({ id: p.id, name: p.name })}
                      aria-label={t('trip.report_btn')}
                      title={t('trip.report_btn')}
                    >
                      <Flag size={13} aria-hidden="true" />
                    </button>
                  </div>
                ))}
              </div>
            )}

            {/* Кнопка "Выезжаю!" — только если поездка сегодня и активна */}
            {!isTerminal && !isScheduled && (
              <>
                <button
                  type="button"
                  className={`going-btn ${goingNotified ? 'going-btn-done' : ''}`}
                  disabled={goingNotified || passengers.length === 0}
                  onClick={sendGoingMessage}
                >
                  {goingNotified ? t('trip.going_notified') : <><Zap size={15} /> {t('trip.going_btn')}</>}
                </button>
                {goingError && <p className="trip-cancel-error" role="alert" style={{ marginTop: 6 }}>{goingError}</p>}
              </>
            )}
          </div>
        ) : (
          /* Для ПАССАЖИРА — карточка водителя */
          <div className="partner-card">
            <div style={{ position: 'relative', flexShrink: 0 }}>
              <UserAvatar photo={partnerPhoto} name={partnerName} size={44}
                style={{ width: 44, height: 44, borderRadius: '50%', objectFit: 'cover', border: '2px solid var(--bg-card)', boxShadow: '0 2px 8px var(--shadow-medium)' }} />
              {partnerVerified && (
                <div style={{ position: 'absolute', bottom: -2, right: -2, background: 'var(--primary)', borderRadius: '50%', width: 16, height: 16, display: 'flex', alignItems: 'center', justifyContent: 'center', border: '2px solid var(--bg-card)' }}>
                  <ShieldCheck size={9} color='var(--on-primary)' />
                </div>
              )}
            </div>
            <div style={{ flex: 1, minWidth: 0 }}>
              <div style={{ fontWeight: 600, fontSize: '0.9rem', color: 'var(--text-main)', overflowWrap: 'anywhere' }}>{partnerName}</div>
              <div style={{ display: 'flex', alignItems: 'center', gap: 3, marginTop: 2 }}>
                <Star size={11} fill="var(--warning)" color="var(--warning)" />
                <span style={{ fontSize: '0.78rem', color: 'var(--text-muted)' }}>
                  {partnerRating || t('rating.new')}
                </span>
              </div>
              {carModel && (
                <div style={{ marginTop: 5, display: 'flex', alignItems: 'center', gap: 5, flexWrap: 'wrap' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 4, background: 'var(--accent-soft)', border: '1px solid var(--accent-soft)', borderRadius: 8, padding: '2px 8px' }}>
                    <Car size={11} color="var(--primary)" />
                    <span style={{ fontSize: '0.75rem', fontWeight: 600, color: 'var(--primary)' }}>
                      {carModel}{carColor ? ` · ${carColor}` : ''}
                    </span>
                  </div>
                  {carPlate && (
                    <div style={{ background: 'var(--inverse-surface)', color: 'var(--inverse-text)', borderRadius: 6, padding: '2px 8px', fontSize: '0.72rem', fontWeight: 700, letterSpacing: '0.5px' }}>
                      {String(carPlate).toUpperCase()}
                    </div>
                  )}
                </div>
              )}
            </div>
            <button
              type="button"
              className="trip-report-link-btn"
              onClick={() => setReportTarget({ id: trip.user_id || trip.userId || partner.id, name: partnerName })}
              style={{ alignSelf: 'flex-start', flexShrink: 0 }}
            >
              <Flag size={11} aria-hidden="true" />
              <span>{t('trip.report_btn')}</span>
            </button>
          </div>
        )}
      </div>

      {/* Одна компактная заметка о запланированной поездке */}
      {isScheduled && (
        <div className="trip-scheduled-note">
          <Calendar size={15} aria-hidden="true" />
          <span>{t('trip.scheduled_banner_sub', { date: trip.date, time: trip.time })}</span>
        </div>
      )}

      {/* Чат — вынесен выше второстепенных секций, чтобы сразу был доступен на первом экране */}
      <div className="trip-chat" ref={chatSectionRef} id="trip-chat">
        <div className="trip-chat-header">
          <h3 className="trip-chat-title">
            <MessageCircle size={15} />
            {isDriver && passengers.length > 1 ? t('trip.group_chat', { count: passengers.length }) : t('trip.chat')}
          </h3>
          {canOpenInquiries && !isTerminal && (
            <button
              type="button"
              className="secondary-btn trip-inquiries-btn"
              onClick={() => setShowInquiries(true)}
            >
              <span>{t('inquiry.open_owner_btn')}</span>
              {tripInquiryUnread?.count > 0 && (
                <span className="inquiry-unread-pill">
                  {tripInquiryUnread.lastSenderName
                    ? `${tripInquiryUnread.lastSenderName} (${tripInquiryUnread.count})`
                    : tripInquiryUnread.count}
                </span>
              )}
            </button>
          )}
        </div>
        <Chat tripId={chatRoomId} currentUser={currentUser} partnerName={partnerName} onNewMessage={onNewMessage} />
      </div>

      {showInquiries && (
        <TripInquiryModal
          trip={trip}
          currentUserId={currentUser?.id ?? null}
          unreadByAsker={tripInquiryUnread?.senders || null}
          onMarkRead={onMarkInquiryRead}
          onClose={closeInquiries}
        />
      )}
        </div>
        <div className="trip-col-side">

      {/* Точки сбора попутчиков (свёрнуты по умолчанию, чтобы не перегружать первый экран) */}
      <TripPickupPlanSection
        pickupPlan={pickupPlan}
        myPickupEntry={myPickupEntry}
        isDriver={isDriver}
        pickupSent={pickupSent}
        pickupShareError={pickupShareError}
        onSharePickupInChat={handleSharePickupInChat}
        currentUserId={currentUser?.id}
        pickupColorMap={pickupColorMap}
        selectedPassengerId={selectedPassengerId}
        onFocusPassengerOnMap={(uid) => {
          setSelectedPassengerId(uid);
          setShowMap(true);
        }}
        onSelectPassengerOnMap={handleSelectPassengerOnMap}
      />

      {/* Карта (раскрывается по нажатию, чтобы не перехватывать скролл и не занимать экран чата) */}
      <div className="trip-map-box">
        {!isTerminal && (
          <div className="trip-map-controls">
            <button
              type="button"
              className={`trip-live-btn ${shareLocation ? 'is-on' : ''}`}
              onClick={() => setShareLocation((prev) => !prev)}
              aria-pressed={shareLocation}
            >
              <Navigation size={14} aria-hidden="true" />
              <span>{shareLocation ? t('trip.live_share_on') : t('trip.live_share_off')}</span>
            </button>
            {liveLocations.length > 0 && (
              <span className="trip-live-count">
                {t('trip.live_active_count', { count: liveLocations.length })}
              </span>
            )}
          </div>
        )}
        {locationError && (
          <p className="trip-location-error" role="alert">{locationError}</p>
        )}
        <button
          type="button"
          className="trip-map-toggle"
          onClick={() => setShowMap((prev) => !prev)}
          aria-expanded={showMap}
        >
          <span className="trip-map-toggle-left">
            <MapIcon size={16} aria-hidden="true" />
            <span>{showMap ? t('trip.map_hide') : t('trip.map_show')}</span>
          </span>
          <ChevronDown
            size={17}
            className={`trip-map-chevron ${showMap ? 'open' : ''}`}
            aria-hidden="true"
          />
        </button>
        {showMap && (
          <div className="trip-map-frame">
            <Suspense
              fallback={(
                <div className="trip-map-loading">
                  {t('map.loading')}
                </div>
              )}
            >
              <RealMap
                from={mapFrom}
                to={mapTo}
                fromCoords={mapFromCoords}
                toCoords={mapToCoords}
                liveMarkers={companionLocations}
                pickupStops={pickupPlan?.stops || []}
                selectedPassengerId={selectedPassengerId}
                onSelectPassenger={setSelectedPassengerId}
                height="260px"
              />
            </Suspense>
          </div>
        )}
      </div>

      {/* Оплата / компенсация расходов (для пассажира) */}
      <TripPaymentCard trip={trip} isDriver={isDriver} currentUserId={currentUser?.id} />
        </div>
      </div>

      {/* Действия */}
      {!isTerminal && (
        <div className="trip-actions">

          {!isScheduled && (
            isDriver && !tripStarted && passengers.length > 0 ? (
              <>
                <button
                  type="button"
                  className="primary-btn"
                  onClick={handleStartTrip}
                  disabled={startingTrip}
                  aria-busy={startingTrip}
                >
                  <Zap size={16} aria-hidden="true" />
                  <span>{startingTrip ? t('trip.starting_trip') : t('trip.start_trip')}</span>
                </button>
                {startError && <p className="trip-cancel-error" role="alert">{startError}</p>}
              </>
            ) : (
              <>
                <button
                  type="button"
                  className="primary-btn finish-btn"
                  disabled={!isDriver && !tripStarted && trip.status !== 'completed'}
                  onClick={async () => {
                    // The local action already closes the trip; stop the status poll
                    // from opening the review modal a second time, and re-arm if it fails.
                    const currentId = trip?.id;
                    remoteStatusHandledRef.current = currentId;
                    try {
                      const ok = await onFinish({
                        partner: isDriver ? (passengers[0] || null) : (trip?.user || null),
                        partners: isDriver ? passengers : undefined,
                      });
                      if (ok === false && remoteStatusHandledRef.current === currentId) {
                        remoteStatusHandledRef.current = null;
                      }
                    } catch {
                      if (remoteStatusHandledRef.current === currentId) {
                        remoteStatusHandledRef.current = null;
                      }
                    }
                  }}
                >
                  <CheckCircle2 size={17} aria-hidden="true" />
                  <span>{isDriver ? t('trip.finish_driver') : t('trip.finish_passenger')}</span>
                </button>
                {!isDriver && !tripStarted && trip.status !== 'completed' && (
                  <p className="trip-cancel-policy-note">{t('trip.waiting_driver_start')}</p>
                )}
              </>
            )
          )}

          {/* Кнопка отмены — для пассажира и для водителя */}
          <button
            type="button"
            className={`trip-cancel-btn${cancelConfirm ? ' is-confirming' : ''}`}
            onClick={handleCancelTrip}
            disabled={cancelling}
            aria-busy={cancelling}
          >
            <XCircle size={18} />
            {cancelling
              ? t('trip.cancelling')
              : cancelConfirm
              ? t('trip.cancel_confirm')
              : isDriver
              ? t('trip.cancel_trip_driver')
              : t('trip.cancel_trip')}
          </button>
          {cancelError && (
            <p className="trip-cancel-error" role="alert">
              {cancelError}
            </p>
          )}
          <p className="trip-cancel-policy-note">{t('trip.cancel_policy_hint')}</p>

        </div>
      )}

      {reportTarget && (
        <ReportModal
          targetUser={reportTarget}
          tripId={trip.id}
          onClose={() => setReportTarget(null)}
        />
      )}

      {showSafetySheet && (
        <SafetySheetModal
          trip={trip}
          isDriver={isDriver}
          onSendSos={() => onPanic?.()}
          onClose={() => setShowSafetySheet(false)}
        />
      )}

    </div>
  );
}
