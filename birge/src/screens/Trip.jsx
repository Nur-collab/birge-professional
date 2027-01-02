import React, { Suspense, lazy, useState, useEffect, useMemo, useRef, useCallback } from 'react';
import {
  ArrowLeft, ArrowRight, CheckCircle2, Navigation, MessageCircle, Star, ShieldCheck,
  ShieldAlert, MoreVertical, Car, Zap, Users, Calendar, XCircle,
  Map as MapIcon, MapPin, Flag, Send, HelpCircle,
} from 'lucide-react';
import { useTranslation } from 'react-i18next';
import Chat from '../components/Chat';
import ReportModal from '../components/ReportModal';
import SafetySheetModal from '../components/SafetySheetModal';
import TripInquiryModal from '../components/TripInquiryModal';
import UserAvatar from '../components/UserAvatar';
import { useModalFocusTrap } from '../hooks/useModalFocusTrap';
import { api } from '../utils/api';
import { formatTripDateShort, localDateStr } from '../utils/date';
import { buildPassengerColorMap, estimateWalkMinutes } from '../utils/pickupColors';
import { formatUserRating } from '../utils/rating';
import TripAcceptedCard from '../components/TripAcceptedCard';
import TripPaymentCard from './trip/TripPaymentCard';
import TripPickupPlanSection from './trip/TripPickupPlanSection';
import './Trip.css';

