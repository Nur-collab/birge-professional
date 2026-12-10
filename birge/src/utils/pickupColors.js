/**
 * Shared color palette and label helpers for pickup stops and passenger paths.
 */

export const PASSENGER_COLORS = [
  '#2563eb',
  '#9333ea',
  '#0d9488',
  '#ea580c',
  '#db2777',
  '#4f46e5',
];

export function passengerColorByIndex(index) {
  const safe = Number.isFinite(index) && index >= 0 ? index : 0;
  return PASSENGER_COLORS[safe % PASSENGER_COLORS.length];
}

export function buildPassengerColorMap(stops = []) {
  const uids = [];
  for (const stop of stops || []) {
    for (const pax of stop?.passengers || []) {
      const uid = Number(pax?.user_id);
      if (Number.isFinite(uid) && !uids.includes(uid)) {
        uids.push(uid);
      }
    }
  }
  uids.sort((a, b) => a - b);
  const map = new Map();
  uids.forEach((uid, idx) => {
    map.set(uid, passengerColorByIndex(idx));
  });
  return map;
}

export function passengerInitial(name, userId) {
  const clean = String(name || '').trim();
  if (clean) return clean[0].toUpperCase();
  return String(userId || 'П')[0];
}

export function estimateWalkMinutes(meters) {
  const m = Number(meters) || 0;
  if (m <= 0) return 0;
  return Math.max(1, Math.round(m / 80));
}
