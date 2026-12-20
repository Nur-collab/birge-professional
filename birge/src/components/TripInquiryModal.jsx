import React, { useCallback, useEffect, useRef, useState } from 'react';
import { MessageCircle, Send, X } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { api } from '../utils/api';
import { useModalFocusTrap } from '../hooks/useModalFocusTrap';
import './ReviewModal.css';
import './PublicProfileModal.css';

const INQUIRY_POLL_MS = 4000;
const INQUIRY_PAGE_SIZE = 50;

function mergeMessages(older, newer) {
  const byId = new Map();
  for (const msg of older || []) byId.set(msg.id, msg);
  for (const msg of newer || []) byId.set(msg.id, msg);
  return Array.from(byId.values()).sort((a, b) => (a.id || 0) - (b.id || 0));
}

function mergeThreadsResponse(previous, next) {
  if (!previous || !next) return next;
  if (next.trip_id != null && previous.trip_id !== next.trip_id) return next;
  const previousThreads = new Map(
    (previous.threads || []).map((thread) => [thread.asker_id, thread]),
  );
  const threads = (next.threads || []).map((thread) => {
    const oldThread = previousThreads.get(thread.asker_id);
    if (!oldThread) return thread;
    const oldMessages = oldThread.messages || [];
    const nextMessages = thread.messages || [];
    if (!oldMessages.length) return thread;
    if (!nextMessages.length) {
      return {
        ...oldThread,
        ...thread,
        messages: oldMessages,
        has_more: Boolean(oldThread.has_more),
      };
    }
    const keptLoadedHistory = Number(oldMessages[0].id) < Number(nextMessages[0].id);
    return {
      ...thread,
      messages: mergeMessages(oldMessages, nextMessages),
      has_more: keptLoadedHistory ? Boolean(oldThread.has_more) : Boolean(thread.has_more),
    };
  });
  return { ...next, threads };
}

