import { Marker, Popup } from 'maplibre-gl';
import { escapeHtml } from '../../utils/escapeHtml';
import { buildPassengerColorMap, passengerInitial } from '../../utils/pickupColors';
import {
  ROUTE_CASING_LAYER_ID,
  ROUTE_LINE_LAYER_ID,
  ROUTE_SOURCE_ID,
  WALK_LINE_LAYER_ID,
  WALK_SOURCE_ID,
  approxDistanceM,
  buildPinElement,
  toLngLat,
} from './mapHelpers';

/**
 * Draw or update the main route GeoJSON source/layers on a MapLibre instance.
 */
export function drawRouteGeoJson(map, isMapAlive, lineCoords, { isEstimated, showLine }) {
  const applyGeoJson = () => {
    if (!isMapAlive()) return;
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
      if (typeof map.setPaintProperty === 'function') {
        try {
          map.setPaintProperty(ROUTE_CASING_LAYER_ID, 'line-width', isEstimated ? 6 : 8);
          map.setPaintProperty(ROUTE_CASING_LAYER_ID, 'line-opacity', isEstimated ? 0.55 : 0.9);
          map.setPaintProperty(ROUTE_LINE_LAYER_ID, 'line-width', isEstimated ? 3.5 : 5);
          map.setPaintProperty(ROUTE_LINE_LAYER_ID, 'line-opacity', isEstimated ? 0.72 : 0.96);
          map.setPaintProperty(ROUTE_LINE_LAYER_ID, 'line-dasharray', isEstimated ? [2, 2] : undefined);
        } catch {
          // Ignore paint updates before style layers finish initializing.
        }
      }
      return;
    }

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
  };

  if (map.isStyleLoaded?.()) {
    applyGeoJson();
  } else {
    map.once('style.load', applyGeoJson);
  }
}

/**
 * Draw or update dashed walking connectors on a MapLibre instance.
 */
export function drawWalkLinesGeoJson(map, isMapAlive, geojson) {
  if (!map || !geojson) return;
  const applyLayer = () => {
    if (!isMapAlive()) return;
    const existing = map.getSource?.(WALK_SOURCE_ID);
    if (existing) {
      existing.setData(geojson);
      return;
    }
    if (!geojson.features?.length) return;
    map.addSource(WALK_SOURCE_ID, { type: 'geojson', data: geojson });
    map.addLayer({
      id: WALK_LINE_LAYER_ID,
      type: 'line',
      source: WALK_SOURCE_ID,
      layout: { 'line-cap': 'round', 'line-join': 'round' },
      paint: {
        'line-color': ['coalesce', ['get', 'color'], '#2563eb'],
        'line-width': ['coalesce', ['get', 'width'], 2.5],
        'line-opacity': ['coalesce', ['get', 'opacity'], 0.85],
        'line-dasharray': [2, 2],
      },
    });
  };

  if (map.isStyleLoaded?.()) {
    applyLayer();
  } else {
    map.once('style.load', applyLayer);
  }
}

/**
 * Build pickup stop markers, passenger origin/dropoff markers, and walking GeoJSON lines.
 */
