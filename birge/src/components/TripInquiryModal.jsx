import React, { useCallback, useEffect, useRef, useState } from 'react';
import { MessageCircle, Send, X } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { api } from '../utils/api';
import './ReviewModal.css';
import './PublicProfileModal.css';

export default function TripInquiryModal({
  trip,
  currentUserId = null,
  initialAskerId = null,
  initialAskerName = null,
  onClose,
}) {
  const { t } = useTranslation();
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [selectedAskerId, setSelectedAskerId] = useState(initialAskerId);
  const [text, setText] = useState('');
  const [sending, setSending] = useState(false);
  const dialogRef = useRef(null);
  const listRef = useRef(null);

  const loadThreads = useCallback(async () => {
    if (!trip?.id || typeof api.getTripInquiries !== 'function') {
      setLoading(false);
      return;
    }
    try {
      const res = await api.getTripInquiries(trip.id);
      setData(res);
      setError('');
    } catch {
      setError(t('inquiry.load_error'));
    } finally {
      setLoading(false);
    }
  }, [trip?.id, t]);

  useEffect(() => {
    loadThreads();
    if (!trip?.id) return undefined;
    const timer = setInterval(() => {
      if (typeof document !== 'undefined' && document.visibilityState === 'hidden') return;
      loadThreads();
    }, 4000);
    return () => clearInterval(timer);
  }, [trip?.id, loadThreads]);

  useEffect(() => {
    if (initialAskerId != null) setSelectedAskerId(initialAskerId);
  }, [initialAskerId]);

  useEffect(() => {
    const prev = /** @type {HTMLElement | null} */ (document.activeElement);
    dialogRef.current?.querySelector('input, button')?.focus();
    const onKeyDown = (event) => {
      if (event.key === 'Escape' && !sending) {
        event.preventDefault();
        onClose();
      }
    };
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('keydown', onKeyDown);
      /** @type {HTMLElement | null} */ (prev)?.focus?.();
    };
  }, [onClose, sending]);

  const threads = data?.threads || [];
  const isOwner = Boolean(data?.is_owner);
  const selectedThread = threads.find((th) => th.asker_id === selectedAskerId);
  const isNewOwnerThread = isOwner && selectedAskerId != null && !selectedThread;
  const activeThread = isOwner
    ? selectedThread
      || (isNewOwnerThread
        ? { asker_id: selectedAskerId, asker_name: initialAskerName, messages: [] }
        : threads[0] || null)
    : threads[0] || null;
  const messages = activeThread?.messages || [];

  useEffect(() => {
    if (listRef.current) {
      listRef.current.scrollTop = listRef.current.scrollHeight;
    }
  }, [messages.length]);

  const handleSend = async (e) => {
    e.preventDefault();
    const clean = text.trim();
    if (!clean || sending || !trip?.id) return;
    if (isOwner && !activeThread?.asker_id) return;

    setSending(true);
    setError('');
    try {
      await api.sendTripInquiry(
        trip.id,
        clean,
        isOwner ? activeThread.asker_id : null,
      );
      setText('');
      await loadThreads();
    } catch (err) {
      setError(err?.message || t('inquiry.send_error'));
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
          </p>
        )}

        {isOwner && threads.length > 0 && (
          <div className="inquiry-thread-tabs" role="tablist">
            {threads.map((th) => (
              <button
                key={th.asker_id}
                type="button"
                role="tab"
                aria-selected={activeThread?.asker_id === th.asker_id}
                className={`inquiry-thread-tab ${activeThread?.asker_id === th.asker_id ? 'active' : ''}`}
                onClick={() => setSelectedAskerId(th.asker_id)}
              >
                {th.asker_name || t('inquiry.passenger_fallback', { id: th.asker_id })}
              </button>
            ))}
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
