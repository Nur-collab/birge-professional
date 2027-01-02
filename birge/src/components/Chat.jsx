import React, { useState, useEffect, useLayoutEffect, useRef } from 'react';
import { Send } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { api } from '../utils/api';
import { showSystemNotificationSafely } from '../utils/platform';
import './Chat.css';

export default function Chat({
  tripId,
  currentUser,
  partnerName,
  onNewMessage,
  draftText = '',
  onDraftApplied = null,
}) {
  const { t } = useTranslation();
  const defaultPartnerName = partnerName || t('matches.passenger');
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState('');
  const [sending, setSending] = useState(false);
  const [sendError, setSendError] = useState('');
  const [hasOlder, setHasOlder] = useState(true);
  const [loadingOlder, setLoadingOlder] = useState(false);
  const messagesContainerRef = useRef(null);
  const inputRef = useRef(null);
  const seenMessageIdsRef = useRef(new Set());
  const historyInitializedRef = useRef(false);
  const olderExhaustedRef = useRef(false);
  const pendingOlderScrollRef = useRef(null);
  const isNearBottomRef = useRef(true);
  const justSentRef = useRef(false);
  const sendingRef = useRef(false);
  const tripIdRef = useRef(tripId);
  tripIdRef.current = tripId;
  const tRef = useRef(t);
  tRef.current = t;
  const onNewMessageRef = useRef(onNewMessage);
  const currentUserId = currentUser?.id;

  useEffect(() => {
    onNewMessageRef.current = onNewMessage;
  }, [onNewMessage]);

  const mergeMessages = (incoming, previous = []) => {
    const byId = new Map(previous.map((msg) => [msg.id, msg]));
    for (const msg of incoming) {
      if (msg?.id != null) byId.set(msg.id, msg);
    }
    const sorted = [...byId.values()].sort((a, b) => a.id - b.id);
    if (
      sorted.length === previous.length
      && sorted.every((m, idx) => (
        m.id === previous[idx]?.id
        && m.text === previous[idx]?.text
        && m.time === previous[idx]?.time
      ))
    ) {
      return previous;
    }
    return sorted;
  };

  useEffect(() => {
    if (!currentUserId || !tripId) return undefined;

    seenMessageIdsRef.current = new Set();
    historyInitializedRef.current = false;
    olderExhaustedRef.current = false;
    pendingOlderScrollRef.current = null;
    justSentRef.current = false;
    sendingRef.current = false;
    isNearBottomRef.current = true;
    setMessages([]);
    setInput('');
    setSendError('');
    setSending(false);
    setLoadingOlder(false);
    setHasOlder(true);
    const unsubscribe = api.subscribeTripMessages(tripId, (msgs, meta = {}) => {
      const unseen = [];
      for (const msg of msgs) {
        if (msg?.id == null || seenMessageIdsRef.current.has(msg.id)) continue;
        seenMessageIdsRef.current.add(msg.id);
        unseen.push(msg);
      }
      setMessages((prev) => mergeMessages(msgs, prev));

      const isInitialBatch = meta.initial === true
        || (meta.initial === undefined && !historyInitializedRef.current);
      historyInitializedRef.current = true;
      if (isInitialBatch) {
        return;
      }

      // Compare by message id rather than batch length: the subscription sends
      // a capped latest page, so its length can stay at 100 while messages arrive.
      const newMsgs = unseen.filter((msg) => msg.senderId !== currentUserId);
      if (newMsgs.length > 0) {
        const last = newMsgs[newMsgs.length - 1];
        onNewMessageRef.current?.(last);
        if (typeof document === 'undefined' || document.visibilityState === 'hidden') {
          showSystemNotificationSafely(
            tRef.current('chat.new_message_from', { name: last.senderName }),
            { body: last.text },
          );
        }
      }
    });

    return () => unsubscribe();
  }, [tripId, currentUserId]);

  useEffect(() => {
    if (!draftText) return;
    setInput((prev) => {
      const trimmed = prev.trim();
      if (!trimmed) return draftText;
      if (trimmed.startsWith(draftText.trim())) return prev;
      return `${draftText}${prev}`;
    });
    inputRef.current?.focus?.({ preventScroll: true });
    onDraftApplied?.();
  }, [draftText, onDraftApplied]);

  useEffect(() => {
    if (olderExhaustedRef.current || !historyInitializedRef.current) return;
    if (justSentRef.current) return;
    setHasOlder(messages.length >= 100);
  }, [messages.length]);

  useLayoutEffect(() => {
    const container = messagesContainerRef.current;
    if (!container) return;
    const pending = pendingOlderScrollRef.current;
    if (pending) {
      if (pending.tripId !== tripId) {
        pendingOlderScrollRef.current = null;
      } else if (messages[0]?.id !== pending.prevFirstId) {
        container.scrollTop = pending.top + (container.scrollHeight - pending.height);
        pendingOlderScrollRef.current = null;
        return;
      } else {
        // An incoming message at the bottom updated `messages` before `older` arrived.
        return;
      }
    }
    if (isNearBottomRef.current || justSentRef.current) {
      container.scrollTop = container.scrollHeight;
      justSentRef.current = false;
    }
  }, [messages, tripId]);

  if (!currentUser || !tripId) return null;

  const loadOlder = async () => {
    const activeTripId = tripId;
    const oldestId = messages[0]?.id;
    if (!oldestId || loadingOlder || !hasOlder) return;
    setLoadingOlder(true);
    try {
      const older = await api.getTripMessages(activeTripId, {
        beforeId: oldestId,
        limit: 50,
      });
      if (tripIdRef.current !== activeTripId) return;
      if (older.length < 50) {
        olderExhaustedRef.current = true;
        setHasOlder(false);
      }
      if (older.length > 0) {
        const container = messagesContainerRef.current;
        if (container) {
          pendingOlderScrollRef.current = {
            tripId: activeTripId,
            prevFirstId: oldestId,
            top: container.scrollTop,
            height: container.scrollHeight,
          };
        }
        // These messages are already visible; a later poll that includes them
        // in the latest page must not notify the user a second time.
        for (const msg of older) {
          if (msg?.id != null) seenMessageIdsRef.current.add(msg.id);
        }
        setMessages((prev) => mergeMessages(older, prev));
      } else {
        pendingOlderScrollRef.current = null;
      }
    } catch (_) {
      if (tripIdRef.current === activeTripId) {
        pendingOlderScrollRef.current = null;
      }
    } finally {
      if (tripIdRef.current === activeTripId) {
        setLoadingOlder(false);
      }
    }
  };

  const sendMessage = async (e) => {
    e.preventDefault();
    const text = input.trim();
    if (!text || sendingRef.current) return;
    const activeTripId = tripId;
    sendingRef.current = true;
    setSending(true);
    setSendError('');
    setInput('');
    try {
      justSentRef.current = true;
      const created = await api.sendChatMessage(activeTripId, text);
      if (tripIdRef.current !== activeTripId) return;
      if (created?.id != null) {
        const nextMsg = {
          id: created.id,
          senderId: created.sender_id ?? currentUser.id,
          senderName: created.sender?.name || currentUser.name || t('feed.anonymous'),
          text: created.text ?? text,
          time: created.timestamp || '',
        };
        setMessages((prev) => (
          prev.some((m) => m.id === nextMsg.id) ? prev : [...prev, nextMsg]
        ));
      }
    } catch {
      justSentRef.current = false;
      if (tripIdRef.current !== activeTripId) return;
      // Restore text only if the user has not started typing a new draft.
      setInput((prev) => (prev ? prev : text));
      setSendError(t('chat.send_error'));
    } finally {
      sendingRef.current = false;
      if (tripIdRef.current === activeTripId) setSending(false);
    }
  };

  return (
    <div className={`chat glass-panel${messages.length === 0 ? ' is-empty' : ''}`}>
      <div
        className="chat-messages"
        ref={messagesContainerRef}
        role="log"
        aria-live="polite"
        aria-label={t('trip.chat')}
        onScroll={(e) => {
          const el = e.currentTarget;
          isNearBottomRef.current = (el.scrollHeight - el.scrollTop - el.clientHeight) < 80;
        }}
      >
        {hasOlder && messages.length > 0 && (
          <button
            type="button"
            className="chat-load-older"
            onClick={loadOlder}
            disabled={loadingOlder}
          >
            {loadingOlder ? t('trip.loading_older') : t('trip.load_older')}
          </button>
        )}
        {messages.length === 0 ? (
          <div className="chat-empty">{t('trip.chat_empty_hint')}</div>
        ) : (
          messages.map((msg) => {
            const isMe = msg.senderId === currentUser.id;
            return (
              <div key={msg.id} className={`message ${isMe ? 'message-sent' : 'message-received'}`}>
                {!isMe && <span className="message-sender">{msg.senderName || defaultPartnerName}</span>}
                <div className="message-bubble">{msg.text}</div>
                <span className="message-time">{msg.time}</span>
              </div>
            );
          })
        )}
      </div>

      {sendError && (
        <p role="alert" style={{ margin: '0 10px 6px', fontSize: '0.76rem', color: 'var(--danger)' }}>
          {sendError}
        </p>
      )}

      <form className="chat-input-area" onSubmit={sendMessage}>
        <input
          ref={inputRef}
          type="text"
          aria-label={t('trip.type_message')}
          value={input}
          onChange={(e) => {
            if (sendError) setSendError('');
            setInput(e.target.value);
          }}
          placeholder={t('trip.type_message')}
          className="chat-input"
          disabled={sending}
        />
        <button type="submit" className="chat-send-btn" disabled={!input.trim() || sending} aria-label={t('trip.send')}>
          <Send size={18} aria-hidden="true" />
        </button>
      </form>

    </div>
  );
}
