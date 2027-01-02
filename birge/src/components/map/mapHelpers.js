import { escapeHtml } from '../../utils/escapeHtml';
import { normalizePlace } from '../../utils/places';

export const BISHKEK_CENTER_LAT_LNG = [42.8761, 74.6037];
export const STYLE_LIGHT_URL = 'https://tiles.openfreemap.org/styles/liberty';
export const STYLE_DARK_URL = 'https://tiles.openfreemap.org/styles/fiord';
export const ROUTE_SOURCE_ID = 'birge-route-source';
export const ROUTE_CASING_LAYER_ID = 'birge-route-casing';
export const ROUTE_LINE_LAYER_ID = 'birge-route-line';
export const WALK_SOURCE_ID = 'birge-walk-source';
export const WALK_LINE_LAYER_ID = 'birge-walk-line';
export const DEFAULT_FIT_TOP_LEFT = [34, 42];
export const DEFAULT_FIT_BOTTOM_RIGHT = [44, 58];
export const NOOP_ROUTE_INFO = (_info) => {};

export function geocodeOffline(locationStr, placeIndex) {
  if (!locationStr || !placeIndex?.length) return null;
  const query = normalizePlace(locationStr);
  if (!query) return null;
  const exact = placeIndex.find(([alias]) => alias === query);
  if (exact) return exact[1];
  for (const [alias, coords] of placeIndex) {
    if (query.includes(alias)) return coords;
  }
  return null;
}

export function estimateOfflineRoute(a, b) {
  const toRad = (deg) => (deg * Math.PI) / 180;
  const dLat = toRad(b[0] - a[0]);
  const dLng = toRad(b[1] - a[1]);
  const h =
    Math.sin(dLat / 2) ** 2 +
    Math.cos(toRad(a[0])) * Math.cos(toRad(b[0])) * Math.sin(dLng / 2) ** 2;
  const straightKm = 6371 * 2 * Math.asin(Math.sqrt(h));
  const roadKm = Math.round(Math.max(0.4, straightKm * 1.35) * 10) / 10;
  const etaMinutes = Math.max(3, Math.round((roadKm / 26) * 60));
  return {
    distance_km: roadKm,
    eta_minutes: etaMinutes,
    geometry: [a, b],
    source: 'offline_fallback',
  };
}

/**
 * Convert a [lat, lng] pair into MapLibre [lng, lat] order.
 * @param {[number, number] | number[]} latLng
 * @returns {[number, number]}
 */
export function toLngLat(latLng) {
  return [Number(latLng[1]), Number(latLng[0])];
}

export function isDarkThemeActive() {
  return typeof document !== 'undefined' && document.documentElement.getAttribute('data-theme') === 'dark';
}

export function supportsWebGL() {
  if (typeof window === 'undefined' || typeof document === 'undefined') return false;
  if (window.__BIRGE_FORCE_WEBGL_MAP__ === true) return true;
  if (typeof WebGLRenderingContext === 'undefined') return false;
  try {
    const canvas = document.createElement('canvas');
    return Boolean(canvas.getContext('webgl2') || canvas.getContext('webgl'));
  } catch {
    return false;
  }
}

export function buildPinElement(fill, label, { size = 28, fontSize = 11, opacity = 1 } = {}) {
  const wrapper = document.createElement('div');
  wrapper.className = 'birge-map-pin-el';
  wrapper.style.opacity = String(opacity);
  wrapper.innerHTML = `<svg width="${size}" height="${size}" viewBox="0 0 28 28" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">
    <circle cx="14" cy="14" r="11" fill="${fill}" stroke="#ffffff" stroke-width="3" />
    <text x="14" y="18" text-anchor="middle" fill="#ffffff" font-size="${fontSize}" font-weight="800" font-family="system-ui,sans-serif">${escapeHtml(label)}</text>
  </svg>`;
  return wrapper;
}

export function approxDistanceM(lat1, lng1, lat2, lng2) {
  const dLat = (lat2 - lat1) * 111320;
  const dLng = (lng2 - lng1) * 111320 * Math.cos((lat1 * Math.PI) / 180);
  return Math.hypot(dLat, dLng);
}

export function buildPickupSignature(pickupStops) {
  return JSON.stringify(
    (pickupStops || []).map((s) => [
      s?.index,
      s?.lat,
      s?.lng,
      s?.route_lat,
      s?.route_lng,
      s?.driver_shift_m,
      s?.label,
      (s?.passengers || []).map((p) => [
        p?.user_id,
        p?.walk_distance_m,
        p?.dropoff_walk_m,
        p?.origin_lat,
        p?.origin_lng,
        p?.pickup_lat,
        p?.pickup_lng,
        p?.dropoff_lat,
        p?.dropoff_lng,
      ]),
    ]),
  );
}
