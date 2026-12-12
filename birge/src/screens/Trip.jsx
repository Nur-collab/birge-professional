import React, { Suspense, lazy, useState, useEffect, useMemo, useRef } from 'react';
import {
  AlertTriangle, ArrowLeft, ArrowRight, Navigation, MessageCircle, Star, ShieldCheck,
  Car, Zap, Users, Calendar, XCircle, CreditCard, Copy, Check,
  Map as MapIcon, ChevronDown, Flag
} from 'lucide-react';
import { useTranslation } from 'react-i18next';
import Chat from '../components/Chat';
import ReportModal from '../components/ReportModal';
import TripInquiryModal from '../components/TripInquiryModal';
import UserAvatar from '../components/UserAvatar';
import { api } from '../utils/api';
import { localDateStr } from '../utils/date';
import { buildPassengerColorMap, estimateWalkMinutes, passengerInitial } from '../utils/pickupColors';
import { copyToClipboardSafely } from '../utils/platform';
import TripAcceptedCard from '../components/TripAcceptedCard';
import './Trip.css';

const RealMap = lazy(() => import('../components/RealMap'));

export default function Trip({
  trip,
  currentUser,
  onPanic,
  onFinish,
  onCancelled,
  onNewMessage,
  onBack,
  inquiryUnread = null,
  onMarkInquiryRead = null,
}) {
  const { t } = useTranslation();
  const [goingNotified, setGoingNotified] = useState(false);
  const [passengers, setPassengers] = useState([]);
  const [seats, setSeats] = useState(trip?.seats || 3);
  const [cancelConfirm, setCancelConfirm] = useState(false); // шаг подтверждения отмены
  const [cancelling, setCancelling] = useState(false);
  const [cancelError, setCancelError] = useState('');
  const [copied, setCopied] = useState(false);
  const [driverPayment, setDriverPayment] = useState({
    bank: '',
    details: '',
  });
  const [paymentLoaded, setPaymentLoaded] = useState(false);
  const [paymentError, setPaymentError] = useState('');
  const [showMap, setShowMap] = useState(false);
  const [reportTarget, setReportTarget] = useState(null);
  const [showInquiries, setShowInquiries] = useState(false);
  const closeInquiries = React.useCallback(() => setShowInquiries(false), []);
  const tripInquiryUnread = trip?.id ? inquiryUnread?.byTrip?.[trip.id] || null : null;
  const [shareLocation, setShareLocation] = useState(false);
  const [liveLocations, setLiveLocations] = useState([]);
  const [locationError, setLocationError] = useState('');
  const [pickupPlan, setPickupPlan] = useState(null);
  const [pickupSent, setPickupSent] = useState(false);
  const [selectedPassengerId, setSelectedPassengerId] = useState(null);
  const lastLocationSentRef = useRef(0);
  const copiedTimerRef = useRef(null);
  const cancelTimerRef = useRef(null);
  const chatSectionRef = useRef(null);

  // Определяем: поездка запланирована (дата в будущем) и роль текущего пользователя.
  const today = localDateStr();
  const tripDate = trip?.date && trip.date !== 'Сегодня' ? trip.date : today;
  const isScheduled = tripDate > today;
  const isDriver = trip?.isDriver ?? (trip?.role === 'driver' && (!currentUser?.id || trip?.user_id === currentUser?.id || trip?.userId === currentUser?.id));
  const tripId = trip?.id;

  useEffect(() => () => {
    clearTimeout(copiedTimerRef.current);
    clearTimeout(cancelTimerRef.current);
  }, []);

  // Другая сторона может завершить поездку, пока этот экран открыт (например,
  // водитель нажал «Завершить»). Без polling пассажир оставался на экране
  // активной поездки до ручного обновления страницы.
  const onFinishRef = useRef(onFinish);
  const onCancelledRef = useRef(onCancelled);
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
    if (!trip?.id || isScheduled || isDriver) return undefined;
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
  }, [trip?.id, isScheduled, isDriver]);

  // Opt-in live GPS sharing during an active/scheduled trip.
  useEffect(() => {
    if (!shareLocation || !trip?.id) return undefined;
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
      () => {
        if (!cancelled) {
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
  }, [shareLocation, trip?.id]);

  // Poll companions' live locations while map is open or sharing is active.
  useEffect(() => {
    if (!trip?.id || (!showMap && !shareLocation)) return undefined;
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
  }, [trip?.id, showMap, shareLocation]);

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
    if (isScheduled) {
      return () => { cancelled = true; };
    }
    const timer = setInterval(pullPlan, 10000);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, [trip?.id, isDriver, isScheduled, passengers.length]);

  const handleSharePickupInChat = async () => {
    if (!pickupPlan?.stops?.length || !trip?.id) return;
    const lines = pickupPlan.stops.map((s) => {
      const paxNames = (s.passengers || []).map((p) => `${p.name || ''} (${p.walk_distance_m} м)`).join(', ');
      return `${s.index}. ${s.label}${paxNames ? ` — ${paxNames}` : ''}`;
    });
    const text = `${t('trip.pickup_chat_prefix')}: ${lines.join(' | ')}`;
    try {
      await api.sendChatMessage(trip.id, text);
      setPickupSent(true);
    } catch {}
  };

  // Для пассажира: показываем карточку "Поездка принята" при первом входе
  // Ключ хранится в sessionStorage чтобы не показывать повторно при переключении вкладок
  const [showAcceptedCard, setShowAcceptedCard] = useState(() => {
    if (isDriver || !tripId) return false;
    const key = `birge_trip_card_shown_${tripId}`;
    try {
      if (sessionStorage.getItem(key)) return false;
      sessionStorage.setItem(key, '1');
      return true;
    } catch (_) {
      return false;
    }
  });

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
    const interval = setInterval(load, 5000);
    return () => {
      cancelled = true;
      clearInterval(interval);
    };
  }, [trip?.id, isDriver]);

  // Реквизиты водителя выдаются только участникам конкретной поездки.
  useEffect(() => {
    setDriverPayment({ bank: '', details: '' });
    setPaymentError('');
    setPaymentLoaded(false);
    setCopied(false);

    if (isDriver || !trip?.id) return undefined;

    let active = true;
    api.getTripPayment(trip.id).then(p => {
      if (!active) return;
      if (p) {
        setDriverPayment({
          bank: p.payment_bank || '',
          details: p.payment_details || '',
        });
        setPaymentError('');
      }
      setPaymentLoaded(true);
    }).catch((e) => {
      if (!active) return;
      setPaymentError(e.message || tRef.current('payment.load_error'));
      setPaymentLoaded(true);
    });

    return () => {
      active = false;
    };
  }, [isDriver, trip?.id]);

  const handleCopyPayment = async () => {
    const targetDetails = driverPayment.details;
    if (!targetDetails) {
      setPaymentError(t('payment.not_specified'));
      return;
    }
    setPaymentError('');
    const copiedOk = await copyToClipboardSafely(targetDetails);
    if (!copiedOk) {
      setCopied(false);
      setPaymentError(t('payment.copy_error'));
      return;
    }
    setCopied(true);
    clearTimeout(copiedTimerRef.current);
    copiedTimerRef.current = setTimeout(() => setCopied(false), 3500);
  };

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
  const partnerRating = partner.trust_rating || 5.0;
  const partnerVerified = partner.is_verified || false;

  // Данные машины (только для пассажира)
  const carModel = trip.driverCarModel;
  const carPlate = trip.driverCarPlate;
  const carColor = trip.driverCarColor;

  const sendGoingMessage = async () => {
    try {
      await api.sendChatMessage(chatRoomId, t('trip.going_chat_msg'));
      setGoingNotified(true);
    } catch (_) {
      // Не показываем ложный успех, если сообщение не доставлено.
    }
  };

  /** Пассажир отменяет свою поездку */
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
            <div className={`trip-status-pill ${isScheduled ? 'is-scheduled' : 'is-active'}`}>
              {isScheduled ? (
                <><Calendar size={11} aria-hidden="true" /> {t('trip.status_scheduled')}</>
              ) : (
                <><span className="trip-status-dot" aria-hidden="true" /> {t('trip.status_active')}</>
              )}
            </div>
          </div>
        </div>
        {!isScheduled && (
          <button type="button" className="panic-btn" onClick={onPanic} title={t('trip.panic_title')} aria-label={t('trip.panic_aria')}>
            <AlertTriangle size={18} aria-hidden="true" />
          </button>
        )}
      </div>

      {/* Карточка поездки: участники и действия остаются в обычном потоке */}
      <div className="trip-header glass-panel">
        {!isDriver && (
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
              <p style={{ color: 'var(--text-muted)', fontSize: '0.82rem', textAlign: 'center', margin: '8px 0' }}>
                {t('trip.waiting_passengers')}
              </p>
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
                        <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>{p.trust_rating?.toFixed(1)}</span>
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

            {/* Кнопка "Выезжаю!" — только если поездка сегодня */}
            {isScheduled ? (
              <div style={{
                textAlign: 'center',
                background: 'var(--bg-subtle)',
                borderRadius: 12,
                padding: '10px 14px',
                fontSize: '0.82rem',
                color: 'var(--text-muted)',
                fontWeight: 600,
              }}>
                {t('trip.going_scheduled_hint')}
              </div>
            ) : (
              <button
                type="button"
                className={`going-btn ${goingNotified ? 'going-btn-done' : ''}`}
                disabled={goingNotified || passengers.length === 0}
                onClick={sendGoingMessage}
              >
                {goingNotified ? t('trip.going_notified') : <><Zap size={15} /> {t('trip.going_btn')}</>}
              </button>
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
            <div style={{ flex: 1 }}>
              <div style={{ fontWeight: 600, fontSize: '0.9rem', color: 'var(--text-main)' }}>{partnerName}</div>
              <div style={{ display: 'flex', alignItems: 'center', gap: 3, marginTop: 2 }}>
                <Star size={11} fill="var(--warning)" color="var(--warning)" />
                <span style={{ fontSize: '0.78rem', color: 'var(--text-muted)' }}>{partnerRating.toFixed(1)}</span>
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
                      {carPlate}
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

      {/* Баннер запланированной поездки */}
      {isScheduled && (
        <div className="trip-scheduled-banner">
          <div className="trip-scheduled-icon">
            <Calendar size={20} color="var(--on-primary)" />
          </div>
          <div>
            <div className="trip-scheduled-title">{t('trip.scheduled_banner_title')}</div>
            <div className="trip-scheduled-sub">{t('trip.scheduled_banner_sub', { date: trip.date, time: trip.time })}</div>
          </div>
        </div>
      )}

      {/* Чат — вынесен выше второстепенных секций, чтобы сразу был доступен на первом экране */}
      <div className="trip-chat" ref={chatSectionRef} id="trip-chat">
        <div className="trip-chat-header">
          <h3 className="trip-chat-title">
            <MessageCircle size={15} />
            {isDriver && passengers.length > 1 ? t('trip.group_chat', { count: passengers.length }) : t('trip.chat')}
          </h3>
          {isDriver && (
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

      {/* Точки сбора попутчиков (свёрнуты по умолчанию, чтобы не перегружать первый экран) */}
      {pickupPlan && pickupPlan.stops?.length > 0 && (
        <details className="trip-pickup-card">
          <summary className="trip-pickup-summary">
            <span className="trip-pickup-summary-main">
              <span>{t('trip.pickup_title')}</span>
              <span className="trip-pickup-summary-pill">
                {myPickupEntry
                  ? t('trip.pickup_summary_my', {
                    index: myPickupEntry.stop.index,
                    meters: myPickupEntry.pax.walk_distance_m ?? 0,
                  })
                  : t('trip.pickup_summary_stops', { count: pickupPlan.stops.length })}
              </span>
            </span>
            <ChevronDown size={16} className="trip-pickup-chevron" aria-hidden="true" />
          </summary>
          <div className="trip-pickup-body">
            {isDriver && (
              <button
                type="button"
                className="secondary-btn trip-pickup-send"
                disabled={pickupSent}
                onClick={handleSharePickupInChat}
              >
                {pickupSent ? t('trip.pickup_sent') : t('trip.pickup_send_chat')}
              </button>
            )}
            {pickupPlan.summary && (
              <div className="trip-pickup-summary-text">{pickupPlan.summary}</div>
            )}
            {myPickupEntry && (
              <div className="trip-pickup-my-card">
                <div className="trip-pickup-my-title">{t('trip.pickup_my_plan_title')}</div>
                <div className="trip-pickup-my-row">
                  <strong>{t('trip.pickup_my_board', { index: myPickupEntry.stop.index, place: myPickupEntry.stop.label })}</strong>
                  <span>
                    {t('trip.pickup_walk_min', {
                      meters: myPickupEntry.pax.walk_distance_m ?? 0,
                      minutes: estimateWalkMinutes(myPickupEntry.pax.walk_distance_m ?? 0),
                    })}
                  </span>
                </div>
                {(myPickupEntry.pax.dropoff_label || pickupPlan.driver_destination) && (
                  <div className="trip-pickup-my-dropoff">
                    {(myPickupEntry.pax.dropoff_walk_m ?? 0) >= 50
                      ? t('trip.pickup_dropoff_stop', {
                        place: myPickupEntry.pax.dropoff_label || pickupPlan.driver_destination,
                        meters: myPickupEntry.pax.dropoff_walk_m,
                      })
                      : t('trip.pickup_dropoff_same', {
                        place: myPickupEntry.pax.dropoff_label || pickupPlan.driver_destination,
                      })}
                  </div>
                )}
                <button
                  type="button"
                  className="secondary-btn trip-pickup-map-btn"
                  onClick={() => {
                    setSelectedPassengerId(Number(currentUser.id));
                    setShowMap(true);
                  }}
                >
                  <MapIcon size={13} aria-hidden="true" />
                  <span>{t('trip.pickup_show_on_map')}</span>
                </button>
              </div>
            )}
            <div className="trip-pickup-stops">
              {pickupPlan.stops.map((stop) => (
                <div key={stop.index} className="trip-pickup-stop">
                  <div className="trip-pickup-stop-head">
                    <strong>#{stop.index} {stop.label}</strong>
                    {stop.driver_shift_m >= 40 ? (
                      <span className="trip-pickup-spread">
                        {t('trip.pickup_driver_shift', { meters: stop.driver_shift_m })}
                      </span>
                    ) : (
                      <span className="trip-pickup-spread">
                        {t('trip.pickup_on_driver_way')}
                      </span>
                    )}
                    {stop.spread_m > 0 && (
                      <span className="trip-pickup-spread">
                        {t('trip.pickup_spread', { meters: stop.spread_m })}
                      </span>
                    )}
                  </div>
                  <div className="trip-pickup-pax-list">
                    {(stop.passengers || []).map((p) => {
                      const uid = Number(p.user_id);
                      const color = pickupColorMap.get(uid) || '#2563eb';
                      const isSelected = selectedPassengerId === uid;
                      const walkM = p.walk_distance_m ?? 0;
                      const walkMin = estimateWalkMinutes(walkM);
                      const isFar = walkM >= 500;
                      const dropWalkM = p.dropoff_walk_m ?? 0;
                      const dropLabel = p.dropoff_label || pickupPlan.driver_destination;
                      return (
                        <button
                          key={uid}
                          type="button"
                          className={`trip-pickup-pax-row ${isSelected ? 'is-selected' : ''}`}
                          onClick={() => handleSelectPassengerOnMap(uid)}
                          aria-pressed={isSelected}
                        >
                          <span className="trip-pickup-pax-dot" style={{ background: color }} aria-hidden="true">
                            {passengerInitial(p.name, uid)}
                          </span>
                          <div className="trip-pickup-pax-info">
                            <div className="trip-pickup-pax-top">
                              <span className="trip-pickup-pax-name">{p.name || `#${uid}`}</span>
                              {p.on_route && (
                                <span className="trip-pickup-badge is-good">{t('trip.pickup_on_route')}</span>
                              )}
                              {isFar && (
                                <span className="trip-pickup-badge is-far">{t('trip.pickup_far_badge')}</span>
                              )}
                            </div>
                            {p.origin && (
                              <div className="trip-pickup-pax-meta">
                                {t('trip.pickup_from_label', { place: p.origin })}
                              </div>
                            )}
                            <div className="trip-pickup-pax-metrics">
                              <span>
                                {walkMin > 0
                                  ? t('trip.pickup_walk_min', { meters: walkM, minutes: walkMin })
                                  : t('trip.pickup_walk', { meters: walkM })}
                              </span>
                            </div>
                            <div className="trip-pickup-pax-meta">
                              {dropLabel
                                ? (dropWalkM >= 50
                                  ? t('trip.pickup_dropoff_stop', { place: dropLabel, meters: dropWalkM })
                                  : t('trip.pickup_dropoff_same', { place: dropLabel }))
                                : (p.dropoff_delta_m >= 50
                                  ? t('trip.pickup_dropoff_delta', { meters: p.dropoff_delta_m })
                                  : null)}
                            </div>
                          </div>
                        </button>
                      );
                    })}
                  </div>
                </div>
              ))}
            </div>
          </div>
        </details>
      )}

      {/* Карта (раскрывается по нажатию, чтобы не перехватывать скролл и не занимать экран чата) */}
      <div className="trip-map-box">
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
      {!isDriver && (
        <div className="trip-payment-card">
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
              <div className="trip-payment-icon">
                <CreditCard size={18} />
              </div>
              <div>
                <span style={{ fontWeight: 700, fontSize: '0.9rem', color: 'var(--text-main)' }}>
                  {t('payment.title')}
                </span>
                <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>
                  {trip.price_negotiable
                    ? t('payment.negotiable')
                    : (trip.price_per_seat || trip.price || 0) > 0
                      ? `${trip.price_per_seat || trip.price} ${t('common.som')} ${t('payment.per_seat')}`
                      : t('payment.free_voluntary')}
                </div>
              </div>
            </div>
            {!trip.price_negotiable && (trip.price_per_seat || trip.price || 0) > 0 && (
              <span style={{ fontSize: '1.15rem', fontWeight: 800, color: 'var(--primary)', fontVariantNumeric: 'tabular-nums' }}>
                {trip.price_per_seat || trip.price} <span style={{ fontSize: '0.82rem' }}>{t('common.som')}</span>
              </span>
            )}
          </div>

          {paymentError && (
            <p style={{ fontSize: '0.78rem', color: 'var(--warning-strong)', margin: '0 0 4px', fontWeight: 600 }}>
              {paymentError}
            </p>
          )}

          {(driverPayment.bank || driverPayment.details) && (
            <div
              style={{
                display: 'flex',
                flexDirection: 'column',
                gap: 2,
                background: 'var(--bg-subtle)',
                borderRadius: 10,
                padding: '8px 10px',
              }}
            >
              {driverPayment.bank && (
                <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)', fontWeight: 600 }}>
                  {t('payment.bank_label')}: {driverPayment.bank}
                </span>
              )}
              {driverPayment.details && (
                <span style={{ fontSize: '0.9rem', color: 'var(--text-main)', fontWeight: 700, wordBreak: 'break-word' }}>
                  {driverPayment.details}
                </span>
              )}
            </div>
          )}

          {driverPayment.details ? (
            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
              <button type="button" onClick={handleCopyPayment} className="trip-payment-btn">
                {copied ? <Check size={16} /> : <Copy size={16} />}
                <span>{copied ? t('payment.copied') : t('payment.copy_btn')}</span>
              </button>
            </div>
          ) : (
            paymentLoaded && !paymentError && (
              <p style={{ fontSize: '0.8rem', color: 'var(--text-muted)', margin: 0 }}>
                {t('payment.not_specified')}
              </p>
            )
          )}
        </div>
      )}

      {/* Действия */}
      <div className="trip-actions">

        {/* Кнопка Отмены — только для ПАССАЖИРА */}
        {!isDriver && (
          <>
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
                : t('trip.cancel_trip')}
            </button>
            {cancelError && (
              <p className="trip-cancel-error">
                {cancelError}
              </p>
            )}
            <p className="trip-cancel-policy-note">{t('trip.cancel_policy_hint')}</p>
          </>
        )}

        {/* Завершить — только в день поездки */}
        {!isScheduled && (
          <button
            type="button"
            className="primary-btn finish-btn"
            onClick={() => {
              // The local action already closes the trip; stop the status poll
              // from opening the review modal a second time.
              remoteStatusHandledRef.current = trip?.id;
              onFinish({
                partner: isDriver ? (passengers[0] || null) : (trip?.user || null),
              });
            }}
          >
            {isDriver ? t('trip.finish_driver') : t('trip.finish_passenger')}
          </button>
        )}

      </div>

      {reportTarget && (
        <ReportModal
          targetUser={reportTarget}
          tripId={trip.id}
          onClose={() => setReportTarget(null)}
        />
      )}

    </div>
  );
}
