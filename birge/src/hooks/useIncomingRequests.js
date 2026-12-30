import { useCallback, useEffect, useRef, useState } from 'react';
import { api, API_URL } from '../utils/api';
import { showSystemNotificationSafely } from '../utils/platform';

const FALLBACK_POLL_MS = 15000;

export default function useIncomingRequests({
  currentUser,
  myTripId,
  activeTrip,
  hasDriverTrip = false,
  isDriver = false,
  onInquiryEvent,
}) {
  const [incomingQueue, setIncomingQueue] = useState([]);
  const incomingRequest = incomingQueue[0] || null;
  const [pendingRequestCount, setPendingRequestCount] = useState(0);
  const seenRequestIds = useRef(new Set());
  const initialSyncDone = useRef(false);
  const audioCtxRef = useRef(null);
  const onInquiryEventRef = useRef(onInquiryEvent);

  useEffect(() => {
    onInquiryEventRef.current = onInquiryEvent;
  }, [onInquiryEvent]);

  const playNotificationSound = useCallback(() => {
    try {
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      if (AudioCtx) {
        if (!audioCtxRef.current || audioCtxRef.current.state === 'closed') {
          audioCtxRef.current = new AudioCtx();
        }
        const ctx = audioCtxRef.current;
        if (ctx.state === 'suspended') {
          ctx.resume().catch(() => {});
        }
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        osc.connect(gain);
        gain.connect(ctx.destination);
        osc.frequency.setValueAtTime(880, ctx.currentTime);
        osc.frequency.setValueAtTime(660, ctx.currentTime + 0.1);
        gain.gain.setValueAtTime(0.3, ctx.currentTime);
        gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.4);
        osc.start(ctx.currentTime);
        osc.stop(ctx.currentTime + 0.4);
      }
    } catch (_) {
      // Audio playback can be blocked before user interaction.
    }
    try {
      if (navigator.vibrate) navigator.vibrate([100, 50, 100]);
    } catch (_) {}
  }, []);

  useEffect(() => () => {
    const ctx = audioCtxRef.current;
    audioCtxRef.current = null;
    if (ctx && typeof ctx.close === 'function') {
      ctx.close().catch(() => {});
    }
  }, []);

  // Подписка на входящие запросы для ВОДИТЕЛЯ: мгновенный SSE + резервный polling.
  // Активна пока водитель в поиске (myTripId) или в активной поездке (activeTrip).
  useEffect(() => {
    const userId = currentUser?.id;
    const activeTripId = activeTrip?.id;
    if (!userId || !isDriver || (!myTripId && !activeTripId && !hasDriverTrip)) {
      setIncomingQueue((prev) => (prev.length === 0 ? prev : []));
      setPendingRequestCount((prev) => (prev === 0 ? prev : 0));
      seenRequestIds.current.clear();
      initialSyncDone.current = false;
      return undefined;
    }

    // A new driver session starts with a silent snapshot: requests that were
    // already pending must not replay sound or system notifications. The seen
    // set is per session, so before the snapshot it holds only SSE arrivals.
    seenRequestIds.current.clear();
    initialSyncDone.current = false;
    let cancelled = false;
    let es = null;
    let sseOpen = false;
    let connectingSse = false;
    let reconnectTimer = null;
    let reconnectDelay = 3000;

    const notifyNewRequest = (req) => {
      if (!req?.id || seenRequestIds.current.has(req.id)) return;
      seenRequestIds.current.add(req.id);
      setIncomingQueue((prev) => (prev.some((item) => item.id === req.id) ? prev : [...prev, req]));
      playNotificationSound();
      showSystemNotificationSafely('Новый запрос на поездку', {
        body: `${req.requester_name} хочет присоединиться`,
        icon: '/pwa-192x192.png',
      });
    };

    const syncRequests = async () => {
      if (cancelled) return;
      try {
        const requests = await api.getIncomingRequests();
        if (cancelled || !Array.isArray(requests)) return;
        const liveIds = new Set(requests.map((r) => r.id));

        if (!initialSyncDone.current) {
          // Seed the queue and the seen set without notifying. The modal still
          // opens for the first pending request, but the driver gets no burst
          // of sounds or system notifications for work that arrived earlier.
          initialSyncDone.current = true;
          // The snapshot can be older than an SSE request that arrived while it
          // was in flight: seen ids missing from the snapshot are those requests.
          const freshIds = new Set([...seenRequestIds.current].filter((id) => !liveIds.has(id)));
          for (const id of liveIds) seenRequestIds.current.add(id);
          setIncomingQueue((prev) => {
            const merged = new Map(requests.filter((req) => req?.id).map((req) => [req.id, req]));
            for (const item of prev) {
              if (item?.id && freshIds.has(item.id)) merged.set(item.id, item);
            }
            return [...merged.values()];
          });
          setPendingRequestCount(requests.length + freshIds.size);
          return;
        }

        setPendingRequestCount((prev) => (prev === requests.length ? prev : requests.length));
        setIncomingQueue((prev) => {
          const next = prev.filter((item) => liveIds.has(item.id));
          return next.length === prev.length ? prev : next;
        });
        requests.forEach((req) => {
          if (!seenRequestIds.current.has(req.id)) {
            notifyNewRequest(req);
          }
        });
      } catch (_) {}
    };

      const handleSseEvent = (event) => {
        try {
          const payload = JSON.parse(event.data);
          if (payload?.event === 'trip_inquiry') {
            playNotificationSound();
            showSystemNotificationSafely(payload.sender_name || 'Birge', {
              body: payload.text || '',
              icon: '/pwa-192x192.png',
            });
            onInquiryEventRef.current?.(payload);
            return;
          }
          if (payload?.event === 'passenger_cancelled') {
            syncRequests();
            return;
          }
        if (payload?.id && payload?.status === 'pending') {
          // The first snapshot later replaces this count with an exact value.
          if (!seenRequestIds.current.has(payload.id)) {
            setPendingRequestCount((prev) => prev + 1);
          }
          notifyNewRequest(payload);
        }
      } catch (_) {}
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
        const ticketData = await api.createSseTicket('driver');
        if (cancelled) return;
        if (!ticketData?.ticket) throw new Error('SSE ticket is missing');

        es?.close();
        const source = new EventSource(
          `${API_URL}/trip-requests/driver-events/${userId}?ticket=${encodeURIComponent(ticketData.ticket)}`
        );
        es = source;
        source.onopen = () => {
          if (cancelled || es !== source) return;
          sseOpen = true;
          reconnectDelay = 3000;
        };
        source.addEventListener('new_request', handleSseEvent);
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

    syncRequests();
    connectSse();
    const fallbackPoll = setInterval(() => {
      if (sseOpen || authStopped) return;
      if (typeof document !== 'undefined' && document.visibilityState === 'hidden') return;
      syncRequests();
    }, FALLBACK_POLL_MS);

    const handleResume = () => {
      if (cancelled || authStopped || document.visibilityState !== 'visible') return;
      syncRequests();
      if (!connectingSse && (!es || es.readyState === EventSource.CLOSED)) {
        reconnectDelay = 3000;
        connectSse();
      }
    };
    const handleOnline = () => {
      if (cancelled || authStopped) return;
      syncRequests();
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
      clearInterval(fallbackPoll);
      document.removeEventListener('visibilitychange', handleResume);
      window.removeEventListener('online', handleOnline);
      es?.close();
    };
  }, [currentUser?.id, myTripId, activeTrip?.id, hasDriverTrip, isDriver, playNotificationSound]);

  const dismissIncomingRequest = useCallback((requestId = null) => {
    setIncomingQueue((prev) => (
      requestId == null ? prev.slice(1) : prev.filter((item) => item.id !== requestId)
    ));
  }, []);
  const decrementPendingRequestCount = useCallback(() => {
    setPendingRequestCount((prev) => Math.max(0, prev - 1));
  }, []);
  const reopenIncomingRequests = useCallback(async () => {
    try {
      const requests = await api.getIncomingRequests();
      if (!Array.isArray(requests)) return;
      setPendingRequestCount(requests.length);
      setIncomingQueue(requests);
    } catch (_) {}
  }, []);

  return {
    incomingRequest,
    pendingRequestCount,
    dismissIncomingRequest,
    decrementPendingRequestCount,
    reopenIncomingRequests,
  };
}
