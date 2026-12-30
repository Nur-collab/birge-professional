import { API_URL, authFetch, getCurrentUserId, tokenStorage } from './client';

const activeChatSockets = new Set();

export function closeActiveChatSocket() {
  for (const sock of [...activeChatSockets]) {
    try { sock.close(); } catch (_) {}
    activeChatSockets.delete(sock);
  }
}

export const chatApi = {
  getTripMessages: async (tripId, { beforeId = null, limit = 100 } = {}) => {
    const params = new URLSearchParams({ limit: String(limit) });
    if (beforeId) params.set('before_id', String(beforeId));
    const msgs = await authFetch(`/trips/${tripId}/messages?${params.toString()}`);
    if (!Array.isArray(msgs)) return [];
    return msgs.map((m) => ({
      id: m.id,
      senderId: m.sender_id,
      senderName: m.sender?.name || 'Пользователь',
      text: m.text,
      time: m.timestamp || '',
    }));
  },

  createWsTicket: async (tripId) => {
    return authFetch(`/trips/${tripId}/ws-ticket`, { method: 'POST' });
  },

  /** @returns {Promise<{ticket: string, expires_in: number}>} */
  createSseTicket: async (stream) => {
    return authFetch(
      `/trip-requests/sse-ticket?stream=${encodeURIComponent(stream)}`,
      { method: 'POST' },
    );
  },

  subscribeTripMessages: (tripId, callback) => {
    let active = true;
    let ws = null;
    let pollInterval = null;
    let reconnectTimer = null;
    let reconnectDelay = 2000;
    let initialHistorySent = false;
    let hasConnectedOnce = false;
    let historyReqSeq = 0;
    let latestAppliedSeq = 0;
    let liveSeq = 0;
    const liveArrivalSeq = new Map();
    const messagesById = new Map();

    const emitSorted = (initial = false) => {
      const sorted = [...messagesById.values()].sort((a, b) => a.id - b.id);
      callback(sorted, { initial });
    };

    const replaceHistory = (list, reqSeq = 0, reqWatermark = 0) => {
      if (!Array.isArray(list)) return;
      if (reqSeq > 0 && reqSeq < latestAppliedSeq) return;
      if (reqSeq > 0) latestAppliedSeq = reqSeq;
      const isInitial = !initialHistorySent;
      const incomingIds = new Set();
      for (const item of list) {
        if (item?.id != null) incomingIds.add(item.id);
      }
      // Preserve only live WS messages that arrived after this history request began.
      // Deleted messages whose arrival <= reqWatermark drop cleanly.
      const keepLive = [...messagesById.values()].filter((existing) => {
        if (existing?.id == null || incomingIds.has(existing.id)) return false;
        const arrival = liveArrivalSeq.get(existing.id);
        return arrival != null && arrival > reqWatermark;
      });
      messagesById.clear();
      for (const item of list) {
        if (item?.id != null) messagesById.set(item.id, item);
      }
      for (const liveItem of keepLive) {
        messagesById.set(liveItem.id, liveItem);
      }
      // Prune arrival marks older than the applied request watermark.
      for (const [id, seq] of [...liveArrivalSeq.entries()]) {
        if (seq <= reqWatermark) liveArrivalSeq.delete(id);
      }
      initialHistorySent = true;
      emitSorted(isInitial);
    };

    const loadHistory = async () => {
      if (!active || !tokenStorage.get()) return;
      const reqSeq = ++historyReqSeq;
      const reqWatermark = liveSeq;
      try {
        const history = await chatApi.getTripMessages(tripId);
        if (active) replaceHistory(history, reqSeq, reqWatermark);
      } catch (_) {}
    };

    const stopPolling = () => {
      if (pollInterval) {
        clearInterval(pollInterval);
        pollInterval = null;
      }
    };

    const startPolling = () => {
      if (pollInterval || !active) return;
      pollInterval = setInterval(async () => {
        if (!active || !tokenStorage.get()) return;
        if (typeof document !== 'undefined' && document.visibilityState === 'hidden') return;
        const reqSeq = ++historyReqSeq;
        const reqWatermark = liveSeq;
        try {
          const fresh = await chatApi.getTripMessages(tripId);
          if (active) replaceHistory(fresh, reqSeq, reqWatermark);
        } catch (err) {
          const st = Number(err?.status);
          if (st === 401 || st === 403 || st === 404) {
            stopPolling();
          }
        }
      }, 6000);
    };

    const withJitter = (baseMs) => Math.round(baseMs * (0.75 + Math.random() * 0.5));

    const scheduleReconnect = () => {
      if (!active) return;
      clearTimeout(reconnectTimer);
      const delay = withJitter(reconnectDelay);
      reconnectDelay = Math.min(reconnectDelay * 2, 30000);
      reconnectTimer = setTimeout(connect, delay);
    };

    const connect = async () => {
      if (!active) return;
      if (!tokenStorage.get()) {
        stopPolling();
        return;
      }
      if (
        (typeof document !== 'undefined' && document.visibilityState === 'hidden')
        || (typeof navigator !== 'undefined' && navigator.onLine === false)
      ) {
        scheduleReconnect();
        return;
      }
      if (typeof WebSocket === 'undefined') {
        startPolling();
        return;
      }
      const userId = getCurrentUserId();
      if (!userId) {
        startPolling();
        scheduleReconnect();
        return;
      }
      try {
        // Use a one-time short-lived WS ticket instead of putting JWT in the URL.
        const ticketData = await chatApi.createWsTicket(tripId);
        if (!active) return;
        if (!ticketData?.ticket) throw new Error('WebSocket ticket is missing');

        const wsUrl = API_URL.replace(/^https:/, 'wss:').replace(/^http:/, 'ws:');
        const socket = new WebSocket(
          `${wsUrl}/ws/chat/${tripId}/${userId}?ticket=${encodeURIComponent(ticketData.ticket)}`
        );
        ws = socket;
        activeChatSockets.add(socket);

        socket.onopen = () => {
          if (!active || ws !== socket) return;
          reconnectDelay = 2000;
          stopPolling();
          if (hasConnectedOnce) {
            // Backfill messages sent while disconnected.
            loadHistory();
          }
          hasConnectedOnce = true;
        };

        socket.onmessage = (event) => {
          if (!active || ws !== socket) return;
          try {
            const payload = JSON.parse(event.data);
            if (payload?.error) return;
            if (payload?.id != null && typeof payload?.text === 'string') {
              liveSeq += 1;
              liveArrivalSeq.set(payload.id, liveSeq);
              messagesById.set(payload.id, {
                id: payload.id,
                senderId: payload.sender_id,
                senderName: payload.sender_name || 'Пользователь',
                text: payload.text,
                time: payload.timestamp || '',
              });
              emitSorted(false);
              return;
            }
          } catch (_) {}
          loadHistory();
        };

        socket.onerror = () => {
          if (!active || ws !== socket) return;
          // Let onclose schedule reconnect; polling kicks in as backup without double-bursting.
        };

        socket.onclose = () => {
          activeChatSockets.delete(socket);
          if (ws !== socket) return;
          ws = null;
          if (active) {
            startPolling();
            scheduleReconnect();
          }
        };
      } catch (err) {
        const st = Number(err?.status);
        if (st === 401 || st === 403 || st === 404) {
          stopPolling();
          return;
        }
        startPolling();
        scheduleReconnect();
      }
    };

    loadHistory();
    connect();

    return () => {
      active = false;
      clearTimeout(reconnectTimer);
      stopPolling();
      if (ws) {
        try { ws.close(); } catch (_) {}
        activeChatSockets.delete(ws);
      }
    };
  },

  sendChatMessage: async (tripId, text) => {
    const trimmed = text?.trim();
    if (!trimmed) return null;
    // Send over REST so the server persists before broadcasting over WS.
    return authFetch(`/trips/${tripId}/messages`, {
      method: 'POST',
      body: JSON.stringify({ text: trimmed }),
    });
  },
};

