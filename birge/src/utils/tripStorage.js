const TRIP_STORAGE_KEY = 'birge_active_trip';

/**
 * Persist active trip scoped to userId when available so switching accounts on
 * the same device never leaks a stale active trip across sessions.
 */
export const saveTrip = (trip, userId = null) => {
  try {
    if (!trip) {
      localStorage.removeItem(TRIP_STORAGE_KEY);
      return;
    }
    if (typeof trip !== 'object' || Array.isArray(trip) || (trip.id == null && trip.trip_id == null)) {
      return;
    }
    const ownerId = userId ?? trip.storageUserId ?? null;
    const persisted = { ...trip, storageUserId: ownerId };
    delete persisted.hydrated;
    localStorage.setItem(TRIP_STORAGE_KEY, JSON.stringify(persisted));
  } catch (_) {
    // localStorage может быть недоступен в приватном режиме.
  }
};

export const loadTrip = (expectedUserId = null) => {
  try {
    const raw = localStorage.getItem(TRIP_STORAGE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    if (
      !parsed
      || typeof parsed !== 'object'
      || Array.isArray(parsed)
      || (parsed.id == null && parsed.trip_id == null)
    ) {
      localStorage.removeItem(TRIP_STORAGE_KEY);
      return null;
    }
    if (expectedUserId != null) {
      const ownerId = parsed.storageUserId;
      if (ownerId == null || Number(ownerId) !== Number(expectedUserId)) {
        localStorage.removeItem(TRIP_STORAGE_KEY);
        return null;
      }
    }
    return parsed;
  } catch {
    return null;
  }
};
