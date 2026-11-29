/**
 * Shared Bishkek/Chuy place normalization & catalog lookup matching birge-backend/places.py.
 */
export function normalizePlace(value) {
  return String(value || '')
    .toLowerCase()
    .replace(/ё/g, 'е')
    .replace(/ө/g, 'о')
    .replace(/ү/g, 'у')
    .replace(/ң/g, 'н')
    .replace(/[^a-zа-я0-9]+/g, ' ')
    .trim();
}

export function buildPlaceIndex(places) {
  const index = [];
  for (const place of places || []) {
    if (place?.lat == null || place?.lng == null) continue;
    const coords = [Number(place.lat), Number(place.lng)];
    for (const alias of [place.name, ...(place.aliases || [])]) {
      const key = normalizePlace(alias);
      if (key) index.push([key, coords]);
    }
  }
  return index.sort((a, b) => b[0].length - a[0].length);
}

export function findExactPlaceMatch(places, query) {
  const q = normalizePlace(query);
  if (!q || !Array.isArray(places)) return null;
  for (const place of places) {
    const keys = [place.name, ...(place.aliases || [])].map(normalizePlace);
    if (keys.includes(q) && place.lat != null && place.lng != null) {
      return {
        label: place.name,
        lat: Number(place.lat),
        lng: Number(place.lng),
      };
    }
  }
  return null;
}
