import { authFetch, authFetchWithHeaders, getCurrentUserId, tokenStorage } from './client';

/**
 * @typedef {import('../../types/api').components['schemas']['Trip']} ApiTrip
 * @typedef {ApiTrip & {
 *   from: string,
 *   to: string,
 *   userId: number,
 *   user_id: number,
 *   isDriver: boolean,
 *   driverCarModel: string | null,
 *   driverCarPlate: string | null,
 *   driverCarColor: string | null,
 * }} TripView
 */

/** Seat defaults per role, mirroring the backend trip defaults. */
export const defaultSeats = (role) => (role === 'driver' ? 3 : 1);

/** Matches page size, matching the backend default limit. */
export const MATCH_PAGE_SIZE = 100;
const STATUS_BATCH_SIZE = 50;

/**
 * Attach non-enumerable pagination metadata onto a match array.
 * @template T
 * @param {T[]} list
 * @param {boolean | null | undefined} hasMore
 * @returns {T[]}
 */
export function attachHasMore(list, hasMore) {
  if (typeof hasMore === 'boolean' && Array.isArray(list)) {
    Object.defineProperty(list, 'hasMore', {
      value: hasMore,
      enumerable: false,
      configurable: true,
    });
  }
  return list;
}

/**
 * Read attached pagination metadata from a match array when available.
 * @param {unknown} list
 * @returns {boolean | null}
 */
export function readHasMore(list) {
  if (!Array.isArray(list)) return null;
  const val = Object.getOwnPropertyDescriptor(list, 'hasMore')?.value;
  return typeof val === 'boolean' ? val : null;
}

