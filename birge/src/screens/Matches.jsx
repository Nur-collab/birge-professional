import React, { useEffect, useMemo, useRef, useState } from 'react';
import { CheckCircle2, Clock, MessageCircle, Navigation, X } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import PublicProfileModal from '../components/PublicProfileModal';
import TripInquiryModal from '../components/TripInquiryModal';
import SkeletonCard from '../components/SkeletonCard';
import StatePanel from '../components/StatePanel';
import { api, API_URL } from '../utils/api';
import { attachHasMore, MATCH_PAGE_SIZE, readHasMore } from '../utils/api/trips';
import { mapMatchTrip } from '../utils/mapMatchTrip';
import {
  loadMatchRequestIds,
  saveMatchRequestIds,
} from '../utils/matchRequestStorage';
import MatchCard from './matches/MatchCard';
import MatchesEmptyState from './matches/MatchesEmptyState';
import {
  REQUEST_STATUS_RANK,
  formatChipLabel,
  matchPageArgs,
  resolveHasNextPage,
} from './matches/matchHelpers';

const requestApi = {
  sendRequest: async (tripId, requesterTripId, driverId) => (
    api.sendTripRequest(tripId, requesterTripId, driverId)
  ),
  checkStatuses: async (tripIds) => api.checkRequestsStatuses(tripIds),
  checkStatus: async (tripId) => api.checkRequestStatus(tripId),
};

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
  const [requestStatus, setRequestStatus] = useState({});
  const [requestError, setRequestError] = useState('');
  const [profileTrip, setProfileTrip] = useState(null);
  const [inquiryTrip, setInquiryTrip] = useState(null);
  const [inquiryTarget, setInquiryTarget] = useState(null);
  const connectedRef = useRef(false);
  const requestedTripIdsRef = useRef(new Set());
  const pageRequestRef = useRef(0);
  const pageOffsetRef = useRef(0);
  const DATE_FILTER_ALL = '__all__';
  const DATE_FILTER_NONE = '__none__';
  const [activeDateFilter, setActiveDateFilter] = useState(searchCriteria?.date || DATE_FILTER_ALL);
  const [pageOffset, setPageOffset] = useState(0);
  const [hasNextPage, setHasNextPage] = useState(false);
  const [isPageLoading, setIsPageLoading] = useState(false);
  const [pageError, setPageError] = useState('');

  const matchesRef = useRef(matches);
  const searchCriteriaRef = useRef(searchCriteria);
  const currentUserRef = useRef(currentUser);
  const myTripIdRef = useRef(myTripId);
  const tRef = useRef(t);
  const mountedRef = useRef(true);
  const isPageLoadingRef = useRef(isPageLoading);
  const onConnectRef = useRef(onConnect);
  const onInquiryEventRef = useRef(onInquiryEvent);
  useEffect(() => { matchesRef.current = matches; }, [matches]);
  useEffect(() => { searchCriteriaRef.current = searchCriteria; }, [searchCriteria]);
  useEffect(() => { currentUserRef.current = currentUser; }, [currentUser]);
  useEffect(() => { myTripIdRef.current = myTripId; }, [myTripId]);
  useEffect(() => { tRef.current = t; }, [t]);
  useEffect(() => { isPageLoadingRef.current = isPageLoading; }, [isPageLoading]);
  useEffect(() => { onConnectRef.current = onConnect; }, [onConnect]);
  useEffect(() => { onInquiryEventRef.current = onInquiryEvent; }, [onInquiryEvent]);
  useEffect(() => {
    mountedRef.current = true;
    return () => { mountedRef.current = false; };
  }, []);

  const applyRequestStatus = React.useCallback((tripId, status) => {
    if (tripId == null) return;
    setRequestStatus((prev) => {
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

  useEffect(() => {
    requestedTripIdsRef.current = new Set(
      loadMatchRequestIds(currentUser?.id, myTripId),
    );
    setRequestStatus({});
  }, [currentUser?.id, myTripId]);

  useEffect(() => {
    setActiveDateFilter(searchCriteria?.date || DATE_FILTER_ALL);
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

  const uniqueDates = useMemo(() => {
    const dates = [...new Set(matches.map((m) => m.date || DATE_FILTER_NONE))];
    return dates.sort((a, b) => {
      if (a === DATE_FILTER_NONE) return 1;
      if (b === DATE_FILTER_NONE) return -1;
      return a.localeCompare(b);
    });
  }, [matches]);

  useEffect(() => {
    if (uniqueDates.length <= 1 && activeDateFilter !== DATE_FILTER_ALL) {
      setActiveDateFilter(DATE_FILTER_ALL);
    }
  }, [uniqueDates.length, activeDateFilter]);

  const filteredMatches = useMemo(() => {
    if (activeDateFilter === DATE_FILTER_ALL) return matches;
    if (activeDateFilter === DATE_FILTER_NONE) return matches.filter((m) => !m.date);
    return matches.filter((m) => m.date === activeDateFilter);
  }, [matches, activeDateFilter]);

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
      const requestId = pageRequestRef.current;
      let offset = pageOffsetRef.current;
      try {
        let { found, mapped } = await fetchPage(offset);
        if (cancelled || requestId !== pageRequestRef.current || offset !== pageOffsetRef.current) return;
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
        const matchedTrip = (matchesRef.current || []).find((m) => m.id === st.trip_id);
        connectedRef.current = true;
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
      } catch {
        // Ignore transient poll errors; next interval/resume will retry.
      } finally {
        statusCheckInFlight = false;
      }
    };

    const handleSseEvent = (e) => {
      if (cancelled) return;
      try {
        const data = JSON.parse(e.data);
        if (data?.event === 'trip_inquiry') {
          onInquiryEventRef.current?.(data);
          return;
        }
        handleStatusUpdate(data);
        if (data?.event === 'trip_completed' && data?.trip_id != null) {
          setMatches((prev) => prev.filter((m) => m.id !== data.trip_id));
        }
      } catch {
        // Ignore malformed SSE payloads.
      }
    };

    let reconnectDelay = 3000;
    let authStopped = false;
    const withJitter = (baseMs) => Math.round(baseMs * (0.75 + Math.random() * 0.5));

    const connectSse = async () => {
      if (cancelled || authStopped || connectingSse || typeof EventSource === 'undefined') return;
      if (
        (typeof document !== 'undefined' && document.visibilityState === 'hidden')
        || (typeof navigator !== 'undefined' && navigator.onLine === false)
      ) {
        return;
      }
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
          if (cancelled || es !== source) return;
          sseOpen = true;
          reconnectDelay = 3000;
        };
        source.addEventListener('request_update', handleSseEvent);
        source.onerror = () => {
          sseOpen = false;
          source.close();
          if (es === source) es = null;
          if (!cancelled && !authStopped) {
            clearTimeout(reconnectTimer);
            const delay = withJitter(reconnectDelay);
            reconnectDelay = Math.min(reconnectDelay * 2, 30000);
            reconnectTimer = setTimeout(connectSse, delay);
          }
        };
      } catch (error) {
        if (cancelled) return;
        if (error?.status === 403 || error?.status === 401) {
          authStopped = true;
          return;
        }
        clearTimeout(reconnectTimer);
        const delay = withJitter(reconnectDelay);
        reconnectDelay = Math.min(reconnectDelay * 2, 30000);
        reconnectTimer = setTimeout(connectSse, delay);
      } finally {
        connectingSse = false;
      }
    };

    void checkStatuses([...requestedTripIdsRef.current]);
    connectSse();

    const syncAllStatuses = () => {
      const currentPageIds = (matchesRef.current || [])
        .map((trip) => trip.id)
        .filter(Boolean);
      void checkStatuses([
        ...requestedTripIdsRef.current,
        ...currentPageIds,
      ]);
    };

    const pollReqStatus = setInterval(() => {
      if (connectedRef.current || sseOpen || authStopped) return;
      if (typeof document !== 'undefined' && document.visibilityState === 'hidden') return;
      syncAllStatuses();
    }, 15000);

    const handleResume = () => {
      if (cancelled || authStopped || connectedRef.current || document.visibilityState !== 'visible') return;
      syncAllStatuses();
      if (!connectingSse && (!es || es.readyState === EventSource.CLOSED)) {
        reconnectDelay = 3000;
        connectSse();
      }
    };
    const handleOnline = () => {
      if (cancelled || authStopped || connectedRef.current) return;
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
    const reqUserId = currentUser?.id;
    const reqMyTripId = myTripId;
    if (!reqUserId || !reqMyTripId) return;
    setRequestError('');
    if (!requestedTripIdsRef.current.has(trip.id)) {
      requestedTripIdsRef.current.add(trip.id);
      saveMatchRequestIds(reqUserId, reqMyTripId, requestedTripIdsRef.current);
    }
    applyRequestStatus(trip.id, 'sending');
    try {
      await requestApi.sendRequest(trip.id, reqMyTripId, trip.user_id);
      if (!mountedRef.current || myTripIdRef.current !== reqMyTripId) return;
      applyRequestStatus(trip.id, 'pending');
    } catch (e) {
      if (!mountedRef.current || myTripIdRef.current !== reqMyTripId) return;
      requestedTripIdsRef.current.delete(trip.id);
      saveMatchRequestIds(reqUserId, reqMyTripId, requestedTripIdsRef.current);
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

  const openPassengerInquiry = (trip) => {
    setInquiryTarget(null);
    setInquiryTrip(trip);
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
      <MatchesEmptyState
        isDriver={isDriver}
        myTripId={myTripId}
        driverUnread={driverUnread}
        searchCriteria={searchCriteria}
        onOpenDriverInquiry={openDriverInquiry}
        onSaveAndWait={onSaveAndWait}
        onOpenFeed={onOpenFeed}
        onCancel={onCancel}
        inquiryModal={inquiryModal}
      />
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
            className={'date-chip' + (activeDateFilter === DATE_FILTER_ALL ? ' active' : '')}
            onClick={() => setActiveDateFilter(DATE_FILTER_ALL)}
            aria-pressed={activeDateFilter === DATE_FILTER_ALL}
          >
            {t('common.all')}
          </button>
          {uniqueDates.map((d) => (
            <button
              key={d}
              type="button"
              className={'date-chip' + (activeDateFilter === d ? ' active' : '')}
              onClick={() => setActiveDateFilter(d)}
              aria-pressed={activeDateFilter === d}
            >
              {formatChipLabel(d === DATE_FILTER_NONE ? null : d, t, i18n.language)}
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
            action={<button type="button" onClick={() => setActiveDateFilter(DATE_FILTER_ALL)} className="secondary-btn state-panel-action">
              {t('matches.reset_date_filter')}
            </button>}
          />
        ) : filteredMatches.map((trip) => (
          <MatchCard
            key={trip.id}
            trip={trip}
            status={requestStatus[trip.id]}
            isDriver={isDriver}
            myTripId={myTripId}
            driverUnread={driverUnread}
            onOpenProfile={setProfileTrip}
            onOpenDriverInquiry={openDriverInquiry}
            onOpenPassengerInquiry={openPassengerInquiry}
            onSendRequest={handleSendRequest}
          />
        ))}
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
              openPassengerInquiry(trip);
            }
          }}
        />
      )}

      {inquiryModal}
    </div>
  );
}