export function renderPickupOverlay(map, {
  pickupStops,
  selectedPassengerId,
  originCoords,
  onSelectPassenger,
}) {
  const colorMap = buildPassengerColorMap(pickupStops);
  const pickupMarkers = [];
  const passengerMarkers = [];
  const walkFeatures = [];
  /** @type {[number, number][]} */
  const extraCoords = [];
  /** @type {[number, number][]} */
  const selectedFocusCoords = [];

  for (const stop of pickupStops || []) {
    if (stop?.lat == null || stop?.lng == null) continue;
    const stopLat = Number(stop.lat);
    const stopLng = Number(stop.lng);
    extraCoords.push([stopLng, stopLat]);

    const overlapsOrigin = Boolean(
      originCoords
      && approxDistanceM(stopLat, stopLng, originCoords[0], originCoords[1]) < 45
    );
    const el = buildPinElement('#b45309', String(stop.index || '★'));
    const names = (stop.passengers || []).map((p) => p.name || `#${p.user_id}`).join(', ');
    const marker = new Marker({ element: el, offset: overlapsOrigin ? [14, -14] : [0, 0] })
      .setLngLat(toLngLat([stopLat, stopLng]))
      .setPopup(
        new Popup({ offset: 14, closeButton: false }).setHTML(
          `<div class="birge-map-popup"><strong>#${escapeHtml(String(stop.index || 1))} ${escapeHtml(stop.label || '')}</strong>${names ? `<br/>${escapeHtml(names)}` : ''}</div>`
        )
      )
      .addTo(map);
    pickupMarkers.push(marker);

    if ((stop.driver_shift_m || 0) >= 40 && stop.route_lat != null && stop.route_lng != null) {
      const rLat = Number(stop.route_lat);
      const rLng = Number(stop.route_lng);
      extraCoords.push([rLng, rLat]);
      walkFeatures.push({
        type: 'Feature',
        properties: { color: '#b45309', width: 3, opacity: 0.9 },
        geometry: {
          type: 'LineString',
          coordinates: [[rLng, rLat], [stopLng, stopLat]],
        },
      });
    }

    for (const pax of stop.passengers || []) {
      const uid = Number(pax.user_id);
      const color = colorMap.get(uid) || '#2563eb';
      const isSelected = selectedPassengerId != null && Number(selectedPassengerId) === uid;
      const isDimmed = selectedPassengerId != null && !isSelected;
      const opacity = isDimmed ? 0.35 : 1;
      const lineOpacity = isDimmed ? 0.25 : 0.92;
      const lineWidth = isSelected ? 3.5 : 2.5;
      const paxName = pax.name || `#${uid}`;

      if (pax.origin_lat != null && pax.origin_lng != null) {
        const pLat = Number(pax.origin_lat);
        const pLng = Number(pax.origin_lng);
        extraCoords.push([pLng, pLat]);
        if (isSelected) {
          selectedFocusCoords.push([pLng, pLat], [stopLng, stopLat]);
        }
        walkFeatures.push({
          type: 'Feature',
          properties: { color, width: lineWidth, opacity: lineOpacity },
          geometry: {
            type: 'LineString',
            coordinates: [[pLng, pLat], [stopLng, stopLat]],
          },
        });
        const pEl = buildPinElement(color, passengerInitial(pax.name, uid), {
          size: isSelected ? 30 : 25,
          fontSize: 10,
          opacity,
        });
        pEl.addEventListener('click', (evt) => {
          evt.stopPropagation();
          onSelectPassenger?.(uid);
        });
        const walkText = pax.walk_distance_m != null ? `${pax.walk_distance_m} м → #${stop.index || 1}` : '';
        const dropText = pax.dropoff_label
          ? `<br/>${escapeHtml(pax.dropoff_label)}${pax.dropoff_walk_m >= 50 ? ` (+${pax.dropoff_walk_m} м)` : ''}`
          : '';
        const pMarker = new Marker({ element: pEl })
          .setLngLat(toLngLat([pLat, pLng]))
          .setPopup(
            new Popup({ offset: 14, closeButton: false }).setHTML(
              `<div class="birge-map-popup"><strong>${escapeHtml(paxName)}</strong>${walkText ? `<br/>${escapeHtml(walkText)}` : ''}${dropText}</div>`
            )
          )
          .addTo(map);
        passengerMarkers.push(pMarker);
      }

      if (
        pax.dest_lat != null
        && pax.dest_lng != null
        && pax.dropoff_lat != null
        && pax.dropoff_lng != null
        && (pax.dropoff_walk_m || 0) >= 50
      ) {
        const dLat = Number(pax.dest_lat);
        const dLng = Number(pax.dest_lng);
        const sLat = Number(pax.dropoff_lat);
        const sLng = Number(pax.dropoff_lng);
        extraCoords.push([dLng, dLat]);
        if (isSelected) {
          selectedFocusCoords.push([sLng, sLat], [dLng, dLat]);
        }
        walkFeatures.push({
          type: 'Feature',
          properties: { color, width: lineWidth, opacity: lineOpacity },
          geometry: {
            type: 'LineString',
            coordinates: [[sLng, sLat], [dLng, dLat]],
          },
        });
        const dEl = buildPinElement(color, '⚑', { size: 22, fontSize: 10, opacity });
        const dMarker = new Marker({ element: dEl })
          .setLngLat(toLngLat([dLat, dLng]))
          .setPopup(
            new Popup({ offset: 12, closeButton: false }).setHTML(
              `<div class="birge-map-popup"><strong>${escapeHtml(paxName)}</strong><br/>${escapeHtml(pax.destination || pax.dropoff_label || '')} (+${pax.dropoff_walk_m} м)</div>`
            )
          )
          .addTo(map);
        passengerMarkers.push(dMarker);
      }
    }
  }

  return {
    pickupMarkers,
    passengerMarkers,
    walkGeoJson: { type: 'FeatureCollection', features: walkFeatures },
    extraCoords,
    selectedFocusCoords,
  };
}