export const safetyApi = {
  submitReview: async (userId, rating, text, tripId = null) => {
    return authFetch('/reviews/', {
      method: 'POST',
      body: JSON.stringify({
        user_id: Number(userId),
        rating: Number(rating),
        text: text || '',
        ...(tripId ? { trip_id: Number(tripId) } : {}),
      }),
    });
  },

  sendPanic: async (tripId) => {
    return authFetch(`/trips/${tripId}/panic`, { method: 'POST' });
  },

  getVapidPublicKey: async () => {
    return authFetch('/push/vapid-public-key');
  },

  registerPushToken: async (subscription) => {
    if (!subscription?.endpoint || !subscription?.keys?.p256dh || !subscription?.keys?.auth) {
      return { ok: false, subscribed: false };
    }
    return authFetch('/push/subscribe', {
      method: 'POST',
      body: JSON.stringify({
        endpoint: subscription.endpoint,
        keys: {
          p256dh: subscription.keys.p256dh,
          auth: subscription.keys.auth,
        },
      }),
    });
  },

  unregisterPushToken: async (endpoint) => {
    if (!endpoint) return { ok: true, subscribed: false };
    return authFetch('/push/subscribe', {
      method: 'DELETE',
      body: JSON.stringify({ endpoint }),
    });
  },

  registerNativePushToken: async ({ token, platform = 'android' }) => {
    if (!token || typeof token !== 'string') {
      return { ok: false, subscribed: false };
    }
    return authFetch('/push/device', {
      method: 'POST',
      body: JSON.stringify({
        token: token.trim(),
        platform: platform === 'ios' ? 'ios' : 'android',
      }),
    });
  },

  unregisterNativePushToken: async (token) => {
    if (!token || typeof token !== 'string') return { ok: true, subscribed: false };
    return authFetch('/push/device', {
      method: 'DELETE',
      body: JSON.stringify({ token: token.trim() }),
    });
  },
};
