import { useEffect, useRef } from 'react';
import i18n from '../i18n';
import { API_URL, api } from '../utils/api';
import { loadMatchRequestIds, saveMatchRequestIds } from '../utils/matchRequestStorage';

/**
 * Keep listening for driver acceptance via requester SSE and fallback polling
 * even when the passenger leaves `/matches` to browse other tabs.
 */
export default function usePassengerAcceptance({
  enabled,
  currentUserId,
  myTripId,
  searchCriteria,
  matches,
  onConnect,
}) {
  const connectedRef = useRef(false);
  const onConnectRef = useRef(onConnect);
  onConnectRef.current = onConnect;
  const searchCriteriaRef = useRef(searchCriteria);
  searchCriteriaRef.current = searchCriteria;
  const matchesRef = useRef(matches);
  matchesRef.current = matches;

  useEffect(() => {
    if (!enabled || !currentUserId || !myTripId) {
      connectedRef.current = false;
      return undefined;
    }
    connectedRef.current = false;
    let cancelled = false;
    let es = null;
    let sseOpen = false;
    let connectingSse = false;
    let reconnectTimer = null;
    let reconnectDelay = 3000;
    let checkInFlight = false;
    const trackedIds = new Set(loadMatchRequestIds(currentUserId, myTripId));

    const handleStatus = (st) => {
      if (!st?.status || st.status === 'not_sent' || st.trip_id == null) return;
      if (!trackedIds.has(st.trip_id)) {
        trackedIds.add(st.trip_id);
        saveMatchRequestIds(currentUserId, myTripId, trackedIds);
      }
      if (st.status === 'accepted' && !connectedRef.current) {
        connectedRef.current = true;
        const matchedTrip = (matchesRef.current || []).find((m) => m.id === st.trip_id);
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
            name: st.driver_name || i18n.t('matches.driver'),
            photo: st.driver_photo,
            car_model: st.driver_car_model || null,
            car_plate: st.driver_car_plate || null,
            car_color: st.driver_car_color || null,
            trust_rating: null,
          },
        };
        Promise.resolve(onConnectRef.current?.({
          ...acceptedTrip,
          id: st.trip_id,
          requestInfo: st,
        })).catch(() => {
          connectedRef.current = false;
        });
      }
    };

    const checkStatuses = async () => {
      const ids = [...trackedIds];
      if (checkInFlight || ids.length === 0) return;
      checkInFlight = true;
      try {
        const items = await api.checkRequestsStatuses(ids);
        if (cancelled) return;
        for (const st of items || []) handleStatus(st);
      } catch {
        // Ignore transient poll errors; next tick/SSE will retry.
      } finally {
        checkInFlight = false;
      }
    };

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
          `${API_URL}/trip-requests/events/${currentUserId}?ticket=${encodeURIComponent(ticketData.ticket)}`
        );
        es = source;
        source.onopen = () => {
          if (cancelled || es !== source) return;
          sseOpen = true;
          reconnectDelay = 3000;
        };
        source.addEventListener('request_update', (e) => {
          if (cancelled) return;
          try {
            handleStatus(JSON.parse(e.data));
          } catch {
            // Ignore malformed SSE event payload.
          }
        });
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

    void checkStatuses();
    void connectSse();
    const pollTimer = setInterval(() => {
      if (connectedRef.current || sseOpen || authStopped) return;
      if (typeof document !== 'undefined' && document.visibilityState === 'hidden') return;
      void checkStatuses();
    }, 15000);

    const handleResume = () => {
      if (cancelled || authStopped || connectedRef.current || document.visibilityState !== 'visible') return;
      void checkStatuses();
      if (!connectingSse && (!es || es.readyState === EventSource.CLOSED)) {
        reconnectDelay = 3000;
        void connectSse();
      }
    };
    const handleOnline = () => {
      if (cancelled || authStopped || connectedRef.current) return;
      void checkStatuses();
      if (!connectingSse && (!es || es.readyState === EventSource.CLOSED)) {
        reconnectDelay = 3000;
        void connectSse();
      }
    };
    document.addEventListener('visibilitychange', handleResume);
    window.addEventListener('online', handleOnline);

    return () => {
      cancelled = true;
      clearTimeout(reconnectTimer);
      clearInterval(pollTimer);
      document.removeEventListener('visibilitychange', handleResume);
      window.removeEventListener('online', handleOnline);
      es?.close();
    };
  }, [enabled, currentUserId, myTripId]);
}