export const tripsApi = {
  createTrip: async (tripData) => {
    const negotiable = Boolean(tripData.price_negotiable);
    return authFetch('/trips/', {
      method: 'POST',
      body: JSON.stringify({
        role: tripData.role,
        origin: tripData.origin,
        destination: tripData.destination,
        time: tripData.time,
        date: tripData.date || null,
        seats: tripData.seats || defaultSeats(tripData.role),
        price_per_seat: negotiable ? 0 : (tripData.price_per_seat || tripData.price || 0),
        price_negotiable: negotiable,
        ...(tripData.recurrence_days ? { recurrence_days: tripData.recurrence_days } : {}),
        ...(tripData.origin_lat != null ? { origin_lat: tripData.origin_lat } : {}),
        ...(tripData.origin_lng != null ? { origin_lng: tripData.origin_lng } : {}),
        ...(tripData.dest_lat != null ? { dest_lat: tripData.dest_lat } : {}),
        ...(tripData.dest_lng != null ? { dest_lng: tripData.dest_lng } : {}),
      }),
    });
  },

  findMatches: async (_userId, role, origin, destination, time, seats = null, date = null, coords = null, myTripId = null, page = null, options = null) => {
    const requestedSeats = Number(seats);
    const rawLimit = Number(page?.limit);
    const pageLimit = Number.isInteger(rawLimit) && rawLimit >= 1 ? rawLimit : MATCH_PAGE_SIZE;
    const pageOffset = Number(page?.offset);
    const params = new URLSearchParams({
      role,
      origin,
      destination,
      time,
      limit: String(pageLimit),
      ...(Number.isInteger(requestedSeats) && requestedSeats >= 1 ? { seats: String(requestedSeats) } : {}),
      ...(Number.isInteger(myTripId) && myTripId >= 1 ? { my_trip_id: String(myTripId) } : {}),
      ...(date ? { date } : {}),
      ...(coords?.origin_lat != null ? { origin_lat: String(coords.origin_lat) } : {}),
      ...(coords?.origin_lng != null ? { origin_lng: String(coords.origin_lng) } : {}),
      ...(coords?.dest_lat != null ? { dest_lat: String(coords.dest_lat) } : {}),
      ...(coords?.dest_lng != null ? { dest_lng: String(coords.dest_lng) } : {}),
      ...(Number.isInteger(pageOffset) && pageOffset >= 0 ? { offset: String(pageOffset) } : {}),
      ...(options?.poll ? { poll: 'true' } : {}),
    });

    const { data: list, headers } = await authFetchWithHeaders(`/trips/matches?${params.toString()}`);
    if (!Array.isArray(list)) return [];

    const mapped = list.map((t) => ({
      id: t.id,
      trip_id: t.id,
      role: t.role,
      from: t.origin,
      to: t.destination,
      origin: t.origin,
      destination: t.destination,
      origin_lat: t.origin_lat ?? null,
      origin_lng: t.origin_lng ?? null,
      dest_lat: t.dest_lat ?? null,
      dest_lng: t.dest_lng ?? null,
      time: t.time,
      date: t.date || null,
      seats: t.seats || 3,
      seats_taken: t.seats_taken || 0,
      price_per_seat: t.price_per_seat || 0,
      price_negotiable: Boolean(t.price_negotiable),
      match_type: t.match_type || null,
      detour_km: t.detour_km ?? null,
      distance_km: t.distance_km ?? null,
      eta_minutes: t.eta_minutes ?? null,
      userId: t.user?.id || t.user_id,
      user_id: t.user?.id || t.user_id,
      user: {
        id: t.user?.id || t.user_id,
        name: t.user?.name || 'Пользователь',
        photo: t.user?.photo || null,
        trust_rating: t.user?.trust_rating ?? null,
        reviews_count: t.user?.reviews_count,
        is_verified: t.user?.is_verified ?? false,
        car_model: t.user?.car_model || null,
        car_plate: t.user?.car_plate || null,
        car_color: t.user?.car_color || null,
        car_photo: t.user?.car_photo || null,
        bio: t.user?.bio || null,
      },
    }));

    const hasMoreHeader = headers?.get?.('x-has-more');
    if (hasMoreHeader === 'true' || hasMoreHeader === 'false') {
      attachHasMore(mapped, hasMoreHeader === 'true');
    }
    return mapped;
  },

  getMyTrips: async ({ limit = 100, offset = 0, statuses = null } = {}) => {
    const params = new URLSearchParams({
      limit: String(limit),
      offset: String(offset),
    });
    if (statuses) params.set('statuses', statuses);
    return authFetch(`/users/me/trips?${params.toString()}`);
  },

  getFeed: async ({ role = 'all', date = null, limit = 30 } = {}) => {
    const params = new URLSearchParams({ role, limit: String(limit) });
    if (date) params.set('date', date);
    return authFetch(`/trips/feed?${params.toString()}`);
  },

  getActiveTrip: async () => {
    return authFetch('/users/me/active-trip');
  },

  /** @returns {Promise<TripView>} */
  getTrip: async (tripId) => {
    const trip = await authFetch(`/trips/${tripId}`);
    const currentUserId = getCurrentUserId();
    return {
      ...trip,
      from: trip.origin,
      to: trip.destination,
      userId: trip.user_id,
      user_id: trip.user_id,
      isDriver: trip.user_id === currentUserId,
      driverCarModel: trip.user?.car_model || null,
      driverCarPlate: trip.user?.car_plate || null,
      driverCarColor: trip.user?.car_color || null,
    };
  },

  getScheduledTrips: async () => {
    return authFetch('/users/me/scheduled-trips');
  },

  geocodeAddress: async (q, limit = 5) => {
    const params = new URLSearchParams({ q: String(q || ''), limit: String(limit) });
    return authFetch(`/trips/geocode?${params.toString()}`);
  },

  reverseGeocode: async (lat, lng) => {
    const params = new URLSearchParams({ lat: String(lat), lng: String(lng) });
    return authFetch(`/trips/reverse-geocode?${params.toString()}`);
  },

  getRoutePreview: async ({ origin, destination, origin_lat, origin_lng, dest_lat, dest_lng }) => {
    const params = new URLSearchParams();
    if (origin) params.set('origin', origin);
    if (destination) params.set('destination', destination);
    if (origin_lat != null) params.set('origin_lat', String(origin_lat));
    if (origin_lng != null) params.set('origin_lng', String(origin_lng));
    if (dest_lat != null) params.set('dest_lat', String(dest_lat));
    if (dest_lng != null) params.set('dest_lng', String(dest_lng));
    return authFetch(`/trips/route-preview?${params.toString()}`);
  },

  updateTripStatus: async (tripId, status) => {
    return authFetch(`/trips/${tripId}/status`, {
      method: 'PATCH',
      body: JSON.stringify({ status }),
    });
  },

  cancelTrip: async (tripId) => {
    return authFetch(`/trips/${tripId}`, {
      method: 'DELETE',
    });
  },

  cancelScheduledTrip: async (tripId) => tripsApi.cancelTrip(tripId),

  getTripPassengers: async (tripId) => {
    return authFetch(`/trips/${tripId}/passengers`);
  },

  getTripPayment: async (tripId) => {
    return authFetch(`/trips/${tripId}/payment`);
  },

  getTripInquiries: async (tripId, { limit = null, beforeId = null, askerId = null } = {}) => {
    const params = new URLSearchParams();
    if (Number.isInteger(limit) && limit > 0) params.set('limit', String(limit));
    if (Number.isInteger(beforeId) && beforeId > 0) params.set('before_id', String(beforeId));
    if (Number.isInteger(askerId) && askerId > 0) params.set('asker_id', String(askerId));
    const query = params.toString();
    return authFetch(`/trips/${tripId}/inquiries${query ? `?${query}` : ''}`);
  },

  sendTripInquiry: async (tripId, text, askerId = null) => {
    return authFetch(`/trips/${tripId}/inquiries`, {
      method: 'POST',
      body: JSON.stringify({
        text,
        ...(askerId ? { asker_id: Number(askerId) } : {}),
      }),
    });
  },

  updateTripLocation: async (tripId, { lat, lng, accuracy_m = null }) => {
    return authFetch(`/trips/${tripId}/location`, {
      method: 'PUT',
      body: JSON.stringify({
        lat: Number(lat),
        lng: Number(lng),
        ...(accuracy_m != null ? { accuracy_m: Number(accuracy_m) } : {}),
      }),
    });
  },

  getTripLocations: async (tripId) => {
    return authFetch(`/trips/${tripId}/locations`);
  },

  clearTripLocation: async (tripId) => {
    return authFetch(`/trips/${tripId}/location`, { method: 'DELETE' });
  },

  getPickupPlan: async (tripId, radiusM = 350) => {
    return authFetch(`/trips/${tripId}/pickup-plan?radius_m=${encodeURIComponent(String(radiusM))}`);
  },

  // ─── TRIP REQUESTS ────────────────────────────────────────

  sendTripRequest: async (driverTripId, myTripId, driverId) => {
    return authFetch('/trip-requests/', {
      method: 'POST',
      body: JSON.stringify({
        trip_id: Number(driverTripId),
        requester_trip_id: myTripId ? Number(myTripId) : null,
        driver_id: driverId ? Number(driverId) : null,
      }),
    });
  },

  getIncomingRequests: async ({ limit = 50, offset = 0 } = {}) => {
    const params = new URLSearchParams({
      limit: String(limit),
      offset: String(offset),
    });
    return authFetch(`/trip-requests/incoming/?${params.toString()}`);
  },

  respondToRequest: async (requestId, action) => {
    const status = action === 'accept' ? 'accepted' : 'declined';
    return authFetch(`/trip-requests/${requestId}`, {
      method: 'PATCH',
      body: JSON.stringify({ status }),
    });
  },

  checkRequestStatus: async (tripId) => {
    return authFetch(`/trip-requests/status/${tripId}`);
  },

  checkRequestsStatuses: async (tripIds = []) => {
    const cleanIds = [...new Set(
      (tripIds || [])
        .map((id) => Number(id))
        .filter((id) => Number.isInteger(id) && id > 0)
    )];
    if (cleanIds.length === 0) return [];

    const chunks = [];
    for (let i = 0; i < cleanIds.length; i += STATUS_BATCH_SIZE) {
      chunks.push(cleanIds.slice(i, i + STATUS_BATCH_SIZE));
    }
    const pages = await Promise.all(
      chunks.map(async (chunk) => {
        const data = await authFetch(`/trip-requests/statuses?trip_ids=${chunk.join(',')}`);
        return Array.isArray(data?.items) ? data.items : [];
      }),
    );
    return pages.flat();
  },

  subscribeIncomingRequests: (callback) => {
    let active = true;
    const poll = async () => {
      if (!active || !tokenStorage.get()) return;
      try {
        const reqs = await tripsApi.getIncomingRequests();
        if (active && Array.isArray(reqs)) callback(reqs);
      } catch (_) {}
    };

    poll();
    const interval = setInterval(poll, 3500);
    return () => {
      active = false;
      clearInterval(interval);
    };
  },

  subscribeRequestStatus: (tripId, callback) => {
    let active = true;
    const poll = async () => {
      if (!active || !tokenStorage.get()) return;
      try {
        const res = await tripsApi.checkRequestStatus(tripId);
        if (active && res) callback(res);
      } catch (_) {}
    };

    poll();
    const interval = setInterval(poll, 3000);
    return () => {
      active = false;
      clearInterval(interval);
    };
  },
};