const RealMap = lazy(() => import('../components/RealMap'));
const TRIP_FIT_TOP_LEFT = [48, 52];
const TRIP_FIT_BOTTOM_RIGHT = [64, 48];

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
  const { t, i18n } = useTranslation();
  const dateLocale = i18n?.language?.startsWith('ky') ? 'ky-KG' : 'ru-RU';
  const [mobileTab, setMobileTab] = useState('trip');
  const [chatUnread, setChatUnread] = useState(0);
  const [chatDraft, setChatDraft] = useState('');
  const [goingNotified, setGoingNotified] = useState(false);
  const [goingError, setGoingError] = useState('');
  const [passengers, setPassengers] = useState([]);
  const [passengersLoaded, setPassengersLoaded] = useState(false);
  const [seats, setSeats] = useState(trip?.seats || 3);
  const [showMenu, setShowMenu] = useState(false);
  const [showCancelModal, setShowCancelModal] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [cancelError, setCancelError] = useState('');
  const [showMap, setShowMap] = useState(true);
  const [reportTarget, setReportTarget] = useState(null);
  const [showSafetySheet, setShowSafetySheet] = useState(false);
  const [showInquiries, setShowInquiries] = useState(false);
  const closeInquiries = useCallback(() => setShowInquiries(false), []);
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
  const menuWrapRef = useRef(null);
  const cancelDialogRef = useRef(null);
  const mobileTabRef = useRef(mobileTab);
  mobileTabRef.current = mobileTab;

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

  const closeCancelModal = useCallback(() => {
    if (!cancelling) {
      setShowCancelModal(false);
      setCancelError('');
    }
  }, [cancelling]);

  useModalFocusTrap({
    containerRef: cancelDialogRef,
    onClose: closeCancelModal,
    enabled: showCancelModal,
  });

  // Close overflow menu on outside click or Escape.
  useEffect(() => {
    if (!showMenu) return undefined;
    const onPointerDown = (e) => {
      if (menuWrapRef.current && !menuWrapRef.current.contains(e.target)) {
        setShowMenu(false);
      }
    };
    const onKeyDown = (e) => {
      if (e.key === 'Escape') setShowMenu(false);
    };
    document.addEventListener('pointerdown', onPointerDown);
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('pointerdown', onPointerDown);
      document.removeEventListener('keydown', onKeyDown);
    };
  }, [showMenu]);

  const onFinishRef = useRef(onFinish);
  const onCancelledRef = useRef(onCancelled);
  const onStatusChangeRef = useRef(onStatusChange);
  const onNewMessageRef = useRef(onNewMessage);
  const remoteStatusHandledRef = useRef(null);
  const tRef = useRef(t);
  tRef.current = t;

  useEffect(() => { onFinishRef.current = onFinish; }, [onFinish]);
  useEffect(() => { onCancelledRef.current = onCancelled; }, [onCancelled]);
  useEffect(() => { onStatusChangeRef.current = onStatusChange; }, [onStatusChange]);
  useEffect(() => { onNewMessageRef.current = onNewMessage; }, [onNewMessage]);

  // Passenger polls server status so driver-initiated start/finish/cancel reflects promptly.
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

  // Load and sync pickup cluster / optimal meeting point plan.
  useEffect(() => {
    if (!trip?.id) return undefined;
    if (isDriver && passengersLoaded && passengers.length === 0) {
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
  }, [trip?.id, isDriver, isScheduled, isTerminal, passengersLoaded, passengers.length]);

  useEffect(() => {
    setTripStarted(trip?.status === 'in_progress');
  }, [trip?.status]);

  const handleSharePickupInChat = async () => {
    if (!pickupPlan?.stops?.length || !trip?.id) return;
    const lines = pickupPlan.stops.map((s) => {
      const paxNames = (s.passengers || [])
        .map((p) => `${p.name || ''} (${t('trip.walk_distance_exact', { meters: p.walk_distance_m })})`)
        .join(', ');
      return `${s.index}. ${s.label}${paxNames ? ` — ${paxNames}` : ''}`;
    });
    const text = `${t('trip.pickup_chat_prefix')}: ${lines.join(' | ')}`;
    setPickupShareError('');
    setShowMenu(false);
    try {
      await api.sendChatMessage(trip.id, text);
      setPickupSent(true);
    } catch {
      setPickupShareError(t('trip.pickup_share_error'));
    }
  };

  // Passenger welcome card shown once per trip session.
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

  // Driver polls accepted passengers list (track passengersLoaded to avoid finish-CTA flash).
  useEffect(() => {
    if (!trip?.id || !isDriver) {
      setPassengersLoaded(true);
      return undefined;
    }
    let cancelled = false;
    setPassengersLoaded(false);
    const load = () => {
      if (typeof document !== 'undefined' && document.visibilityState === 'hidden') return;
      api.getTripPassengers(trip.id).then((data) => {
        if (cancelled) return;
        if (data) {
          setPassengers(data.passengers || []);
          setSeats(data.seats || 3);
        }
        setPassengersLoaded(true);
      }).catch(() => {
        if (!cancelled) setPassengersLoaded(true);
      });
    };
    load();
    if (isTerminal) {
      return () => { cancelled = true; };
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

  const handleChatMessageReceived = useCallback((msg) => {
    if (mobileTabRef.current !== 'chat') {
      setChatUnread((prev) => prev + 1);
    }
    onNewMessageRef.current?.(msg);
  }, []);

  const handleDraftApplied = useCallback(() => {
    setChatDraft('');
  }, []);

  const handleSelectPassengerOnMap = (uid) => {
    const numericId = Number(uid);
    setSelectedPassengerId((prev) => (prev === numericId ? null : numericId));
    setShowMap(true);
  };

  const handleMentionPassenger = (name) => {
    const first = String(name || '').trim().split(/\s+/)[0];
    if (first) setChatDraft(`@${first} `);
    setMobileTab('chat');
    setChatUnread(0);
  };

  const switchMobileTab = (nextTab) => {
    setMobileTab(nextTab);
    if (nextTab === 'chat') {
      setChatUnread(0);
    }
  };

  const orderedDriverPassengers = useMemo(() => {
    const pickupByUser = new Map();
    for (const stop of pickupPlan?.stops || []) {
      for (const pax of stop.passengers || []) {
        pickupByUser.set(Number(pax.user_id), { stop, pax });
      }
    }
    return passengers
      .map((p) => {
        const entry = pickupByUser.get(Number(p.id)) || null;
        return { passenger: p, entry };
      })
      .sort((a, b) => {
        const idxA = a.entry?.stop?.index ?? Number.MAX_SAFE_INTEGER;
        const idxB = b.entry?.stop?.index ?? Number.MAX_SAFE_INTEGER;
        return idxA - idxB;
      });
  }, [passengers, pickupPlan]);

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
  const humanDate = formatTripDateShort(trip.date, dateLocale, t);
  const scheduleLabel = trip.time ? `${humanDate}, ${trip.time}` : humanDate;

  const partner = trip.user || {};
  const partnerName = isDriver
    ? (passengers.length > 0 ? t('trip.passengers_many', { count: passengers.length }) : t('trip.waiting_passengers_short'))
    : (partner.name || t('matches.driver'));
  const partnerPhoto = partner.photo || null;
  const partnerRating = formatUserRating(partner.trust_rating, partner.reviews_count);
  const partnerVerified = partner.is_verified || false;
  const carModel = trip.driverCarModel;
  const carPlate = trip.driverCarPlate;
  const carColor = trip.driverCarColor;

  const statusTone = isTerminal
    ? 'is-terminal'
    : isScheduled
      ? 'is-scheduled'
      : tripStarted
        ? 'is-active'
        : 'is-waiting';
  const statusLabel = isTerminal
    ? (isCompleted ? t('trip.status_completed') : t('trip.status_cancelled'))
    : isScheduled
      ? t('trip.status_scheduled')
      : tripStarted
        ? t('trip.status_in_progress')
        : t('trip.status_waiting_start');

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

  const handleConfirmCancel = async () => {
    setCancelling(true);
    setCancelError('');
    try {
      await api.updateTripStatus(trip.id, isDriver ? 'cancelled' : 'passenger_cancelled');
      setShowCancelModal(false);
      if (onCancelled) onCancelled();
      else onFinish();
    } catch (e) {
      setCancelError(e?.message || t('common.error'));
    } finally {
      setCancelling(false);
    }
  };

  const handleFinishAction = async () => {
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
  };

  const showBottomCta = !isTerminal && !isScheduled && mobileTab !== 'chat';
  const showStartCta = isDriver && passengersLoaded && !tripStarted && passengers.length > 0;
  const finishDisabled = isDriver ? !passengersLoaded : (!tripStarted && trip.status !== 'completed');

  return (
    <div className={`trip screen-content${showBottomCta ? ' has-bottom-cta' : ''}${mobileTab === 'chat' ? ' is-chat-tab' : ''}`}>
      {showAcceptedCard && !isDriver && (
        <TripAcceptedCard
          trip={trip}
          onDismiss={() => setShowAcceptedCard(false)}
        />
      )}

      {/* Компактная непрозрачная sticky-шапка */}
      <div className="trip-sticky-bar">
        {typeof onBack === 'function' && (
          <button
            type="button"
            className="trip-icon-btn"
            onClick={onBack}
            aria-label={t('trip.back_to_trips')}
            title={t('trip.back_to_trips')}
          >
            <ArrowLeft size={18} aria-hidden="true" />
          </button>
        )}
        <div className="trip-sticky-main">
          <h2 className="trip-route-title">
            <span>{fromLocation}</span>
            <ArrowRight size={13} aria-hidden="true" />
            <span>{toLocation}</span>
          </h2>
          <div className="trip-sticky-meta">
            <span className="trip-kicker">{scheduleLabel}</span>
            <span className={`trip-status-pill ${statusTone}`}>
              {isScheduled && <Calendar size={10} aria-hidden="true" />}
              {!isTerminal && !isScheduled && <span className="trip-status-dot" aria-hidden="true" />}
              <span>{statusLabel}</span>
            </span>
          </div>
        </div>
        <div className="trip-sticky-actions">
          {!isScheduled && !isTerminal && (
            <button
              type="button"
              className="trip-safety-btn"
              onClick={() => setShowSafetySheet(true)}
              title={t('trip.panic_title')}
              aria-label={t('trip.panic_aria')}
            >
              <ShieldAlert size={18} aria-hidden="true" />
            </button>
          )}
          <div className="trip-menu-wrap" ref={menuWrapRef}>
            <button
              type="button"
              className="trip-icon-btn"
              onClick={() => setShowMenu((prev) => !prev)}
              aria-label={t('trip.menu_aria')}
              aria-haspopup="menu"
              aria-expanded={showMenu}
            >
              <MoreVertical size={18} aria-hidden="true" />
            </button>
            {showMenu && (
              <div className="trip-menu-popover" role="menu">
                {isDriver && pickupPlan?.stops?.length > 0 && (
                  <button
                    type="button"
                    role="menuitem"
                    className="trip-menu-item"
                    disabled={pickupSent}
                    onClick={handleSharePickupInChat}
                  >
                    <Send size={15} aria-hidden="true" />
                    <span>{pickupSent ? t('trip.pickup_sent') : t('trip.pickup_send_chat')}</span>
                  </button>
                )}
                {canOpenInquiries && !isTerminal && (
                  <button
                    type="button"
                    role="menuitem"
                    className="trip-menu-item"
                    onClick={() => { setShowMenu(false); setShowInquiries(true); }}
                  >
                    <HelpCircle size={15} aria-hidden="true" />
                    <span>{t('inquiry.open_owner_btn')}</span>
                    {tripInquiryUnread?.count > 0 && (
                      <span className="trip-menu-badge">{tripInquiryUnread.count}</span>
                    )}
                  </button>
                )}
                {!isDriver && (
                  <button
                    type="button"
                    role="menuitem"
                    className="trip-menu-item"
                    onClick={() => {
                      setShowMenu(false);
                      setReportTarget({ id: trip.user_id || trip.userId || partner.id, name: partnerName });
                    }}
                  >
                    <Flag size={15} aria-hidden="true" />
                    <span>{t('trip.report_btn')}</span>
                  </button>
                )}
                {!isTerminal && (
                  <button
                    type="button"
                    role="menuitem"
                    className="trip-menu-item is-danger"
                    onClick={() => {
                      setShowMenu(false);
                      setCancelError('');
                      setShowCancelModal(true);
                    }}
                  >
                    <XCircle size={15} aria-hidden="true" />
                    <span>{isDriver ? t('trip.cancel_trip_driver') : t('trip.cancel_trip')}</span>
                  </button>
                )}
              </div>
            )}
          </div>
        </div>
      </div>

      {/* Мобильный переключатель Поездка | Чат */}
      <div className="trip-tabs" role="tablist" aria-label={t('trip.title')}>
        <button
          type="button"
          role="tab"
          aria-selected={mobileTab === 'trip'}
          className={`trip-tab-btn${mobileTab === 'trip' ? ' is-active' : ''}`}
          onClick={() => switchMobileTab('trip')}
        >
          <span>{t('trip.tab_trip')}</span>
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={mobileTab === 'chat'}
          className={`trip-tab-btn${mobileTab === 'chat' ? ' is-active' : ''}`}
          onClick={() => switchMobileTab('chat')}
        >
          <MessageCircle size={15} aria-hidden="true" />
          <span>{t('trip.tab_chat')}</span>
          {chatUnread > 0 && (
            <span className="trip-tab-badge" aria-label={`${chatUnread}`}>{chatUnread}</span>
          )}
        </button>
      </div>

      {isScheduled && (
        <div className="trip-scheduled-note">
          <Calendar size={15} aria-hidden="true" />
          <span>{t('trip.scheduled_banner_sub', { date: humanDate, time: trip.time })}</span>
        </div>
      )}

      <div className="trip-layout">
        {/* Колонка поездки: карта, быстрые действия, участники, оплата */}
        <div className={`trip-col-trip${mobileTab === 'chat' ? ' is-tab-hidden' : ''}`}>
          {/* Компактная карта маршрута без дублирующей легенды */}
          <div className="trip-map-card">
            {showMap && (
              <div className="trip-map-frame">
                <Suspense fallback={<div className="trip-map-loading">{t('map.loading')}</div>}>
                  <RealMap
                    from={mapFrom}
                    to={mapTo}
                    fromCoords={mapFromCoords}
                    toCoords={mapToCoords}
                    liveMarkers={companionLocations}
                    pickupStops={pickupPlan?.stops || []}
                    selectedPassengerId={selectedPassengerId}
                    onSelectPassenger={setSelectedPassengerId}
                    showLegend={false}
                    fitPaddingTopLeft={TRIP_FIT_TOP_LEFT}
                    fitPaddingBottomRight={TRIP_FIT_BOTTOM_RIGHT}
                    height="220px"
                  />
                </Suspense>
              </div>
            )}

            {/* Единый компактный ряд быстрых действий */}
            <div className="trip-quick-row">
              {isDriver && !isTerminal && !isScheduled && (
                <button
                  type="button"
                  className={`trip-chip-btn${goingNotified ? ' is-done' : ''}`}
                  disabled={goingNotified || passengers.length === 0}
                  onClick={sendGoingMessage}
                >
                  <Zap size={14} aria-hidden="true" />
                  <span>{goingNotified ? t('trip.going_short_done') : t('trip.going_short')}</span>
                </button>
              )}
              {!isTerminal && (
                <button
                  type="button"
                  className={`trip-chip-btn${shareLocation ? ' is-on' : ''}`}
                  onClick={() => setShareLocation((prev) => !prev)}
                  aria-pressed={shareLocation}
                >
                  <Navigation size={14} aria-hidden="true" />
                  <span>{shareLocation ? t('trip.geo_short_on') : t('trip.geo_short')}</span>
                </button>
              )}
              <button
                type="button"
                className={`trip-chip-btn trip-chip-icon-only${showMap ? ' is-map-open' : ''}`}
                onClick={() => setShowMap((prev) => !prev)}
                aria-expanded={showMap}
                aria-label={showMap ? t('trip.map_toggle_hide_short') : t('trip.map_toggle_show_short')}
                title={showMap ? t('trip.map_toggle_hide_short') : t('trip.map_toggle_show_short')}
              >
                <MapIcon size={16} aria-hidden="true" />
              </button>
            </div>

            {liveLocations.length > 0 && (
              <p className="trip-live-count">{t('trip.live_active_count', { count: liveLocations.length })}</p>
            )}
            {goingError && <p className="trip-inline-error" role="alert">{goingError}</p>}
            {locationError && <p className="trip-inline-error" role="alert">{locationError}</p>}
            {pickupShareError && <p className="trip-inline-error" role="alert">{pickupShareError}</p>}
          </div>

          {/* Водитель: единый список попутчиков с их остановками #1, #2, #3 */}
          {isDriver ? (
            <div className="trip-card">
              <div className="trip-section-head">
                <span className="trip-section-title">
                  <Users size={15} aria-hidden="true" />
                  <span>{t('trip.passengers_count', { count: passengers.length, seats })}</span>
                </span>
                <div className="seats-dots" aria-hidden="true">
                  {Array.from({ length: seats }).map((_, i) => (
                    <div key={i} className={`seat-dot ${i < passengers.length ? 'taken' : 'free'}`} />
                  ))}
                </div>
              </div>

              {passengers.length === 0 ? (
                !isTerminal && (
                  <p className="trip-empty-note">{t('trip.waiting_passengers')}</p>
                )
              ) : (
                <div className="trip-unified-list">
                  {orderedDriverPassengers.map(({ passenger: p, entry }) => {
                    const uid = Number(p.id);
                    const stop = entry?.stop;
                    const pax = entry?.pax;
                    const color = pickupColorMap.get(uid) || '#0d625a';
                    const isSelected = selectedPassengerId === uid;
                    const rating = formatUserRating(p.trust_rating, p.reviews_count);
                    const walkM = pax?.walk_distance_m ?? 0;
                    const walkMin = estimateWalkMinutes(walkM);
                    const isFar = walkM >= 500;
                    const dropLabel = pax?.dropoff_label;
                    const dropWalkM = pax?.dropoff_walk_m ?? 0;
                    const dropSummary = dropWalkM >= 50 && dropLabel
                      ? t('trip.pickup_dropoff_stop', { place: dropLabel, meters: dropWalkM })
                      : (dropLabel && dropLabel !== mapTo ? dropLabel : t('trip.to_destination'));

                    return (
                      <div
                        key={uid}
                        className={`trip-pax-card${isSelected ? ' is-selected' : ''}`}
                      >
                        <div className="trip-pax-top">
                          <div className="trip-pax-avatar-wrap">
                            <UserAvatar
                              photo={p.photo}
                              name={p.name}
                              size={38}
                              className="trip-pax-avatar"
                            />
                            {stop && (
                              <span
                                className="trip-pax-pin-badge"
                                style={{ background: color }}
                                aria-label={`#${stop.index}`}
                              >
                                #{stop.index}
                              </span>
                            )}
                          </div>
                          <div className="trip-pax-identity">
                            <div className="trip-pax-name-row">
                              <span className="trip-pax-name">{p.name}</span>
                              {p.is_verified && <ShieldCheck size={13} color="var(--primary)" aria-hidden="true" />}
                            </div>
                            <div className="trip-pax-rating-row">
                              <Star size={11} fill="var(--warning)" color="var(--warning)" aria-hidden="true" />
                              <span>{rating || t('rating.new')}</span>
                              {pax?.on_route && (
                                <span className="trip-pickup-badge is-good">{t('trip.pickup_on_route')}</span>
                              )}
                              {isFar && (
                                <span className="trip-pickup-badge is-far">{t('trip.pickup_far_badge')}</span>
                              )}
                            </div>
                          </div>
                          <div className="trip-pax-actions">
                            <button
                              type="button"
                              className="trip-pax-icon-btn"
                              onClick={() => handleMentionPassenger(p.name)}
                              aria-label={t('trip.message_mention_aria', { name: p.name })}
                              title={t('trip.message_mention_aria', { name: p.name })}
                            >
                              <MessageCircle size={15} aria-hidden="true" />
                            </button>
                            <button
                              type="button"
                              className="trip-pax-icon-btn is-muted"
                              onClick={() => setReportTarget({ id: uid, name: p.name })}
                              aria-label={t('trip.report_btn')}
                              title={t('trip.report_btn')}
                            >
                              <Flag size={14} aria-hidden="true" />
                            </button>
                          </div>
                        </div>

                        {stop && (
                          <button
                            type="button"
                            className="trip-pax-route-btn"
                            onClick={() => handleSelectPassengerOnMap(uid)}
                            aria-pressed={isSelected}
                          >
                            <MapPin size={13} aria-hidden="true" />
                            <span className="trip-pax-route-text">
                              <strong>#{stop.index} {stop.label}</strong>
                              <span className="trip-pax-route-sep">→</span>
                              <span>{dropSummary}</span>
                            </span>
                            <span className="trip-pax-walk-pill">
                              {walkMin > 0
                                ? t('trip.walk_distance_eta', { meters: walkM, minutes: walkMin })
                                : t('trip.walk_distance_short', { meters: walkM })}
                            </span>
                          </button>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          ) : (
            /* Пассажир: карточка водителя + единый свой план посадки/высадки */
            <div className="trip-card">
              <div className="partner-card">
                <div className="partner-avatar-wrap">
                  <UserAvatar
                    photo={partnerPhoto}
                    name={partnerName}
                    size={44}
                    className="partner-avatar"
                  />
                  {partnerVerified && (
                    <span className="partner-verified-dot" aria-hidden="true">
                      <ShieldCheck size={9} color="var(--on-primary)" />
                    </span>
                  )}
                </div>
                <div className="partner-body">
                  <div className="partner-name-row">
                    <span className="partner-name">{partnerName}</span>
                    <span className="partner-rating">
                      <Star size={11} fill="var(--warning)" color="var(--warning)" aria-hidden="true" />
                      <span>{partnerRating || t('rating.new')}</span>
                    </span>
                  </div>
                  {carModel && (
                    <div className="partner-car-row">
                      <span className="partner-car-chip">
                        <Car size={11} aria-hidden="true" />
                        <span>{carModel}{carColor ? ` · ${carColor}` : ''}</span>
                      </span>
                      {carPlate && (
                        <span className="partner-plate-chip">{String(carPlate).toUpperCase()}</span>
                      )}
                    </div>
                  )}
                </div>
              </div>

              <TripPickupPlanSection
                pickupPlan={pickupPlan}
                myPickupEntry={myPickupEntry}
                currentUserId={currentUser?.id}
                pickupColorMap={pickupColorMap}
                selectedPassengerId={selectedPassengerId}
                onSelectPassengerOnMap={handleSelectPassengerOnMap}
                driverDestination={mapTo}
              />
            </div>
          )}

          {/* Оплата / компенсация расходов (только пассажир) */}
          <TripPaymentCard trip={trip} isDriver={isDriver} currentUserId={currentUser?.id} />
        </div>

        {/* Колонка чата — остаётся смонтированной на мобильном для живых уведомлений */}
        <div
          className={`trip-col-chat${mobileTab !== 'chat' ? ' is-tab-hidden' : ''}`}
          id="trip-chat"
        >
          <div className="trip-chat-header">
            <h3 className="trip-chat-title">
              <MessageCircle size={15} aria-hidden="true" />
              <span>
                {isDriver && passengers.length > 1
                  ? t('trip.group_chat', { count: passengers.length })
                  : t('trip.chat')}
              </span>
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
          <Chat
            tripId={chatRoomId}
            currentUser={currentUser}
            partnerName={partnerName}
            onNewMessage={handleChatMessageReceived}
            draftText={chatDraft}
            onDraftApplied={handleDraftApplied}
          />
        </div>
      </div>

      {/* Одна фиксированная главная кнопка этапа */}
      {showBottomCta && (
        <div className="trip-bottom-cta">
          {showStartCta ? (
            <>
              <button
                type="button"
                className="primary-btn trip-primary-action"
                onClick={handleStartTrip}
                disabled={startingTrip}
                aria-busy={startingTrip}
              >
                <Zap size={16} aria-hidden="true" />
                <span>{startingTrip ? t('trip.starting_trip') : t('trip.start_trip')}</span>
              </button>
              {startError && <p className="trip-inline-error" role="alert">{startError}</p>}
            </>
          ) : (
            <>
              <button
                type="button"
                className="primary-btn finish-btn trip-primary-action"
                disabled={finishDisabled}
                onClick={handleFinishAction}
              >
                <CheckCircle2 size={17} aria-hidden="true" />
                <span>
                  {!passengersLoaded && isDriver
                    ? t('loading')
                    : (isDriver ? t('trip.finish_driver') : t('trip.finish_passenger'))}
                </span>
              </button>
              {!isDriver && !tripStarted && trip.status !== 'completed' && (
                <p className="trip-bottom-hint">{t('trip.waiting_driver_start')}</p>
              )}
            </>
          )}
        </div>
      )}

      {/* Окно подтверждения отмены (с политикой <30 мин) */}
      {showCancelModal && (
        <div
          className="trip-dialog-backdrop"
          onClick={closeCancelModal}
        >
          <div
            ref={cancelDialogRef}
            className="trip-dialog-sheet"
            role="dialog"
            aria-modal="true"
            aria-label={t('trip.cancel_dialog_title')}
            onClick={(e) => e.stopPropagation()}
          >
            <h3 className="trip-dialog-title">{t('trip.cancel_dialog_title')}</h3>
            <p className="trip-dialog-desc">{t('trip.cancel_policy_hint')}</p>
            {cancelError && (
              <p className="trip-inline-error" role="alert">{cancelError}</p>
            )}
            <div className="trip-dialog-actions">
              <button
                type="button"
                className="secondary-btn"
                onClick={closeCancelModal}
                disabled={cancelling}
              >
                {t('trip.cancel_dialog_keep')}
              </button>
              <button
                type="button"
                className="trip-cancel-confirm-btn"
                onClick={handleConfirmCancel}
                disabled={cancelling}
                aria-busy={cancelling}
              >
                {cancelling ? t('trip.cancelling') : t('trip.cancel_dialog_confirm')}
              </button>
            </div>
          </div>
        </div>
      )}

      {showInquiries && (
        <TripInquiryModal
          trip={trip}
          currentUserId={currentUser?.id ?? null}
          unreadByAsker={tripInquiryUnread?.senders || null}
          onMarkRead={onMarkInquiryRead}
          onClose={closeInquiries}
        />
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
