import React, { useEffect, useState, useRef, useMemo } from 'react';
import { Star, CheckCircle, Clock, Car, Send, Loader, Calendar, Navigation, X, CheckCircle2, Users, MessageCircle, Share2 } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import PublicProfileModal from '../components/PublicProfileModal';
import TripInquiryModal from '../components/TripInquiryModal';
import SkeletonCard from '../components/SkeletonCard';
import StatePanel from '../components/StatePanel';
import UserAvatar from '../components/UserAvatar';
import { api, API_URL } from '../utils/api';
import { attachHasMore, defaultSeats, MATCH_PAGE_SIZE, readHasMore } from '../utils/api/trips';
import { formatBishkekDate, localDateStr } from '../utils/date';
import { mapMatchTrip } from '../utils/mapMatchTrip';
import { formatUserRating } from '../utils/rating';
import { copyToClipboardSafely } from '../utils/platform';
import {
  loadMatchRequestIds,
  saveMatchRequestIds,
} from '../utils/matchRequestStorage';


// Вспомогательные функции API для запросов
const requestApi = {
  sendRequest: async (tripId, requesterTripId, driverId) => {
    return api.sendTripRequest(tripId, requesterTripId, driverId);
  },
  checkStatuses: async (tripIds) => {
    return api.checkRequestsStatuses(tripIds);
  },
  checkStatus: async (tripId) => {
    return api.checkRequestStatus(tripId);
  }
};

const formatChipLabel = (d, t, language) => {
  if (!d) return t('common.no_date');
  const today = localDateStr();
  const tomorrow = localDateStr(1);
  if (d === today) return t('common.today');
  if (d === tomorrow) return t('common.tomorrow');
  const locale = language === 'ky' ? 'ky-KG' : 'ru-RU';
  return formatBishkekDate(d, locale, { day: 'numeric', month: 'short' });
};

const coordsFromCriteria = (criteria) => (
  criteria.origin_lat != null
  || criteria.origin_lng != null
  || criteria.dest_lat != null
  || criteria.dest_lng != null
) ? {
  origin_lat: criteria.origin_lat,
  origin_lng: criteria.origin_lng,
  dest_lat: criteria.dest_lat,
  dest_lng: criteria.dest_lng,
} : null;

const REQUEST_STATUS_RANK = {
  sending: 0,
  pending: 1,
  declined: 2,
  accepted: 3,
};

const MAX_MATCH_WINDOW = 500;

const resolveHasNextPage = (rawList, mappedList, offset) => {
  const hasMore = readHasMore(rawList);
  return hasMore !== null
    ? hasMore
    : (mappedList.length >= MATCH_PAGE_SIZE && offset + MATCH_PAGE_SIZE < MAX_MATCH_WINDOW);
};

const matchPageArgs = (currentUser, searchCriteria, myTripId, offset) => [
  currentUser.id,
  searchCriteria.role,
  searchCriteria.from,
  searchCriteria.to,
  searchCriteria.time,
  searchCriteria.seats || defaultSeats(searchCriteria.role),
  searchCriteria.date || null,
  coordsFromCriteria(searchCriteria),
  myTripId,
  { limit: MATCH_PAGE_SIZE, offset },
];

