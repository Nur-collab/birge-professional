import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { LngLatBounds, Map as MapLibreMap, Marker, NavigationControl, Popup, setWorkerUrl } from 'maplibre-gl';
import maplibreWorkerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?url';
import 'maplibre-gl/dist/maplibre-gl.css';
import { LocateFixed } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { api, tokenStorage } from '../utils/api';
import { escapeHtml } from '../utils/escapeHtml';
import { buildPlaceIndex, normalizePlace } from '../utils/places';
import './RealMap.css';

// Configure self-contained ESM worker asset so Vite/PWA/Capacitor builds resolve it from same-origin.
if (typeof setWorkerUrl === 'function' && maplibreWorkerUrl) {
  setWorkerUrl(maplibreWorkerUrl);
}

const BISHKEK_CENTER_LAT_LNG = [42.8761, 74.6037];
const STYLE_LIGHT_URL = 'https://tiles.openfreemap.org/styles/liberty';
const STYLE_DARK_URL = 'https://tiles.openfreemap.org/styles/dark';
const ROUTE_SOURCE_ID = 'birge-route-source';
const ROUTE_CASING_LAYER_ID = 'birge-route-casing';
const ROUTE_LINE_LAYER_ID = 'birge-route-line';
const DEFAULT_FIT_TOP_LEFT = [28, 36];
const DEFAULT_FIT_BOTTOM_RIGHT = [28, 28];
const NOOP_ROUTE_INFO = (_info) => {};

