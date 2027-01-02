import { useEffect, useRef, useState } from 'react';
import i18n from '../i18n';
import { api } from '../utils/api';
import { localDateStr } from '../utils/date';
import { saveTrip } from '../utils/tripStorage';

export default function useTripActions({
  activeTrip,
  viewedTrip = null,
  clearViewedTrip = null,
  currentUser,
  incomingRequest,
  orphanedTrip,
  setActiveTrip,
  setActiveTab,
  setCurrentUser,
  setMatches,
  setMyTripId,
  setOrphanedTrip,
  setSearchCriteria,
  setShowReview,
  setUnreadCount,
  dismissIncomingRequest,
  decrementPendingRequestCount,
  showNotification,
}) {
  const reviewCloseTimerRef = useRef(null);
  const activeTripRef = useRef(activeTrip);
  activeTripRef.current = activeTrip;
  const [reviewPartner, setReviewPartner] = useState(null);
  const [reviewQueue, setReviewQueue] = useState([]);
  const storageOwnerId = (trip = null) => (
    currentUser?.id ?? trip?.storageUserId ?? null
  );

  useEffect(() => () => {
    clearTimeout(reviewCloseTimerRef.current);
  }, []);
  const handleConnect = async (trip) => {
    const todayStr = localDateStr();
    const tripDate = trip.date && trip.date !== 'Сегодня' ? trip.date : todayStr;
    const isScheduled = tripDate > todayStr;
    // Статус поездки меняет только бэкенд: matched — когда заняты все места,
    // scheduled — для будущей даты. Иначе 3-местная машина закрывалась бы
    // после первого же пассажира.
    setActiveTrip({
      ...trip,
      participants: 2,
      date: tripDate,
      isScheduled,
      storageUserId: storageOwnerId(trip),
    });
    setActiveTab('trip', trip.id);
    setUnreadCount(0);
    const companion = trip.user?.name || i18n.t('hooks.companion_fallback');
    const msg = isScheduled
      ? i18n.t('hooks.trip_scheduled_with', { name: companion })
      : i18n.t('hooks.riding_with', { name: companion });
    showNotification(isScheduled ? i18n.t('hooks.scheduled_title') : i18n.t('hooks.matched_title'), msg);
  };

  // При acceptе пассажир тоже получает данные машины водителя через requestInfo
  const handleConnectPassenger = async (trip) => {
    const { requestInfo } = trip;
    const todayStr = localDateStr();
    const tripDate = trip.date && trip.date !== 'Сегодня' ? trip.date : todayStr;
    const isScheduled = tripDate > todayStr;
    // Пассажир не имеет права менять статус поездки водителя — это делает
    // бэкенд атомарно при accept. Здесь только открываем экран поездки.
    setMatches([]);
    setSearchCriteria(null);
    setMyTripId(null);
    setActiveTrip({
      ...trip,
      participants: 2,
      date: tripDate,
      isScheduled,
      storageUserId: storageOwnerId(trip),
      driverCarModel: requestInfo?.driver_car_model,
      driverCarPlate: requestInfo?.driver_car_plate,
      driverCarColor: requestInfo?.driver_car_color,
      driverName: requestInfo?.driver_name,
      driverPhoto: requestInfo?.driver_photo,
    });
    setActiveTab('trip', trip.id);
    setUnreadCount(0);
    const companion = trip.user?.name || i18n.t('hooks.companion_fallback');
    const msg = isScheduled
      ? i18n.t('hooks.trip_scheduled_driver')
      : i18n.t('hooks.riding_with', { name: companion });
    showNotification(isScheduled ? i18n.t('hooks.scheduled_title') : i18n.t('hooks.matched_title'), msg);
  };

  const handleAcceptRequest = async (requestId, tripId, requesterId) => {
    const acceptedReq = incomingRequest; // сохраняем до сброса
    try {
      await api.respondToRequest(requestId, 'accept');
    } catch (e) {
      if (Number(e?.status) === 400 || Number(e?.status) === 404) {
        dismissIncomingRequest(requestId);
        decrementPendingRequestCount();
      }
      showNotification(i18n.t('common.error'), e.message);
      return;
    }

    dismissIncomingRequest(requestId);
    decrementPendingRequestCount();

    // Если водитель уже в поездке — просто приняли запрос, polling обновит список
    if (activeTripRef.current) {
      showNotification(
        i18n.t('hooks.passenger_accepted'),
        i18n.t('hooks.passenger_riding', { name: acceptedReq?.requester_name || i18n.t('hooks.companion_fallback') }),
      );
      return;
    }

    // Первый пассажир — очищаем активный поиск и переходим в экран поездки
    setMatches([]);
    setSearchCriteria(null);
    setMyTripId(null);
    const tripForDriver = {
      id: tripId,         // ID поездки водителя = комната чата для всех
      user_id: currentUser?.id ?? null,
      from: acceptedReq?.origin,
      to: acceptedReq?.destination,
      time: acceptedReq?.time,
      date: acceptedReq?.date,
      isDriver: true,
      seats: acceptedReq?.seats || 3,
      user: {
        id: requesterId,
        name: acceptedReq?.requester_name,
        photo: acceptedReq?.requester_photo,
        trust_rating: acceptedReq?.requester_rating ?? null,
      },
    };
    await handleConnect(tripForDriver);
  };

  const handleDeclineRequest = async (requestId) => {
    try {
      await api.respondToRequest(requestId, 'decline');
    } catch (e) {
      if (Number(e?.status) === 400 || Number(e?.status) === 404) {
        dismissIncomingRequest(requestId);
        decrementPendingRequestCount();
      }
      showNotification(i18n.t('common.error'), e.message);
      return;
    }
    dismissIncomingRequest(requestId);
    decrementPendingRequestCount();
  };

  const targetTrip = viewedTrip || activeTrip;
  const isSeparateViewedTrip = Boolean(viewedTrip && viewedTrip.id !== activeTrip?.id);

  const clearCompletedTripState = () => {
    setReviewQueue([]);
    if (isSeparateViewedTrip) {
      clearViewedTrip?.();
      setActiveTab('trip');
      return;
    }
    clearViewedTrip?.();
    setActiveTrip(null);
    setMatches([]);
    setSearchCriteria(null);
    setMyTripId(null);
    setActiveTab('home');
  };

  const handleFinishTrip = async ({ alreadyCompleted = false, partner = null, partners = null } = {}) => {
    const isDriver = Boolean(
      targetTrip?.isDriver
      ?? (targetTrip?.role === 'driver' && (!currentUser?.id || targetTrip?.user_id === currentUser?.id || targetTrip?.userId === currentUser?.id)),
    );
    // Завершаем поездку сразу по нажатию «Завершить», не дожидаясь отзыва:
    // закрытый или упавший модал не должен оставлять поездку активной.
    if (!alreadyCompleted && targetTrip?.id) {
      try {
        await api.updateTripStatus(targetTrip.id, 'completed');
      } catch (e) {
        // Passenger request can already be completed by the driver (403/404);
        // drivers must see real errors instead of silently hiding the trip.
        const ignorablePassengerFinish = !isDriver && [403, 404].includes(Number(e?.status));
        if (!ignorablePassengerFinish) {
          showNotification(i18n.t('common.error'), e.message);
          return false;
        }
      }
    }
    // Remove persisted trip immediately once completed on the server so an
    // app restart during the review prompt never re-opens a finished trip.
    if (!isSeparateViewedTrip) {
      saveTrip(null);
    }

    // A driver can rate every passenger of the finished trip one by one.
    const explicitPartners = Array.isArray(partners)
      ? partners.filter((item) => item?.id && item.id !== currentUser?.id)
      : [];
    const fallbackPartner = partner?.id && partner.id !== currentUser?.id
      ? partner
      : (targetTrip?.user?.id && targetTrip.user.id !== currentUser?.id ? targetTrip.user : null);
    const candidatePartner = explicitPartners[0] ?? fallbackPartner;

    if (!candidatePartner) {
      setReviewQueue([]);
      setReviewPartner(null);
      clearCompletedTripState();
      showNotification(i18n.t('hooks.trip_completed'), i18n.t('hooks.until_next_time'));
      return;
    }

    setReviewQueue(explicitPartners.length > 0 ? explicitPartners.slice(1) : []);
    setReviewPartner(candidatePartner);
    setShowReview(true);
  };

  const handleReviewSubmit = async (rating, text) => {
    const targetUserId =
      reviewPartner?.id
      || (targetTrip?.user?.id && targetTrip.user.id !== currentUser?.id ? targetTrip.user.id : null);
    if (targetUserId && currentUser && targetTrip?.id) {
      // Поездка уже завершена в handleFinishTrip; бэкенд разрешает отзыв
      // только по завершённой заявке.
      try {
        await api.submitReview(targetUserId, rating, text, targetTrip.id);
      } catch (e) {
        showNotification(i18n.t('common.error'), e.message);
        return false;
      }
      try {
        // Обновляем профиль, чтобы новый рейтинг отобразился сразу
        const refreshed = await api.getCurrentUser();
        if (refreshed) setCurrentUser(refreshed);
      } catch (_) {}
      if (reviewQueue.length > 0) {
        const [nextPartner, ...rest] = reviewQueue;
        setReviewQueue(rest);
        setReviewPartner(nextPartner);
        return true;
      }
    }
    // Закрываем через 1.5 сек после успешной отправки
    clearTimeout(reviewCloseTimerRef.current);
    reviewCloseTimerRef.current = setTimeout(() => {
      setShowReview(false);
      setReviewPartner(null);
      clearCompletedTripState();
    }, 1500);
    return true;
  };

  const handleReviewSkip = () => {
    clearTimeout(reviewCloseTimerRef.current);
    setShowReview(false);
    setReviewPartner(null);
    clearCompletedTripState();
    showNotification(i18n.t('hooks.trip_completed'), i18n.t('hooks.until_next_time'));
  };

  const handleTripCancelled = () => {
    clearTimeout(reviewCloseTimerRef.current);
    setReviewPartner(null);
    clearCompletedTripState();
    showNotification(i18n.t('hooks.trip_cancelled'), i18n.t('hooks.find_new_companion'));
  };

  /** Возобновить поиск или перейти в подтверждённую поездку */
  const handleResumeOrphan = () => {
    if (!orphanedTrip) return;
    const isConfirmedRide = Boolean(
      orphanedTrip.driver_id != null
      || orphanedTrip.status === 'matched'
      || orphanedTrip.status === 'in_progress'
    );
    if (isConfirmedRide) {
      const hydrated = {
        ...orphanedTrip,
        id: orphanedTrip.trip_id,
        isDriver: orphanedTrip.role === 'driver' || orphanedTrip.is_driver === true,
        storageUserId: storageOwnerId(orphanedTrip),
      };
      setActiveTrip(hydrated);
      setOrphanedTrip(null);
      setActiveTab('trip', orphanedTrip.trip_id);
      return;
    }
    setMyTripId(orphanedTrip.trip_id);
    setSearchCriteria({
      role: orphanedTrip.role,
      from: orphanedTrip.origin,
      to: orphanedTrip.destination,
      time: orphanedTrip.time,
      date: orphanedTrip.date,
    });
    setOrphanedTrip(null);
    setActiveTab('matches');
  };

  /** Отменить оставшуюся поездку, скрыть баннер */
  const handleDiscardOrphan = async () => {
    if (!orphanedTrip) return;
    try {
      const isDriver = orphanedTrip.role === 'driver'
        || orphanedTrip.my_role === 'driver'
        || orphanedTrip.is_driver === true;
      // For an accepted passenger, /users/me/active-trip returns the driver's
      // trip id. Cancelling that participation is a status change, not a delete.
      const isAcceptedPassenger = orphanedTrip.role === 'passenger'
        && orphanedTrip.driver_id != null;
      if (isDriver) {
        await api.updateTripStatus(orphanedTrip.trip_id, 'cancelled');
      } else if (isAcceptedPassenger) {
        await api.updateTripStatus(orphanedTrip.trip_id, 'passenger_cancelled');
      } else {
        await api.cancelTrip(orphanedTrip.trip_id);
      }
      setOrphanedTrip(null);
    } catch (e) {
      showNotification(i18n.t('common.error'), e.message);
    }
  };

  return {
    reviewPartner,
    handleConnect,
    handleConnectPassenger,
    handleAcceptRequest,
    handleDeclineRequest,
    handleFinishTrip,
    handleReviewSubmit,
    handleReviewSkip,
    handleTripCancelled,
    handleResumeOrphan,
    handleDiscardOrphan,
  };
}
