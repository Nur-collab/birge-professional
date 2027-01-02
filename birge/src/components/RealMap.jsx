import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { LngLatBounds, Map as MapLibreMap, Marker, NavigationControl, Popup, setWorkerUrl } from 'maplibre-gl';
import maplibreWorkerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?url';
import 'maplibre-gl/dist/maplibre-gl.css';
import { LocateFixed } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { api, tokenStorage } from '../utils/api';
import { escapeHtml } from '../utils/escapeHtml';
import { buildPlaceIndex } from '../utils/places';
import {
  BISHKEK_CENTER_LAT_LNG,
  DEFAULT_FIT_BOTTOM_RIGHT,
  DEFAULT_FIT_TOP_LEFT,
  NOOP_ROUTE_INFO,
  ROUTE_SOURCE_ID,
  STYLE_DARK_URL,
  STYLE_LIGHT_URL,
  WALK_SOURCE_ID,
  buildPickupSignature,
  buildPinElement,
  estimateOfflineRoute,
  geocodeOffline,
  isDarkThemeActive,
  supportsWebGL,
  toLngLat,
} from './map/mapHelpers';
import { drawRouteGeoJson, drawWalkLinesGeoJson, renderPickupOverlay } from './map/mapLayers';
import './RealMap.css';

// Configure self-contained ESM worker asset so Vite/PWA/Capacitor builds resolve it from same-origin.
if (typeof setWorkerUrl === 'function' && maplibreWorkerUrl) {
  setWorkerUrl(maplibreWorkerUrl);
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
  selectedPassengerId = null,
  onSelectPassenger = null,
  interactive = false,
  centerPickMode = false,
  pickedPoint = null,
  pickLabel = 'A',
  pickColor = '#0F6B57',
  otherPoint = null,
  initialCenter = null,
  initialZoom = 12,
  focusPoint = null,
  showRecenter = true,
  onPickPoint = null,
  onMoveStart = null,
  onRouteInfo = NOOP_ROUTE_INFO,
}) {
  const { t } = useTranslation();
  const tRef = useRef(t);
  tRef.current = t;
  const containerRef = useRef(null);
  const mapRef = useRef(null);
  const userMarkerRef = useRef(null);
  const routeMarkersRef = useRef([]);
  const liveMarkersRef = useRef([]);
  const pickupMarkersRef = useRef([]);
  const passengerMarkersRef = useRef([]);
  const routeDrawStateRef = useRef(null);
  const walkGeoJsonRef = useRef(null);
  const previewInFlightRef = useRef(null);
  const boundsCoordsRef = useRef(null);
  const baseRouteBoundsRef = useRef(null);
  const pickupSigRef = useRef('');
  const selectedPaxRef = useRef(null);
  const pickupInitialFittedRef = useRef(false);
  const appliedThemeRef = useRef(null);
  const pickMarkerRef = useRef(null);
  const otherMarkerRef = useRef(null);
  const suppressMoveEndRef = useRef(false);
  const onRouteInfoRef = useRef(onRouteInfo);
  const onPickPointRef = useRef(onPickPoint);
  const onMoveStartRef = useRef(onMoveStart);
  const onSelectPassengerRef = useRef(onSelectPassenger);
  const applyRouteOnMapRef = useRef(null);
  const applyWalkLinesOnMapRef = useRef(null);
  const fitCurrentBoundsRef = useRef(null);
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
    onMoveStartRef.current = onMoveStart;
  }, [onMoveStart]);

  useEffect(() => {
    onSelectPassengerRef.current = onSelectPassenger;
  }, [onSelectPassenger]);

  useEffect(() => {
    if (typeof MutationObserver === 'undefined' || typeof document === 'undefined') return undefined;
    const observer = new MutationObserver(() => {
      setIsDark(isDarkThemeActive());
    });
    observer.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    if (!showUserOnly || !navigator?.geolocation) return undefined;
    let active = true;
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        if (active) setUserLocation([pos.coords.latitude, pos.coords.longitude]);
      },
      () => {},
      { timeout: 5000 }
    );
    return () => { active = false; };
  }, [showUserOnly]);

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
    const applyRoutePadding = () => ({
      top: fitPaddingTopLeft[1] ?? 36,
      left: fitPaddingTopLeft[0] ?? 28,
      bottom: fitPaddingBottomRight[1] ?? 28,
      right: fitPaddingBottomRight[0] ?? 28,
    });
    try {
      map.fitBounds(bounds, {
        padding: applyRoutePadding(),
        maxZoom: 15,
        duration,
      });
    } catch {
      // Viewport may be shorter than requested fitBounds padding (e.g. split screen / landscape).
    }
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

    drawRouteGeoJson(map, () => Boolean(mapRef.current), lineCoords, { isEstimated, showLine });

    const markerA = new Marker({ element: buildPinElement('#0F6B57', 'A') })
      .setLngLat(toLngLat(aCoords))
      .setPopup(new Popup({ offset: 18 }).setHTML(`<b>${escapeHtml(fromPrefix)}:</b> ${escapeHtml(fromLabel)}`))
      .addTo(map);

    const markerB = new Marker({ element: buildPinElement('#dc2626', 'B') })
      .setLngLat(toLngLat(bCoords))
      .setPopup(new Popup({ offset: 18 }).setHTML(`<b>${escapeHtml(toPrefix)}:</b> ${escapeHtml(toLabel)}`))
      .addTo(map);

    routeMarkersRef.current = [markerA, markerB];
    baseRouteBoundsRef.current = lineCoords;
    boundsCoordsRef.current = lineCoords;
  }, [showUserOnly, showFallbackRoute]);

  const applyWalkLinesOnMap = useCallback((map, geojson) => {
    drawWalkLinesGeoJson(map, () => Boolean(mapRef.current), geojson);
  }, []);

  applyRouteOnMapRef.current = applyRouteOnMap;
  applyWalkLinesOnMapRef.current = applyWalkLinesOnMap;
  fitCurrentBoundsRef.current = fitCurrentBounds;

  // Initialize MapLibre GL map once.
  useEffect(() => {
    const el = containerRef.current;
    if (!el || mapRef.current || !webglSupported) return;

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
        applyRouteOnMapRef.current?.(map, routeDrawStateRef.current);
      }
      if (walkGeoJsonRef.current) {
        applyWalkLinesOnMapRef.current?.(map, walkGeoJsonRef.current);
      }
    });
    map.on('error', () => {
      // Suppress uncaught tile/style errors in mobile WebView when network drops.
    });

    let lastWidth = el.clientWidth || 0;
    let resizeObserver = null;
    if (typeof ResizeObserver !== 'undefined') {
      resizeObserver = new ResizeObserver((entries) => {
        const nextWidth = Math.round(entries[0]?.contentRect?.width || el.clientWidth || 0);
        if (!mapRef.current || nextWidth <= 0) return;
        try {
          map.resize();
        } catch {
          return;
        }
        if (Math.abs(nextWidth - lastWidth) >= 16) {
          lastWidth = nextWidth;
          fitCurrentBoundsRef.current?.(0);
        }
      });
      resizeObserver.observe(el);
    }

    mapRef.current = map;

    return () => {
      resizeObserver?.disconnect();
      userMarkerRef.current?.remove();
      userMarkerRef.current = null;
      routeMarkersRef.current.forEach((m) => m.remove());
      routeMarkersRef.current = [];
      liveMarkersRef.current.forEach((m) => m.remove());
      liveMarkersRef.current = [];
      pickupMarkersRef.current.forEach((m) => m.remove());
      pickupMarkersRef.current = [];
      passengerMarkersRef.current.forEach((m) => m.remove());
      passengerMarkersRef.current = [];
      pickMarkerRef.current?.remove();
      pickMarkerRef.current = null;
      otherMarkerRef.current?.remove();
      otherMarkerRef.current = null;
      appliedThemeRef.current = null;
      map.remove();
      mapRef.current = null;
    };
  }, [resolvedZoomPos, webglSupported]);

  // Switch light/dark vector style only when theme actually toggles.
  useEffect(() => {
    const map = mapRef.current;
    if (!map || appliedThemeRef.current === isDark) return;
    appliedThemeRef.current = isDark;
    map.setStyle(isDark ? STYLE_DARK_URL : STYLE_LIGHT_URL);
  }, [isDark]);

  // Picker mode: tap reports coordinates (or pans in center-pin mode), and
  // centerPickMode reports the map center after panning settles.
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !interactive) return undefined;
    const canvas = map.getCanvas();
    const previousCursor = canvas.style.cursor;
    canvas.style.cursor = centerPickMode ? 'grab' : 'crosshair';
    const handleClick = (event) => {
      if (centerPickMode) {
        map.easeTo({ center: event.lngLat, duration: 280 });
        return;
      }
      onPickPointRef.current?.({ lat: event.lngLat.lat, lng: event.lngLat.lng });
    };
    const handleMoveStart = (event) => {
      if (!centerPickMode || suppressMoveEndRef.current) return;
      if (event?.originalEvent) onMoveStartRef.current?.();
    };
    const handleMoveEnd = () => {
      if (!centerPickMode) return;
      if (suppressMoveEndRef.current) {
        suppressMoveEndRef.current = false;
        return;
      }
      const c = map.getCenter();
      onPickPointRef.current?.({ lat: c.lat, lng: c.lng });
    };
    map.on('click', handleClick);
    if (centerPickMode) {
      map.on('movestart', handleMoveStart);
      map.on('moveend', handleMoveEnd);
    }
    return () => {
      map.off('click', handleClick);
      if (centerPickMode) {
        map.off('movestart', handleMoveStart);
        map.off('moveend', handleMoveEnd);
      }
      canvas.style.cursor = previousCursor;
    };
  }, [interactive, centerPickMode]);

  // Selected picker point marker (hidden in centerPickMode where a fixed CSS pin is shown).
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !interactive || centerPickMode) {
      pickMarkerRef.current?.remove();
      pickMarkerRef.current = null;
      return;
    }
    if (!pickedPoint) {
      pickMarkerRef.current?.remove();
      pickMarkerRef.current = null;
      return;
    }
    const lngLat = toLngLat([Number(pickedPoint.lat), Number(pickedPoint.lng)]);
    if (pickMarkerRef.current) {
      pickMarkerRef.current.setLngLat(lngLat);
    } else {
      pickMarkerRef.current = new Marker({ element: buildPinElement(pickColor, pickLabel) })
        .setLngLat(lngLat)
        .addTo(map);
    }
  }, [interactive, centerPickMode, pickedPoint, pickLabel, pickColor]);

  // Reference marker showing the opposite route endpoint while picking A or B.
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !interactive || !otherPoint || otherPoint.lat == null || otherPoint.lng == null) {
      otherMarkerRef.current?.remove();
      otherMarkerRef.current = null;
      return;
    }
    const lngLat = toLngLat([Number(otherPoint.lat), Number(otherPoint.lng)]);
    otherMarkerRef.current?.remove();
    otherMarkerRef.current = new Marker({
      element: buildPinElement(otherPoint.color || '#dc2626', otherPoint.label || 'B', { size: 26, fontSize: 11 }),
    })
      .setLngLat(lngLat)
      .addTo(map);
  }, [interactive, otherPoint]);

  // Explicit recenter request (for example the "my location" or search pick).
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !focusPoint) return undefined;
    let resetTimer = null;
    if (focusPoint.suppressMoveEnd) {
      suppressMoveEndRef.current = true;
      resetTimer = setTimeout(() => {
        suppressMoveEndRef.current = false;
      }, 650);
    }
    map.easeTo({
      center: toLngLat([Number(focusPoint.lat), Number(focusPoint.lng)]),
      zoom: Math.max(map.getZoom(), 15),
      duration: 400,
    });
    return () => {
      if (resetTimer) clearTimeout(resetTimer);
    };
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
      const pinLetter = isDrv ? t('map.marker_driver_initial') : t('map.marker_passenger_initial');
      const el = buildPinElement(isDrv ? '#0f766e' : '#2563eb', pinLetter);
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

  // Isolated pickup meeting-point markers, passenger start/dropoff pins, and dashed walk paths.
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;

    const nextSig = buildPickupSignature(pickupStops);
    const sigChanged = nextSig !== pickupSigRef.current;
    const selChanged = selectedPassengerId !== selectedPaxRef.current;
    if (!sigChanged && !selChanged) return;
    pickupSigRef.current = nextSig;
    selectedPaxRef.current = selectedPassengerId;

    pickupMarkersRef.current.forEach((m) => m.remove());
    passengerMarkersRef.current.forEach((m) => m.remove());

    const overlay = renderPickupOverlay(map, {
      pickupStops,
      selectedPassengerId,
      originCoords: routeDrawStateRef.current?.aCoords || null,
      onSelectPassenger: (uid) => onSelectPassengerRef.current?.(uid),
    });

    pickupMarkersRef.current = overlay.pickupMarkers;
    passengerMarkersRef.current = overlay.passengerMarkers;
    walkGeoJsonRef.current = overlay.walkGeoJson.features.length > 0 ? overlay.walkGeoJson : null;
    if (overlay.walkGeoJson.features.length > 0 || map.getSource?.(WALK_SOURCE_ID)) {
      applyWalkLinesOnMap(map, overlay.walkGeoJson);
    }

    const baseCoords = baseRouteBoundsRef.current || [];
    const combinedBounds = [...baseCoords, ...overlay.extraCoords];
    if (combinedBounds.length > 0) {
      boundsCoordsRef.current = combinedBounds;
    }

    if (overlay.selectedFocusCoords.length >= 2) {
      const focusBounds = overlay.selectedFocusCoords.reduce(
        (acc, lngLat) => acc.extend(lngLat),
        new LngLatBounds(overlay.selectedFocusCoords[0], overlay.selectedFocusCoords[0]),
      );
      try {
        map.fitBounds(focusBounds, {
          padding: {
            top: fitPaddingTopLeft[1] ?? 44,
            left: fitPaddingTopLeft[0] ?? 40,
            bottom: fitPaddingBottomRight[1] ?? 56,
            right: fitPaddingBottomRight[0] ?? 40,
          },
          maxZoom: 16,
          duration: 350,
        });
      } catch {
        // Ignore fitBounds padding error on ultra-short containers.
      }
    } else if (overlay.extraCoords.length > 0 && baseCoords.length > 0 && !pickupInitialFittedRef.current) {
      pickupInitialFittedRef.current = true;
      fitCurrentBounds(200);
    }
  }, [pickupStops, selectedPassengerId, applyWalkLinesOnMap, fitCurrentBounds, fitPaddingTopLeft, fitPaddingBottomRight]);

  const focusedPassengerSummary = useMemo(() => {
    if (selectedPassengerId == null) return null;
    for (const stop of pickupStops || []) {
      const pax = (stop.passengers || []).find((p) => Number(p.user_id) === Number(selectedPassengerId));
      if (pax) {
        return { stopIndex: stop.index || 1, stopLabel: stop.label, pax };
      }
    }
    return null;
  }, [pickupStops, selectedPassengerId]);

  const fromLat = fromCoords?.[0] ?? null;
  const fromLng = fromCoords?.[1] ?? null;
  const toLat = toCoords?.[0] ?? null;
  const toLng = toCoords?.[1] ?? null;

  // Resolve coordinates from explicit props or the catalog. While the catalog
  // is loading we deliberately draw nothing instead of jumping from defaults.
  const routeCoords = useMemo(() => {
    if (showUserOnly) return null;
    const a = fromLat != null && fromLng != null
      ? [fromLat, fromLng]
      : (placeIndex ? geocodeOffline(from, placeIndex) : null);
    const b = toLat != null && toLng != null
      ? [toLat, toLng]
      : (placeIndex ? geocodeOffline(to, placeIndex) : null);
    return a && b ? [a, b] : null;
  }, [from, to, fromLat, fromLng, toLat, toLng, placeIndex, showUserOnly]);
  const routeKey = routeCoords
    ? `${routeCoords[0][0]},${routeCoords[0][1]}|${routeCoords[1][0]},${routeCoords[1][1]}`
    : '';
  // Stays false once coordinates are known, so catalog completion cannot
  // re-trigger the route effect (and the preview request) a second time.
  const waitingForCatalog = !routeCoords && !catalogReady;
  const routeCoordsRef = useRef(routeCoords);
  routeCoordsRef.current = routeCoords;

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
        fromPrefix: tRef.current('search.from'),
        toPrefix: tRef.current('search.to'),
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

    const hasOrigin = Boolean(from || (fromLat != null && fromLng != null));
    const hasDestination = Boolean(to || (toLat != null && toLng != null));
    if (!hasOrigin || !hasDestination) {
      clearRoute();
      return;
    }

    if (waitingForCatalog) return;

    const currentRouteCoords = routeCoordsRef.current;
    if (currentRouteCoords) {
      const offlinePreview = estimateOfflineRoute(currentRouteCoords[0], currentRouteCoords[1]);
      updateRouteState(currentRouteCoords[0], currentRouteCoords[1], offlinePreview, 0);
      setRouteMeta(offlinePreview);
      onRouteInfoRef.current?.(offlinePreview);
    } else {
      clearRoute();
    }

    if (!tokenStorage.get() || typeof api.getRoutePreview !== 'function') {
      return;
    }

    const requestKey = routeKey || `${from}|${to}|${fromLat},${fromLng}|${toLat},${toLng}`;
    let request = previewInFlightRef.current;
    if (!request || request.key !== requestKey) {
      const promise = api.getRoutePreview({
        origin: from,
        destination: to,
        origin_lat: fromLat ?? undefined,
        origin_lng: fromLng ?? undefined,
        dest_lat: toLat ?? undefined,
        dest_lng: toLng ?? undefined,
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
  }, [from, to, fromLat, fromLng, toLat, toLng, showUserOnly, routeKey, waitingForCatalog, applyRouteOnMap, fitCurrentBounds]);

  return (
    <div className="birge-real-map-outer">
      <div
        className="birge-real-map-wrap"
        style={{
          height,
          borderRadius,
          border: framed ? '1px solid var(--border-subtle)' : 'none',
        }}
      >
        <div className="birge-real-map-canvas" ref={containerRef} />

        {!webglSupported && (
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

        {!showUserOnly && focusedPassengerSummary && (
          <div className="birge-map-pax-focus-chip">
            <div className="birge-map-pax-focus-text">
              <strong>{focusedPassengerSummary.pax.name || `#${focusedPassengerSummary.pax.user_id}`}</strong>
              <span>
                {' · '}
                {t('trip.pickup_walk', { meters: focusedPassengerSummary.pax.walk_distance_m ?? 0 })}
                {` → #${focusedPassengerSummary.stopIndex}`}
              </span>
            </div>
            {typeof onSelectPassenger === 'function' && (
              <button
                type="button"
                className="birge-map-pax-focus-reset"
                onClick={() => onSelectPassenger(null)}
              >
                {t('trip.pickup_show_all_map')}
              </button>
            )}
          </div>
        )}
      </div>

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
