const storageKey = (userId) => `birge_match_request_ids:${userId}`;

export const loadMatchRequestIds = (userId, tripId) => {
  if (userId == null || tripId == null) return [];
  try {
    const stored = JSON.parse(localStorage.getItem(storageKey(userId)));
    if (stored?.tripId !== tripId || !Array.isArray(stored.ids)) return [];
    return [...new Set(stored.ids.filter((id) => Number.isInteger(id) && id > 0))];
  } catch {
    return [];
  }
};

export const saveMatchRequestIds = (userId, tripId, tripIds) => {
  if (userId == null || tripId == null) return;
  try {
    const ids = [...new Set(tripIds)];
    if (ids.length === 0) {
      localStorage.removeItem(storageKey(userId));
      return;
    }
    localStorage.setItem(storageKey(userId), JSON.stringify({ tripId, ids }));
  } catch {
    // localStorage can be unavailable in private mode.
  }
};

export const clearMatchRequestIds = (userId) => {
  if (userId == null) return;
  try {
    localStorage.removeItem(storageKey(userId));
  } catch {
    // localStorage can be unavailable in private mode.
  }
};