export default function TripInquiryModal({
  trip,
  currentUserId = null,
  initialAskerId = null,
  initialAskerName = null,
  unreadByAsker = null,
  onMarkRead = null,
  onClose,
}) {
  const { t } = useTranslation();
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [loadingOlder, setLoadingOlder] = useState(false);
  const [error, setError] = useState('');
  const [selectedAskerId, setSelectedAskerId] = useState(initialAskerId);
  const [text, setText] = useState('');
  const [sending, setSending] = useState(false);
  const dialogRef = useRef(null);
  const listRef = useRef(null);
  const inputRef = useRef(null);
  const canEscapeRef = useRef(!sending);
  const mountedRef = useRef(true);
  const tripIdRef = useRef(trip?.id);
  const activeRefreshesRef = useRef(new Set());
  const refreshSeqRef = useRef(0);
  const scrollKeyRef = useRef(null);
  const onMarkReadRef = useRef(onMarkRead);

  tripIdRef.current = trip?.id;

  useEffect(() => {
    canEscapeRef.current = !sending;
  }, [sending]);

  const loadThreads = useCallback(async ({ fromPoll = false } = {}) => {
    const tripId = trip?.id;
    if (!tripId || typeof api.getTripInquiries !== 'function') {
      setLoading(false);
      return;
    }
    if (fromPoll && activeRefreshesRef.current.size > 0) return;
    const requestId = ++refreshSeqRef.current;
    activeRefreshesRef.current.add(requestId);
    try {
      const res = await api.getTripInquiries(tripId);
      if (
        !mountedRef.current
        || requestId !== refreshSeqRef.current
        || tripIdRef.current !== tripId
      ) {
        return;
      }
      if (!res) return;
      setData((prev) => (
        !prev || (res.trip_id != null && prev.trip_id !== res.trip_id)
          ? res
          : mergeThreadsResponse(prev, res)
      ));
      setError('');
    } catch {
      if (
        !mountedRef.current
        || requestId !== refreshSeqRef.current
        || tripIdRef.current !== tripId
      ) {
        return;
      }
      setError(t('inquiry.load_error'));
    } finally {
      activeRefreshesRef.current.delete(requestId);
      if (
        mountedRef.current
        && requestId === refreshSeqRef.current
        && tripIdRef.current === tripId
      ) {
        setLoading(false);
      }
    }
  }, [trip?.id, t]);

  useEffect(() => {
    mountedRef.current = true;
    const activeRefreshes = activeRefreshesRef.current;
    return () => {
      mountedRef.current = false;
      refreshSeqRef.current += 1;
      activeRefreshes.clear();
    };
  }, [trip?.id]);

  useEffect(() => {
    loadThreads();
    if (!trip?.id || typeof api.getTripInquiries !== 'function') return undefined;
    const timer = setInterval(() => {
      if (typeof document !== 'undefined' && document.visibilityState === 'hidden') return;
      loadThreads({ fromPoll: true });
    }, INQUIRY_POLL_MS);
    return () => clearInterval(timer);
  }, [trip?.id, loadThreads]);

  useEffect(() => {
    if (initialAskerId != null) setSelectedAskerId(initialAskerId);
  }, [initialAskerId]);

  useModalFocusTrap({
    containerRef: dialogRef,
    onClose,
    canCloseRef: canEscapeRef,
    initialFocusRef: inputRef,
    initialFocusSelector: ['input:not([disabled])', 'textarea:not([disabled])', 'button:not(.public-profile-close)', 'button'],
  });

  const rawThreads = data?.threads || [];
  const isOwner = Boolean(data?.is_owner);
  const threads = [...rawThreads].sort((a, b) => {
    const aLast = a.messages?.[a.messages.length - 1];
    const bLast = b.messages?.[b.messages.length - 1];
    const aUnread = (unreadByAsker?.[a.asker_id]?.count || 0) > 0
      || (aLast && currentUserId != null && Number(aLast.sender_id) !== Number(currentUserId));
    const bUnread = (unreadByAsker?.[b.asker_id]?.count || 0) > 0
      || (bLast && currentUserId != null && Number(bLast.sender_id) !== Number(currentUserId));
    if (aUnread !== bUnread) return aUnread ? -1 : 1;
    return (bLast?.id || 0) - (aLast?.id || 0);
  });
  const selectedThread = threads.find((th) => th.asker_id === selectedAskerId);
  const isNewOwnerThread = isOwner && selectedAskerId != null && !selectedThread;
  const activeThread = isOwner
    ? selectedThread
      || (isNewOwnerThread
        ? { asker_id: selectedAskerId, asker_name: initialAskerName, messages: [] }
        : threads[0] || null)
    : threads[0] || null;
  const firstOwnerAskerId = isOwner ? (threads[0]?.asker_id ?? null) : null;

  useEffect(() => {
    if (isOwner && selectedAskerId == null && firstOwnerAskerId != null) {
      setSelectedAskerId(firstOwnerAskerId);
    }
  }, [isOwner, selectedAskerId, firstOwnerAskerId]);
  const messages = activeThread?.messages || [];
  const activeLastMsg = messages[messages.length - 1] || null;
  const activeNeedsReply = Boolean(
    isOwner
    && activeLastMsg
    && currentUserId != null
    && Number(activeLastMsg.sender_id) !== Number(currentUserId)
  );

  useEffect(() => {
    onMarkReadRef.current = onMarkRead;
  }, [onMarkRead]);

  useEffect(() => {
    if (!trip?.id || activeThread?.asker_id == null) return;
    if ((unreadByAsker?.[activeThread.asker_id]?.count || 0) > 0) {
      onMarkReadRef.current?.(trip.id, activeThread.asker_id);
    }
  }, [trip?.id, activeThread?.asker_id, unreadByAsker]);

  const newestMessageId = messages[messages.length - 1]?.id ?? null;
  const activeAskerId = activeThread?.asker_id ?? null;
  useEffect(() => {
    if (!listRef.current) return;
    const scrollKey = `${activeAskerId ?? ''}:${newestMessageId ?? ''}`;
    if (scrollKeyRef.current === scrollKey) return;
    scrollKeyRef.current = scrollKey;
    listRef.current.scrollTop = listRef.current.scrollHeight;
  }, [activeAskerId, newestMessageId]);

  const handleLoadOlder = async () => {
    const tripId = trip?.id;
    const thread = activeThread;
    const oldest = thread?.messages?.[0];
    if (!tripId || !thread?.has_more || !oldest || loadingOlder) return;
    if (typeof api.getTripInquiries !== 'function') return;
    const askerId = thread.asker_id;
    const beforeId = oldest.id;
    setLoadingOlder(true);
    try {
      const res = await api.getTripInquiries(tripId, {
        askerId,
        beforeId,
        limit: INQUIRY_PAGE_SIZE,
      });
      if (!mountedRef.current || tripIdRef.current !== tripId) return;
      const pageThread = (res?.threads || []).find(
        (th) => Number(th.asker_id) === Number(askerId),
      );
      if (!pageThread) return;
      const olderMessages = pageThread.messages || [];
      setData((prev) => {
        if (!prev || (res.trip_id != null && prev.trip_id !== res.trip_id)) return prev;
        const nextThreads = (prev.threads || []).map((th) => {
          if (Number(th.asker_id) !== Number(askerId)) return th;
          return {
            ...th,
            messages: mergeMessages(olderMessages, th.messages),
            has_more: Boolean(pageThread.has_more),
          };
        });
        return { ...prev, threads: nextThreads };
      });
      setError('');
    } catch {
      if (!mountedRef.current || tripIdRef.current !== tripId) return;
      setError(t('inquiry.load_error'));
    } finally {
      setLoadingOlder(false);
    }
  };

  const handleSend = async (e) => {
    e.preventDefault();
    const clean = text.trim();
    const tripId = trip?.id;
    if (!clean || sending || !tripId) return;
    if (isOwner && !activeThread?.asker_id) return;

    setSending(true);
    setError('');
    try {
      await api.sendTripInquiry(
        tripId,
        clean,
        isOwner ? activeThread.asker_id : null,
      );
      if (!mountedRef.current || tripIdRef.current !== tripId) return;
      setText('');
      await loadThreads();
    } catch (err) {
      if (mountedRef.current && tripIdRef.current === tripId) {
        setError(err?.message || t('inquiry.send_error'));
      }
    } finally {
      setSending(false);
    }
  };

  return (
    <div
      className="modal-overlay"
      onClick={(e) => {
        if (/** @type {HTMLElement} */ (e.target).classList?.contains('modal-overlay') && !sending) onClose();
      }}
    >
      <div
        ref={dialogRef}
        className="review-modal public-profile-modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="trip-inquiry-title"
      >
        <div className="public-profile-topbar">
          <div>
            <div style={{ display: 'flex', alignItems: 'center', gap: 7 }}>
              <MessageCircle size={18} color="var(--primary)" aria-hidden="true" />
              <h3 id="trip-inquiry-title" style={{ margin: 0, color: 'var(--text-main)', fontSize: '1rem' }}>
                {t('inquiry.title')}
              </h3>
            </div>
            <p className="public-profile-muted" style={{ marginTop: 3 }}>
              {t('inquiry.subtitle')}
            </p>
          </div>
          <button
            type="button"
            className="public-profile-close"
            onClick={onClose}
            aria-label={t('common.close')}
          >
            <X size={18} aria-hidden="true" />
          </button>
        </div>

        {(trip?.origin || trip?.from) && (
          <div className="inquiry-route-pill">
            {trip.origin || trip.from} → {trip.destination || trip.to} · {trip.time}
          </div>
        )}

        {isOwner && activeThread?.asker_id != null && (
          <p className="public-profile-muted" style={{ margin: '0 0 6px' }}>
            {t('inquiry.to_passenger', {
              name: activeThread.asker_name || t('inquiry.passenger_fallback', { id: activeThread.asker_id }),
            })}
            {activeNeedsReply && (
              <span className="inquiry-tab-count" style={{ marginLeft: 8 }}>
                {t('inquiry.waiting_reply')}
              </span>
            )}
          </p>
        )}

        {isOwner && threads.length > 0 && (
          <div className="inquiry-thread-tabs" role="tablist">
            {threads.map((th) => {
              const lastMsg = th.messages?.[th.messages.length - 1];
              const unreadCnt = unreadByAsker?.[th.asker_id]?.count || 0;
              const waiting = Boolean(
                lastMsg && currentUserId != null && Number(lastMsg.sender_id) !== Number(currentUserId)
              );
              const hasAttention = unreadCnt > 0 || waiting;
              return (
                <button
                  key={th.asker_id}
                  type="button"
                  role="tab"
                  aria-selected={activeThread?.asker_id === th.asker_id}
                  className={`inquiry-thread-tab ${activeThread?.asker_id === th.asker_id ? 'active' : ''}${hasAttention ? ' has-unread' : ''}`}
                  onClick={() => setSelectedAskerId(th.asker_id)}
                >
                  {hasAttention && <span className="inquiry-tab-dot" aria-hidden="true" />}
                  <span>{th.asker_name || t('inquiry.passenger_fallback', { id: th.asker_id })}</span>
                  {unreadCnt > 0 && (
                    <span className="inquiry-tab-count">{unreadCnt}</span>
                  )}
                </button>
              );
            })}
          </div>
        )}

        <div className="inquiry-messages" ref={listRef}>
          {loading && <p className="public-profile-muted">{t('inquiry.loading')}</p>}
          {!loading && messages.length === 0 && (
            <p className="public-profile-muted">
              {isNewOwnerThread
                ? t('inquiry.start_thread')
                : isOwner
                  ? t('inquiry.empty_owner')
                  : t('inquiry.empty_guest')}
            </p>
          )}
          {activeThread?.has_more && messages.length > 0 && (
            <button
              type="button"
              className="inquiry-load-older"
              onClick={handleLoadOlder}
              disabled={loadingOlder}
            >
              {loadingOlder ? t('inquiry.loading_older') : t('inquiry.load_older')}
            </button>
          )}
          {messages.map((msg) => {
            const mine = currentUserId != null && Number(msg.sender_id) === Number(currentUserId);
            return (
              <div key={msg.id} className={`inquiry-bubble ${mine ? 'mine' : ''}`}>
                {!mine && (
                  <div className="inquiry-bubble-author">
                    {msg.sender_name || t('feed.anonymous')}
                  </div>
                )}
                <div>{msg.text}</div>
              </div>
            );
          })}
        </div>

        {error && (
          <p className="public-profile-status error" role="alert">{error}</p>
        )}

        {(!isOwner || Boolean(activeThread)) && (
          <form className="inquiry-compose" onSubmit={handleSend}>
            <input
              ref={inputRef}
              type="text"
              value={text}
              onChange={(e) => setText(e.target.value)}
              placeholder={t('inquiry.placeholder')}
              maxLength={1000}
              disabled={sending}
              aria-label={t('inquiry.placeholder')}
            />
            <button
              type="submit"
              className="primary-btn inquiry-send-btn"
              disabled={!text.trim() || sending}
              aria-label={t('inquiry.send')}
            >
              <Send size={15} aria-hidden="true" />
            </button>
          </form>
        )}
      </div>
    </div>
  );
}