function geocodeOffline(locationStr, placeIndex) {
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

function estimateOfflineRoute(a, b) {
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
 * @param {any[]} latLng
 * @returns {[number, number]}
 */
function toLngLat(latLng) {
  return [Number(latLng[1]), Number(latLng[0])];
}

function isDarkThemeActive() {
  return typeof document !== 'undefined' && document.documentElement.getAttribute('data-theme') === 'dark';
}

function supportsWebGL() {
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

function buildPinElement(fill, label) {
  const wrapper = document.createElement('div');
  wrapper.className = 'birge-map-pin-el';
  wrapper.innerHTML = `<svg width="28" height="28" viewBox="0 0 28 28" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">
    <circle cx="14" cy="14" r="11" fill="${fill}" stroke="#ffffff" stroke-width="3" />
    <text x="14" y="18" text-anchor="middle" fill="#ffffff" font-size="11" font-weight="800" font-family="system-ui,sans-serif">${escapeHtml(label)}</text>
  </svg>`;
  return wrapper;
}

export default function RealMap({
  from = '',
  to = '',
  fromCoords = null,
  toCoords = null,
  height = '250px',
  showUserOnly = false,
  borderRadius = '12px',
  framed = true,
  showLegend = true,
  showEtaPill = true,
  showFallbackRoute = true,
  zoomPosition = 'top-right',
  fitPaddingTopLeft = DEFAULT_FIT_TOP_LEFT,
  fitPaddingBottomRight = DEFAULT_FIT_BOTTOM_RIGHT,
  isOverlayPreview = false,
  liveMarkers = [],
  pickupStops = [],
  interactive = false,
  pickedPoint = null,
  pickLabel = 'A',
  initialCenter = null,
  initialZoom = 12,
  focusPoint = null,
  showRecenter = true,
  onPickPoint = null,
  onRouteInfo = NOOP_ROUTE_INFO,
}) {
  const { t } = useTranslation();
  const containerRef = useRef(null);
  const mapRef = useRef(null);
  const userMarkerRef = useRef(null);
  const routeMarkersRef = useRef([]);
  const liveMarkersRef = useRef([]);
  const pickupMarkersRef = useRef([]);
  const routeDrawStateRef = useRef(null);
  const previewInFlightRef = useRef(null);
  const boundsCoordsRef = useRef(null);
  const appliedThemeRef = useRef(null);
  const pickMarkerRef = useRef(null);
  const onRouteInfoRef = useRef(onRouteInfo);
  const onPickPointRef = useRef(onPickPoint);
  const initialViewRef = useRef({ center: initialCenter, zoom: initialZoom });
  const [userLocation, setUserLocation] = useState(null);
  const [routeMeta, setRouteMeta] = useState(null);
  const [isDark, setIsDark] = useState(isDarkThemeActive);
  const webglSupported = useMemo(() => supportsWebGL(), []);
  const [placeIndex, setPlaceIndex] = useState(null);
  const [catalogReady, setCatalogReady] = useState(false);

  const resolvedZoomPos = zoomPosition === 'topright' ? 'top-right' : zoomPosition === 'topleft' ? 'top-left' : zoomPosition;

  useEffect(() => {
    onRouteInfoRef.current = onRouteInfo;
  }, [onRouteInfo]);

  useEffect(() => {
    onPickPointRef.current = onPickPoint;
  }, [onPickPoint]);

  useEffect(() => {
    if (typeof MutationObserver === 'undefined' || typeof document === 'undefined') return undefined;
    const observer = new MutationObserver(() => {
      setIsDark(isDarkThemeActive());
    });
    observer.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    if (!navigator?.geolocation) return;
    navigator.geolocation.getCurrentPosition(
      (pos) => setUserLocation([pos.coords.latitude, pos.coords.longitude]),
      () => {},
      { timeout: 5000 }
    );
  }, []);

  useEffect(() => {
    let cancelled = false;
    if (!tokenStorage.get() || typeof api.getPlaces !== 'function') {
      setCatalogReady(true);
      return undefined;
    }
    api.getPlaces()
      .then((rows) => {
        if (!cancelled && Array.isArray(rows)) setPlaceIndex(buildPlaceIndex(rows));
      })
      .catch(() => {})
      .finally(() => {
        if (!cancelled) setCatalogReady(true);
      });
    return () => { cancelled = true; };
  }, []);

  const fitCurrentBounds = useCallback((duration = 250) => {
    const map = mapRef.current;
    const coords = boundsCoordsRef.current;
    if (!map || !Array.isArray(coords) || coords.length === 0) return;

    const bounds = coords.reduce(
      (acc, lngLat) => acc.extend(lngLat),
      new LngLatBounds(coords[0], coords[0])
    );
    try {
      map.resize();
    } catch {
      // Ignore layout measurement edge cases in detached containers.
    }
    map.fitBounds(bounds, {
      padding: {
        top: fitPaddingTopLeft[1] ?? 36,
        left: fitPaddingTopLeft[0] ?? 28,
        bottom: fitPaddingBottomRight[1] ?? 28,
        right: fitPaddingBottomRight[0] ?? 28,
      },
      maxZoom: 15,
      duration,
    });
  }, [fitPaddingTopLeft, fitPaddingBottomRight]);

  const applyRouteOnMap = useCallback((map, state) => {
    if (!map || !state) return;

    routeMarkersRef.current.forEach((m) => m.remove());
    routeMarkersRef.current = [];

    if (showUserOnly) {
      boundsCoordsRef.current = null;
      return;
    }

    const { aCoords, bCoords, preview, fromLabel, toLabel, fromPrefix, toPrefix } = state;
    const rawGeometry = Array.isArray(preview?.geometry) && preview.geometry.length >= 2
      ? preview.geometry
      : [aCoords, bCoords];
    const lineCoords = rawGeometry.map(toLngLat);
    const isEstimated = !preview || preview.source !== 'osrm';
    const showLine = !isEstimated || showFallbackRoute;

    const applyGeoJson = () => {
      if (!mapRef.current) return;
      const geojson = {
        type: 'Feature',
        geometry: {
          type: 'LineString',
          coordinates: showLine ? lineCoords : [],
        },
      };

      const existingSource = map.getSource(ROUTE_SOURCE_ID);
      if (existingSource) {
        existingSource.setData(geojson);
      } else {
        map.addSource(ROUTE_SOURCE_ID, { type: 'geojson', data: geojson });
        map.addLayer({
          id: ROUTE_CASING_LAYER_ID,
          type: 'line',
          source: ROUTE_SOURCE_ID,
          layout: { 'line-cap': 'round', 'line-join': 'round' },
          paint: {
            'line-color': '#ffffff',
            'line-width': isEstimated ? 6 : 8,
            'line-opacity': isEstimated ? 0.55 : 0.9,
          },
        });
        map.addLayer({
          id: ROUTE_LINE_LAYER_ID,
          type: 'line',
          source: ROUTE_SOURCE_ID,
          layout: { 'line-cap': 'round', 'line-join': 'round' },
          paint: {
            'line-color': '#0F6B57',
            'line-width': isEstimated ? 3.5 : 5,
            'line-opacity': isEstimated ? 0.72 : 0.96,
            ...(isEstimated ? { 'line-dasharray': [2, 2] } : {}),
          },
        });
      }
    };

    if (map.isStyleLoaded?.()) {
      applyGeoJson();
    } else {
      map.once('style.load', applyGeoJson);
    }

    const markerA = new Marker({ element: buildPinElement('#0F6B57', 'A') })
      .setLngLat(toLngLat(aCoords))
      .setPopup(new Popup({ offset: 18 }).setHTML(`<b>${escapeHtml(fromPrefix)}:</b> ${escapeHtml(fromLabel)}`))
      .addTo(map);

    const markerB = new Marker({ element: buildPinElement('#dc2626', 'B') })
      .setLngLat(toLngLat(bCoords))
      .setPopup(new Popup({ offset: 18 }).setHTML(`<b>${escapeHtml(toPrefix)}:</b> ${escapeHtml(toLabel)}`))
      .addTo(map);

    routeMarkersRef.current = [markerA, markerB];
    boundsCoordsRef.current = lineCoords;
  }, [showUserOnly, showFallbackRoute]);

  // Initialize MapLibre GL map once.
  useEffect(() => {
    const el = containerRef.current;
    if (!el || mapRef.current || !supportsWebGL()) return;

    const initialDark = isDarkThemeActive();
    let map;
    try {
      map = new MapLibreMap({
        container: el,
        style: initialDark ? STYLE_DARK_URL : STYLE_LIGHT_URL,
        center: toLngLat(
          initialViewRef.current.center
            ? [initialViewRef.current.center.lat, initialViewRef.current.center.lng]
            : BISHKEK_CENTER_LAT_LNG,
        ),
        zoom: initialViewRef.current.zoom || 12,
        attributionControl: { compact: true },
        pitchWithRotate: false,
        dragRotate: false,
      });
      map.addControl(
        new NavigationControl({ showCompass: false }),
        /** @type {import('maplibre-gl').ControlPosition} */ (resolvedZoomPos),
      );
    } catch {
      return;
    }

    appliedThemeRef.current = initialDark;

    map.on('style.load', () => {
      if (routeDrawStateRef.current) {
        applyRouteOnMap(map, routeDrawStateRef.current);
      }
    });

    mapRef.current = map;

    return () => {
      userMarkerRef.current?.remove();
      userMarkerRef.current = null;
      routeMarkersRef.current.forEach((m) => m.remove());
      routeMarkersRef.current = [];
      liveMarkersRef.current.forEach((m) => m.remove());
      liveMarkersRef.current = [];
      pickupMarkersRef.current.forEach((m) => m.remove());
      pickupMarkersRef.current = [];
      pickMarkerRef.current?.remove();
      pickMarkerRef.current = null;
      appliedThemeRef.current = null;
      map.remove();
      mapRef.current = null;
    };
  }, [resolvedZoomPos, applyRouteOnMap]);

  // Switch light/dark vector style only when theme actually toggles.
  useEffect(() => {
    const map = mapRef.current;
    if (!map || appliedThemeRef.current === isDark) return;
    appliedThemeRef.current = isDark;
    map.setStyle(isDark ? STYLE_DARK_URL : STYLE_LIGHT_URL);
  }, [isDark]);

  // Picker mode: a tap reports its coordinates and the parent reverse-geocodes them.
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !interactive) return undefined;
    const canvas = map.getCanvas();
    const previousCursor = canvas.style.cursor;
    canvas.style.cursor = 'crosshair';
    const handleClick = (event) => {
      onPickPointRef.current?.({ lat: event.lngLat.lat, lng: event.lngLat.lng });
    };
    map.on('click', handleClick);
    return () => {
      map.off('click', handleClick);
      canvas.style.cursor = previousCursor;
    };
  }, [interactive]);

  // Selected picker point marker, independent of the route layers.
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !interactive) return;
    if (!pickedPoint) {
      pickMarkerRef.current?.remove();
      pickMarkerRef.current = null;
      return;
    }
    const lngLat = toLngLat([Number(pickedPoint.lat), Number(pickedPoint.lng)]);
    if (pickMarkerRef.current) {
      pickMarkerRef.current.setLngLat(lngLat);
    } else {
      pickMarkerRef.current = new Marker({ element: buildPinElement('#0F6B57', pickLabel) })
        .setLngLat(lngLat)
        .addTo(map);
    }
  }, [interactive, pickedPoint, pickLabel]);

  // Explicit recenter request (for example the "my location" button).
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !focusPoint) return;
    map.easeTo({
      center: toLngLat([Number(focusPoint.lat), Number(focusPoint.lng)]),
      zoom: Math.max(map.getZoom(), 15),
      duration: 400,
    });
  }, [focusPoint]);

  // Isolated user GPS marker update: never resets route polyline or triggers route-preview API.
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !userLocation) return;

    const lngLat = toLngLat(userLocation);
    if (userMarkerRef.current) {
      userMarkerRef.current.setLngLat(lngLat);
    } else {
      const dot = document.createElement('div');
      dot.className = 'birge-map-user-dot';
      dot.setAttribute('aria-label', t('map.you_here'));
      userMarkerRef.current = new Marker({ element: dot })
        .setLngLat(lngLat)
        .addTo(map);
    }

    if (showUserOnly) {
      map.jumpTo({ center: lngLat, zoom: 13 });
    }
  }, [userLocation, showUserOnly, t]);

  // Isolated participant live-location markers (driver + companions).
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;

    liveMarkersRef.current.forEach((m) => m.remove());
    liveMarkersRef.current = [];

    for (const item of liveMarkers || []) {
      if (item?.lat == null || item?.lng == null) continue;
      const isDrv = item.role === 'driver';
      const el = buildPinElement(isDrv ? '#0f766e' : '#2563eb', isDrv ? 'Д' : 'П');
      const roleLabel = isDrv ? t('trip.live_driver_label') : t('trip.live_passenger_label');
      const safeName = escapeHtml(item.name || roleLabel);
      const marker = new Marker({ element: el })
        .setLngLat(toLngLat([Number(item.lat), Number(item.lng)]))
        .setPopup(
          new Popup({ offset: 14, closeButton: false }).setHTML(
            `<div class="birge-map-popup"><strong>${safeName}</strong><br/>${escapeHtml(roleLabel)}</div>`
          )
        )
        .addTo(map);
      liveMarkersRef.current.push(marker);
    }
  }, [liveMarkers, t]);

  // Isolated pickup meeting-point markers (amber numbered pins).
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;

    pickupMarkersRef.current.forEach((m) => m.remove());
    pickupMarkersRef.current = [];

    for (const stop of pickupStops || []) {
      if (stop?.lat == null || stop?.lng == null) continue;
      const el = buildPinElement('#d97706', String(stop.index || '★'));
      const names = (stop.passengers || []).map((p) => p.name || `#${p.user_id}`).join(', ');
      const marker = new Marker({ element: el })
        .setLngLat(toLngLat([Number(stop.lat), Number(stop.lng)]))
        .setPopup(
          new Popup({ offset: 14, closeButton: false }).setHTML(
            `<div class="birge-map-popup"><strong>${escapeHtml(stop.label || '')}</strong>${names ? `<br/>${escapeHtml(names)}` : ''}</div>`
          )
        )
        .addTo(map);
      pickupMarkersRef.current.push(marker);
    }
  }, [pickupStops]);

  // Resolve coordinates from explicit props or the catalog. While the catalog
  // is loading we deliberately draw nothing instead of jumping from defaults.
  const routeCoords = useMemo(() => {
    if (showUserOnly) return null;
    const a = fromCoords || (placeIndex ? geocodeOffline(from, placeIndex) : null);
    const b = toCoords || (placeIndex ? geocodeOffline(to, placeIndex) : null);
    return a && b ? [a, b] : null;
  }, [from, to, fromCoords, toCoords, placeIndex, showUserOnly]);
  const routeKey = routeCoords
    ? `${routeCoords[0][0]},${routeCoords[0][1]}|${routeCoords[1][0]},${routeCoords[1][1]}`
    : '';
  // Stays false once coordinates are known, so catalog completion cannot
  // re-trigger the route effect (and the preview request) a second time.
  const waitingForCatalog = !routeCoords && !catalogReady;

  // Resolve route preview and draw markers/polyline (independent of userLocation).
  useEffect(() => {
    let cancelled = false;

    const clearRoute = () => {
      routeDrawStateRef.current = null;
      routeMarkersRef.current.forEach((marker) => marker.remove());
      routeMarkersRef.current = [];
      const source = mapRef.current?.getSource?.(ROUTE_SOURCE_ID);
      if (source?.setData) {
        source.setData({ type: 'Feature', geometry: { type: 'LineString', coordinates: [] } });
      }
      setRouteMeta(null);
      onRouteInfoRef.current?.(null);
    };

    const updateRouteState = (aCoords, bCoords, preview, duration = 0) => {
      if (cancelled) return;
      const state = {
        aCoords,
        bCoords,
        preview,
        fromLabel: from || '—',
        toLabel: to || '—',
        fromPrefix: t('search.from'),
        toPrefix: t('search.to'),
      };
      routeDrawStateRef.current = state;
      if (mapRef.current) {
        applyRouteOnMap(mapRef.current, state);
        fitCurrentBounds(duration);
      }
    };

    if (showUserOnly) {
      setRouteMeta(null);
      onRouteInfoRef.current?.(null);
      return;
    }

    const hasOrigin = Boolean(from || fromCoords);
    const hasDestination = Boolean(to || toCoords);
    if (!hasOrigin || !hasDestination) {
      clearRoute();
      return;
    }

    // Unknown text needs the catalog before we can decide whether to draw;
    // explicit coordinates are always authoritative.
    if (waitingForCatalog) return;

    if (routeCoords) {
      const offlinePreview = estimateOfflineRoute(routeCoords[0], routeCoords[1]);
      updateRouteState(routeCoords[0], routeCoords[1], offlinePreview, 0);
      setRouteMeta(offlinePreview);
      onRouteInfoRef.current?.(offlinePreview);
    } else {
      // No local match: leave the map empty and let the server resolve a custom
      // address instead of drawing a fake default route.
      clearRoute();
    }

    if (!tokenStorage.get() || typeof api.getRoutePreview !== 'function') {
      return;
    }

    const requestKey = routeKey || `${from}|${to}|${fromCoords}|${toCoords}`;
    let request = previewInFlightRef.current;
    if (!request || request.key !== requestKey) {
      const promise = api.getRoutePreview({
        origin: from,
        destination: to,
        origin_lat: fromCoords?.[0],
        origin_lng: fromCoords?.[1],
        dest_lat: toCoords?.[0],
        dest_lng: toCoords?.[1],
      });
      request = { key: requestKey, promise };
      previewInFlightRef.current = request;
      promise.catch(() => {}).then(() => {
        if (previewInFlightRef.current === request) previewInFlightRef.current = null;
      });
    }

    request.promise
      .then((remote) => {
        if (cancelled || !remote) return;
        const resolvedA = [remote.origin_lat, remote.origin_lng];
        const resolvedB = [remote.dest_lat, remote.dest_lng];
        updateRouteState(resolvedA, resolvedB, remote, 0);
        setRouteMeta(remote);
        onRouteInfoRef.current?.(remote);
      })
      .catch(() => {
        // Offline fallback (when available) is already displayed.
      });

    return () => {
      cancelled = true;
    };
  }, [from, to, fromCoords, toCoords, showUserOnly, routeKey, routeCoords, waitingForCatalog, applyRouteOnMap, fitCurrentBounds, t]);

  return (
    <div
      className="birge-real-map-wrap"
      style={{
        height,
        borderRadius,
        border: framed ? '1px solid var(--border-subtle)' : 'none',
      }}
    >
      <div className="birge-real-map-canvas" ref={containerRef} />

      {interactive && !webglSupported && (
        <div
          role="status"
          style={{
            position: 'absolute',
            inset: 0,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            padding: 20,
            textAlign: 'center',
            background: 'var(--bg-subtle)',
            color: 'var(--text-muted)',
            fontSize: '0.88rem',
            fontWeight: 600,
            lineHeight: 1.45,
          }}
        >
          {t('map_picker.webgl_unavailable')}
        </div>
      )}

      {!showUserOnly && showEtaPill && routeMeta && (
        <div className="birge-map-eta-pill" aria-label={t('map.eta_aria')}>
          <span>
            {t('map.eta_badge', {
              distance: routeMeta.distance_km,
              minutes: routeMeta.eta_minutes,
            })}
          </span>
        </div>
      )}

      {!showUserOnly && showRecenter && (
        <button
          type="button"
          className={`birge-map-recenter-btn ${isOverlayPreview ? 'in-preview' : ''}`}
          onClick={() => fitCurrentBounds(250)}
          aria-label={t('map.recenter')}
          title={t('map.recenter')}
        >
          <LocateFixed size={16} aria-hidden="true" />
        </button>
      )}

      {!showUserOnly && showLegend && (
        <div className="birge-map-legend">
          <div className="birge-map-legend-row">
            <div className="birge-map-legend-dot" style={{ background: 'var(--primary)' }} />
            <span className="birge-map-legend-text">{from || t('map.origin_missing')}</span>
          </div>
          <div className="birge-map-legend-row">
            <div className="birge-map-legend-dot" style={{ background: 'var(--danger)' }} />
            <span className="birge-map-legend-text">{to || t('map.dest_missing')}</span>
          </div>
        </div>
      )}
    </div>
  );
}
