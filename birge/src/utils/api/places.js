import { authFetch } from './client';

// The catalog is static and small; keep it in memory so AddressInput and the
// dashboard hubs disclosure share a single request per session.
let cachedPlaces = null;
let inflight = null;

const isPlace = (row) => Boolean(
  row
  && typeof row.id === 'string'
  && typeof row.name === 'string'
  && Number.isFinite(Number(row.lat))
  && Number.isFinite(Number(row.lng)),
);

export const placesApi = {
  getPlaces: async () => {
    if (cachedPlaces) return cachedPlaces;
    if (inflight) return inflight;

    inflight = authFetch('/geo/places')
      .then((rows) => {
        if (Array.isArray(rows) && rows.every(isPlace)) {
          cachedPlaces = rows;
          return rows;
        }
        return cachedPlaces || [];
      })
      .catch((err) => {
        if (cachedPlaces) return cachedPlaces;
        throw err;
      })
      .finally(() => {
        inflight = null;
      });

    return inflight;
  },

  clearPlacesCache: () => {
    cachedPlaces = null;
    inflight = null;
  },
};