export default function Matches({
  matches = [],
  setMatches,
  onConnect,
  onCancel,
  isLoading = false,
  searchCriteria,
  currentUser,
  myTripId,
  activeTrip,
  inquiryUnread = null,
  onMarkInquiryRead = null,
  onInquiryEvent = null,
  onGoToActiveTrip,
  onSaveAndWait = null,
  onOpenFeed = null,
}) {
  const { t, i18n } = useTranslation();
  const [requestStatus, setRequestStatus] = useState({}); // { [tripId]: 'pending'|'accepted'|'declined' }
  const [requestError, setRequestError] = useState('');
  const [shareCopied, setShareCopied] = useState(false);
  const [profileTrip, setProfileTrip] = useState(null);
  const [inquiryTrip, setInquiryTrip] = useState(null);
  const [inquiryTarget, setInquiryTarget] = useState(null);
  const connectedRef = useRef(false); // защита от повторного вызова onConnect
  const requestedTripIdsRef = useRef(new Set());
  const pageRequestRef = useRef(0);
  const pageOffsetRef = useRef(0);
  const [activeDateFilter, setActiveDateFilter] = useState(searchCriteria?.date || null);
  const [pageOffset, setPageOffset] = useState(0);
  const [hasNextPage, setHasNextPage] = useState(false);
  const [isPageLoading, setIsPageLoading] = useState(false);
  const [pageError, setPageError] = useState('');

  // Refs, чтобы SSE-эффект не пересоздавался при каждом обновлении списка матчей.
  const matchesRef = useRef(matches);
  const searchCriteriaRef = useRef(searchCriteria);
  const currentUserRef = useRef(currentUser);
  const tRef = useRef(t);
  const mountedRef = useRef(true);
  const isPageLoadingRef = useRef(isPageLoading);
  const onConnectRef = useRef(onConnect);
  const onInquiryEventRef = useRef(onInquiryEvent);
  useEffect(() => { matchesRef.current = matches; }, [matches]);
  useEffect(() => { searchCriteriaRef.current = searchCriteria; }, [searchCriteria]);
  useEffect(() => { currentUserRef.current = currentUser; }, [currentUser]);
  useEffect(() => { tRef.current = t; }, [t]);
  useEffect(() => { isPageLoadingRef.current = isPageLoading; }, [isPageLoading]);
  useEffect(() => { onConnectRef.current = onConnect; }, [onConnect]);
  useEffect(() => { onInquiryEventRef.current = onInquiryEvent; }, [onInquiryEvent]);
  useEffect(() => () => { mountedRef.current = false; }, []);

  const applyRequestStatus = React.useCallback((tripId, status) => {
    if (tripId == null) return;
    setRequestStatus(prev => {
      if (status == null) {
        if (prev[tripId] !== 'sending') return prev;
        const next = { ...prev };
        delete next[tripId];
        return next;
      }
      const currentRank = REQUEST_STATUS_RANK[prev[tripId]] ?? -1;
      const nextRank = REQUEST_STATUS_RANK[status] ?? -1;
      if (currentRank > nextRank) return prev;
      return { ...prev, [tripId]: status };
    });
  }, []);

  // Восстанавливаем заявки после перезагрузки и не смешиваем разные поездки.
  useEffect(() => {
    requestedTripIdsRef.current = new Set(
      loadMatchRequestIds(currentUser?.id, myTripId),
    );
    setRequestStatus({});
  }, [currentUser?.id, myTripId]);

  // Синхронизируем фильтр при смене критериев поиска
  useEffect(() => {
    setActiveDateFilter(searchCriteria?.date || null);
  }, [searchCriteria?.date]);

  useEffect(() => {
    pageRequestRef.current += 1;
    pageOffsetRef.current = 0;
    setPageOffset(0);
    setHasNextPage(false);
    setIsPageLoading(false);
    setPageError('');
  }, [searchCriteria]);

  useEffect(() => {
    if (pageOffset === 0) {
      setHasNextPage(resolveHasNextPage(matches, matches, 0));
    }
  }, [matches, pageOffset]);

  // Уникальные даты из матчей для чипсов
  const uniqueDates = useMemo(() => {
    const dates = [...new Set(matches.map(m => m.date || null))];
    return dates.sort((a, b) => {
      if (!a) return 1;
      if (!b) return -1;
      return a.localeCompare(b);
    });
  }, [matches]);

  // Отфильтрованные матчи
  const filteredMatches = useMemo(() => {
    if (!activeDateFilter) return matches;
    return matches.filter(m => m.date === activeDateFilter || (!m.date && activeDateFilter === null));
  }, [matches, activeDateFilter]);

  // Автополлинг за совпадениями
  useEffect(() => {
    if (isLoading || !searchCriteria || !currentUser?.id) return;
    let cancelled = false;

    const fetchPage = async (offset) => {
      const user = currentUserRef.current;
      if (!user) return { found: [], mapped: [] };
      const found = await api.findMatches(
        ...matchPageArgs(user, searchCriteria, myTripId, offset),
        { poll: true },
      );
      const mapped = attachHasMore(
        (found || []).map(mapMatchTrip),
        readHasMore(found),
      );
      return { found, mapped };
    };

    const pollInterval = setInterval(async () => {
      if (isPageLoadingRef.current) return;
      if (typeof document !== 'undefined' && document.visibilityState === 'hidden') return;
      // Capture the page generation and offset before the request. A page
      // change or a new page request invalidates this response, even if the
      // poll resolves before React has re-rendered the new page.
      const requestId = pageRequestRef.current;
      let offset = pageOffsetRef.current;
      try {
        let { found, mapped } = await fetchPage(offset);
        if (cancelled || requestId !== pageRequestRef.current || offset !== pageOffsetRef.current) return;
        // A page can become empty while it is open. Return to the first page
        // instead of leaving the user on an empty page without controls.
        if (offset > 0 && mapped.length === 0) {
          ({ found, mapped } = await fetchPage(0));
          if (cancelled || requestId !== pageRequestRef.current) return;
          offset = 0;
        }
        setMatches(mapped);
        if (pageOffsetRef.current !== offset) {
          pageOffsetRef.current = offset;
          setPageOffset(offset);
        }
        setHasNextPage(resolveHasNextPage(found, mapped, offset));
      } catch (e) { console.error('Auto-poll error:', e); }
    }, 6000);
    return () => {
      cancelled = true;
      clearInterval(pollInterval);
    };
  }, [isLoading, searchCriteria, currentUser?.id, setMatches, myTripId]);

  // Для пассажира: SSE (мгновенные уведомления) + fallback polling каждые 15 сек.
  // Поток открывается только после создания поездки (myTripId): до этого
  // бэкенд отклонит тикет, и клиент уйдёт в retry-цикл, теряя первые события.
  useEffect(() => {
    const userId = currentUser?.id;
    if (!userId || searchCriteria?.role !== 'passenger' || !myTripId) return;
    connectedRef.current = false;

    let es = null;
    let sseOpen = false;
    let connectingSse = false;
    let reconnectTimer = null;
    let cancelled = false;
    let statusCheckInFlight = false;

    const handleStatusUpdate = (st) => {
      if (!st?.status || st.status === 'not_sent' || st.trip_id == null) return;
      if (!requestedTripIdsRef.current.has(st.trip_id)) {
        requestedTripIdsRef.current.add(st.trip_id);
        saveMatchRequestIds(userId, myTripId, requestedTripIdsRef.current);
      }
      applyRequestStatus(st.trip_id, st.status);
      if (st.status === 'accepted' && !connectedRef.current) {
        const matchedTrip = (matchesRef.current || []).find(m => m.id === st.trip_id);
        connectedRef.current = true;
        // The accepted trip can be on another page. Use the event data
        // instead of attaching the acceptance to whatever card is first.
        const criteria = searchCriteriaRef.current;
        const acceptedTrip = matchedTrip || {
          id: st.trip_id,
          role: 'driver',
          from: criteria?.from,
          to: criteria?.to,
          time: criteria?.time,
          date: criteria?.date || null,
          seats: 3,
          user_id: st.driver_id,
          userId: st.driver_id,
          user: {
            id: st.driver_id,
            name: st.driver_name || tRef.current('matches.driver'),
            photo: st.driver_photo,
            car_model: st.driver_car_model || null,
            car_plate: st.driver_car_plate || null,
            car_color: st.driver_car_color || null,
            trust_rating: null,
          },
        };
        Promise.resolve(onConnectRef.current({
          ...acceptedTrip,
          id: st.trip_id,
          requestInfo: st,
        })).catch(() => { connectedRef.current = false; });
      }
    };

    const checkStatuses = async (tripIds) => {
      const ids = [...new Set(tripIds)];
      if (statusCheckInFlight || ids.length === 0) return;
      statusCheckInFlight = true;
      try {
        const items = await requestApi.checkStatuses(ids);
        if (cancelled) return;
        for (const st of items || []) handleStatusUpdate(st);
      } catch (_) { } finally {
        statusCheckInFlight = false;
      }
    };

    // --- SSE: короткоживущий ticket вместо access-токена в URL ---
    const handleSseEvent = (e) => {
      if (cancelled) return;
      try {
        const data = JSON.parse(e.data);
        if (data?.event === 'trip_inquiry') {
          onInquiryEventRef.current?.(data);
          return;
        }
        // Обрабатываем ответ водителя (accepted/declined)
        handleStatusUpdate(data);
        // Убираем завершённую поездку из списка, не открывая её как активную
        if (data?.event === 'trip_completed' && data?.trip_id != null) {
          setMatches((prev) => prev.filter((m) => m.id !== data.trip_id));
        }
      } catch (_) { }
    };

    let reconnectDelay = 3000;
    const connectSse = async () => {
      if (cancelled || connectingSse || typeof EventSource === 'undefined') return;
      connectingSse = true;
      clearTimeout(reconnectTimer);
      try {
        const ticketData = await api.createSseTicket('requester');
        if (cancelled) return;
        if (!ticketData?.ticket) throw new Error('SSE ticket is missing');

        es?.close();
        const source = new EventSource(
          `${API_URL}/trip-requests/events/${userId}?ticket=${encodeURIComponent(ticketData.ticket)}`
        );
        es = source;
        source.onopen = () => {
          sseOpen = true;
          reconnectDelay = 3000;
        };
        source.addEventListener('request_update', handleSseEvent);
        source.onerror = () => {
          // Ticket живёт 60 секунд; после обрыва получаем новый.
          sseOpen = false;
          source.close();
          if (es === source) es = null;
          if (!cancelled) {
            clearTimeout(reconnectTimer);
            const delay = reconnectDelay;
            reconnectDelay = Math.min(reconnectDelay * 2, 30000);
            reconnectTimer = setTimeout(connectSse, delay);
          }
        };
      } catch (error) {
        // 403 — нет активной пассажирской поездки для этого потока.
        // Повтор тикета не поможет; fallback polling продолжает работать.
        if (cancelled || error?.status === 403) return;
        clearTimeout(reconnectTimer);
        const delay = reconnectDelay;
        reconnectDelay = Math.min(reconnectDelay * 2, 30000);
        reconnectTimer = setTimeout(connectSse, delay);
      } finally {
        connectingSse = false;
      }
    };

    // Restore saved statuses immediately. This is independent of SSE and
    // the fallback interval, so off-page requests do not disappear on reload.
    void checkStatuses([...requestedTripIdsRef.current]);

    connectSse();

    const syncAllStatuses = () => {
      const currentPageIds = (matchesRef.current || [])
        .map((trip) => trip.id)
        .filter(Boolean);
      // Tracked IDs go first; tripsApi chunks batches of 50 automatically.
      void checkStatuses([
        ...requestedTripIdsRef.current,
        ...currentPageIds,
      ]);
    };

    // --- Fallback polling: каждые 15 сек одним батч-запросом (только если SSE не открыт) ---
    const pollReqStatus = setInterval(() => {
      if (connectedRef.current || sseOpen) return;
      if (typeof document !== 'undefined' && document.visibilityState === 'hidden') return;
      syncAllStatuses();
    }, 15000);

    const handleResume = () => {
      if (cancelled || connectedRef.current || document.visibilityState !== 'visible') return;
      syncAllStatuses();
      if (!connectingSse && (!es || es.readyState === EventSource.CLOSED)) {
        reconnectDelay = 3000;
        connectSse();
      }
    };
    const handleOnline = () => {
      if (cancelled || connectedRef.current) return;
      syncAllStatuses();
      if (!connectingSse && (!es || es.readyState === EventSource.CLOSED)) {
        reconnectDelay = 3000;
        connectSse();
      }
    };
    document.addEventListener('visibilitychange', handleResume);
    window.addEventListener('online', handleOnline);

    return () => {
      cancelled = true;
      clearTimeout(reconnectTimer);
      es?.close();
      clearInterval(pollReqStatus);
      document.removeEventListener('visibilitychange', handleResume);
      window.removeEventListener('online', handleOnline);
    };
  }, [currentUser?.id, searchCriteria?.role, myTripId, applyRequestStatus, setMatches]);

  const handleSendRequest = async (trip) => {
    if (!currentUser || !myTripId) return;
    setRequestError('');
    if (!requestedTripIdsRef.current.has(trip.id)) {
      requestedTripIdsRef.current.add(trip.id);
      saveMatchRequestIds(currentUser.id, myTripId, requestedTripIdsRef.current);
    }
    applyRequestStatus(trip.id, 'sending');
    try {
      // requester_id берётся из JWT — не передаём
      await requestApi.sendRequest(trip.id, myTripId, trip.user_id);
      applyRequestStatus(trip.id, 'pending');
    } catch (e) {
      requestedTripIdsRef.current.delete(trip.id);
      saveMatchRequestIds(currentUser.id, myTripId, requestedTripIdsRef.current);
      applyRequestStatus(trip.id, null);
      setRequestError(e.message);
    }
  };

  const loadPage = async (nextOffset) => {
    if (!searchCriteria || !currentUser || isPageLoading) return;
    const requestId = ++pageRequestRef.current;
    setPageError('');
    setIsPageLoading(true);
    try {
      const found = await api.findMatches(
        ...matchPageArgs(currentUser, searchCriteria, myTripId, nextOffset),
      );
      if (!mountedRef.current || requestId !== pageRequestRef.current) return;
      const mapped = attachHasMore(
        (found || []).map(mapMatchTrip),
        readHasMore(found),
      );
      if (nextOffset > pageOffsetRef.current && mapped.length === 0) {
        setHasNextPage(false);
        return;
      }
      setMatches(mapped);
      pageOffsetRef.current = nextOffset;
      setPageOffset(nextOffset);
      setHasNextPage(resolveHasNextPage(found, mapped, nextOffset));
    } catch (e) {
      if (mountedRef.current && requestId === pageRequestRef.current) {
        setPageError(e.message || t('matches.page_error'));
      }
    } finally {
      if (mountedRef.current && requestId === pageRequestRef.current) setIsPageLoading(false);
    }
  };

  const isDriver = searchCriteria?.role === 'driver';
  const driverUnread = myTripId ? inquiryUnread?.byTrip?.[myTripId] || null : null;
  const driverTrip = myTripId ? {
    id: myTripId,
    origin: searchCriteria?.from || '',
    destination: searchCriteria?.to || '',
    time: searchCriteria?.time || '',
    date: searchCriteria?.date || null,
  } : null;

  const openDriverInquiry = (passengerTrip = null) => {
    if (!driverTrip) return;
    setInquiryTarget(passengerTrip ? {
      askerId: passengerTrip.user?.id ?? passengerTrip.user_id ?? null,
      askerName: passengerTrip.user?.name ?? null,
    } : null);
    setInquiryTrip(driverTrip);
  };

  const closeInquiryModal = React.useCallback(() => {
    setInquiryTrip(null);
    setInquiryTarget(null);
  }, []);

  const activeInquiryUnread = inquiryTrip?.id
    ? inquiryUnread?.byTrip?.[inquiryTrip.id]?.senders || null
    : null;

  const inquiryModal = inquiryTrip ? (
    <TripInquiryModal
      trip={inquiryTrip}
      currentUserId={currentUser?.id ?? null}
      initialAskerId={inquiryTarget?.askerId ?? null}
      initialAskerName={inquiryTarget?.askerName ?? null}
      unreadByAsker={activeInquiryUnread}
      onMarkRead={onMarkInquiryRead}
      onClose={closeInquiryModal}
    />
  ) : null;

  if (activeTrip) {
    return (
      <div className="matches screen-content">
        <StatePanel
          badge={<>
            <CheckCircle2 size={14} aria-hidden="true" />
            {activeTrip.isScheduled ? t('matches.active_scheduled_badge') : t('matches.active_ongoing_badge')}
          </>}
          title={<>
            {activeTrip.origin} <span className="state-panel-arrow">→</span> {activeTrip.destination}
          </>}
          text={activeTrip.role === 'passenger'
            ? t('matches.active_passenger_desc', { name: activeTrip.user?.name || activeTrip.driverName || t('matches.driver_fallback') })
            : t('matches.active_driver_desc', { taken: activeTrip.seats_taken || 1, total: activeTrip.seats || 3 })}
          action={<button
            type="button"
            onClick={onGoToActiveTrip}
            className="primary-btn state-panel-action"
          >
            {t('matches.go_to_trip')}
          </button>}
        />
      </div>
    );
  }

  if (!searchCriteria && matches.length === 0) {
    return (
      <div className="matches screen-content">
        <StatePanel
          icon={<Navigation size={22} />}
          title={t('matches.no_active_title')}
          text={t('matches.no_active_desc')}
          action={<button
            type="button"
            onClick={onCancel}
            className="secondary-btn state-panel-action"
          >
            {t('matches.go_to_search')}
          </button>}
        />
      </div>
    );
  }

  if (isLoading) {
    return (
      <div className="matches screen-content">
        <header className="matches-heading">
          <div>
            <p className="matches-kicker">{t('matches.searching_kicker')}</p>
            <h2 className="matches-title">{t('matches.searching')}</h2>
          </div>
          <button type="button" onClick={onCancel} className="matches-cancel">
            <X size={14} aria-hidden="true" />
            {t('cancel')}
          </button>
        </header>
        <div className="matches-list">
          <SkeletonCard />
          <SkeletonCard />
          <SkeletonCard />
        </div>
      </div>
    );
  }

  if (matches.length === 0) {
    return (
      <div className="matches screen-content">
        {isDriver && myTripId && (
          <div style={{ display: 'flex', justifyContent: 'flex-end', marginBottom: 8 }}>
            <button type="button" onClick={() => openDriverInquiry()} className="matches-cancel">
              <MessageCircle size={14} aria-hidden="true" />
              <span>{t('matches.questions_btn')}</span>
              {driverUnread?.count > 0 && (
                <span className="inquiry-unread-pill">
                  {driverUnread.lastSenderName ? `${driverUnread.lastSenderName} (${driverUnread.count})` : driverUnread.count}
                </span>
              )}
            </button>
          </div>
        )}
        <StatePanel
          icon={<Clock size={22} />}
          title={t('matches.empty')}
          text={t('matches.empty_desc')}
          action={(
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, justifyContent: 'center' }}>
              {typeof onSaveAndWait === 'function' && (
                <button type="button" onClick={onSaveAndWait} className="primary-btn state-panel-action">
                  {t('matches.save_and_wait')}
                </button>
              )}
              {typeof onOpenFeed === 'function' && (
                <button type="button" onClick={onOpenFeed} className="secondary-btn state-panel-action">
                  {t('matches.open_feed')}
                </button>
              )}
              <button
                type="button"
                className="secondary-btn state-panel-action"
                onClick={async () => {
                  const shareText = t('matches.share_text', {
                    from: searchCriteria?.from || '',
                    to: searchCriteria?.to || '',
                    date: searchCriteria?.date || localDateStr(),
                    time: searchCriteria?.time || '',
                  });
                  if (typeof navigator !== 'undefined' && typeof navigator.share === 'function') {
                    try {
                      await navigator.share({ title: 'BIRGE', text: shareText });
                      return;
                    } catch {
                      // Fall back to clipboard when share dialog is dismissed or unavailable.
                    }
                  }
                  const ok = await copyToClipboardSafely(shareText);
                  if (ok) {
                    setShareCopied(true);
                    setTimeout(() => setShareCopied(false), 2500);
                  }
                }}
              >
                <Share2 size={15} aria-hidden="true" />
                {shareCopied ? t('matches.share_copied') : t('matches.share_route')}
              </button>
              <button type="button" onClick={onCancel} className="secondary-btn state-panel-action">
                <X size={15} aria-hidden="true" />
                {t('matches.cancel_search')}
              </button>
            </div>
          )}
        />
        {inquiryModal}
      </div>
    );
  }

  return (
    <div className="matches screen-content">
      {requestError && (
        <div role="alert" className="matches-error">
          {requestError}
        </div>
      )}

      <header className="matches-heading">
        <div>
          <p className="matches-kicker">{isDriver ? t('matches.kicker_driver') : t('matches.kicker_passenger')}</p>
          <h2 className="matches-title">{isDriver ? t('matches.title_driver') : t('matches.title_passenger')}</h2>
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          {isDriver && myTripId && (
            <button type="button" onClick={() => openDriverInquiry()} className="matches-cancel">
              <MessageCircle size={14} aria-hidden="true" />
              <span>{t('matches.questions_btn')}</span>
              {driverUnread?.count > 0 && (
                <span className="inquiry-unread-pill">
                  {driverUnread.lastSenderName ? `${driverUnread.lastSenderName} (${driverUnread.count})` : driverUnread.count}
                </span>
              )}
            </button>
          )}
          <button type="button" onClick={onCancel} className="matches-cancel">
            <X size={14} aria-hidden="true" />
            {t('matches.cancel_short')}
          </button>
        </div>
      </header>

      {uniqueDates.length > 1 && (
        <div className="date-chips-row" role="group" aria-label={t('matches.date_filter_aria')}>
          <button
            type="button"
            className={'date-chip' + (activeDateFilter === null ? ' active' : '')}
            onClick={() => setActiveDateFilter(null)}
            aria-pressed={activeDateFilter === null}
          >
            {t('common.all')}
          </button>
          {uniqueDates.map((d) => (
            <button
              key={d || 'null'}
              type="button"
              className={'date-chip' + (activeDateFilter === d ? ' active' : '')}
              onClick={() => setActiveDateFilter(d)}
              aria-pressed={activeDateFilter === d}
            >
              {formatChipLabel(d, t, i18n.language)}
            </button>
          ))}
        </div>
      )}

      <div className="matches-list">
        {filteredMatches.length === 0 ? (
          <StatePanel
            icon={<Clock size={22} />}
            title={t('matches.empty')}
            text={t('matches.date_empty_desc')}
            action={<button type="button" onClick={() => setActiveDateFilter(null)} className="secondary-btn state-panel-action">
              {t('matches.reset_date_filter')}
            </button>}
          />
        ) : filteredMatches.map((trip) => {
          const status = requestStatus[trip.id];
          return (
            <article key={trip.id} className="match-card">
              <div className="match-card-top">
                <button
                  type="button"
                  className="match-person"
                  onClick={() => setProfileTrip(trip)}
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
                        {formatUserRating(trip.user.trust_rating, trip.user.reviews_count) || t('rating.new')}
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
                  {myTripId && (() => {
                    const paxUid = trip.user?.id ?? trip.user_id;
                    const paxUnreadCnt = paxUid != null ? (driverUnread?.senders?.[paxUid]?.count || 0) : 0;
                    return (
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
                        onClick={() => openDriverInquiry(trip)}
                      >
                        <MessageCircle size={15} aria-hidden="true" />
                        <span>{t('feed.ask_btn')}</span>
                        {paxUnreadCnt > 0 && (
                          <span className="inquiry-unread-pill">
                            {t('inquiry.new_badge', { count: paxUnreadCnt })}
                          </span>
                        )}
                      </button>
                    );
                  })()}
                </div>
              ) : (
                <div style={{ display: 'flex', gap: 8, alignItems: 'stretch' }}>
                  <button
                    type="button"
                    className={'primary-btn match-btn' + (status ? ' is-' + status : '')}
                    style={{ flex: 1 }}
                    onClick={() => { if (!status) handleSendRequest(trip); }}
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
                    onClick={() => { setInquiryTarget(null); setInquiryTrip(trip); }}
                  >
                    <MessageCircle size={15} aria-hidden="true" />
                    <span>{t('feed.ask_btn')}</span>
                  </button>
                </div>
              )}
            </article>
          );
        })}
      </div>

      {(pageOffset > 0 || hasNextPage) && (
        <nav className="matches-pagination" aria-label={t('matches.pagination_aria')}>
          <button
            type="button"
            className="matches-cancel"
            onClick={() => loadPage(Math.max(0, pageOffset - MATCH_PAGE_SIZE))}
            disabled={pageOffset === 0 || isPageLoading}
          >
            {t('matches.prev_page')}
          </button>
          <span className="matches-page-status">
            {t('matches.page_number', { page: Math.floor(pageOffset / MATCH_PAGE_SIZE) + 1 })}
          </span>
          <button
            type="button"
            className="matches-cancel"
            onClick={() => loadPage(pageOffset + MATCH_PAGE_SIZE)}
            disabled={!hasNextPage || isPageLoading}
          >
            {isPageLoading ? t('matches.loading_page') : t('matches.next_page')}
          </button>
        </nav>
      )}
      {pageError && <div role="alert" className="matches-error">{pageError}</div>}

      {profileTrip && (
        <PublicProfileModal
          userId={profileTrip.user?.id || profileTrip.user_id}
          initialUser={profileTrip.user}
          trip={profileTrip}
          onClose={() => setProfileTrip(null)}
          onAskTrip={(trip) => {
            if (isDriver && myTripId) {
              openDriverInquiry(trip);
            } else {
              setInquiryTarget(null);
              setInquiryTrip(trip);
            }
          }}
        />
      )}

      {inquiryModal}
    </div>
  );
}
