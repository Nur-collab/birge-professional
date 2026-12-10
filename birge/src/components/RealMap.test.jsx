import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest';
import '../i18n';
import RealMap from './RealMap';
import { api, tokenStorage } from '../utils/api';

const mockState = vi.hoisted(() => ({
  mapCalls: [],
  markerCalls: [],
  addSource: vi.fn(),
  addLayer: vi.fn(),
  fitBounds: vi.fn(),
  remove: vi.fn(),
}));

vi.mock('maplibre-gl', async () => {
  const actual = await vi.importActual('maplibre-gl');
  function MockMap(options) {
    mockState.mapCalls.push(options);
    return {
      addControl: vi.fn(),
      on: vi.fn(),
      once: vi.fn(),
      isStyleLoaded: vi.fn(() => true),
      getSource: vi.fn(() => null),
      addSource: mockState.addSource,
      addLayer: mockState.addLayer,
      setStyle: vi.fn(),
      resize: vi.fn(),
      fitBounds: mockState.fitBounds,
      jumpTo: vi.fn(),
      remove: mockState.remove,
    };
  }
  function MockNav() {
    return {};
  }
  function MockMarker(options) {
    mockState.markerCalls.push(options);
    return {
      setLngLat: vi.fn().mockReturnThis(),
      setPopup: vi.fn().mockReturnThis(),
      addTo: vi.fn().mockReturnThis(),
      remove: vi.fn(),
    };
  }
  function MockPopup() {
    return { setHTML: vi.fn().mockReturnThis() };
  }
  return {
    ...actual,
    Map: MockMap,
    NavigationControl: MockNav,
    Marker: MockMarker,
    Popup: MockPopup,
    setWorkerUrl: vi.fn(),
  };
});

describe('RealMap (MapLibre GL)', () => {
  beforeEach(() => {
    mockState.mapCalls = [];
    mockState.markerCalls = [];
    vi.clearAllMocks();
  });

  afterEach(() => {
    delete window.__BIRGE_FORCE_WEBGL_MAP__;
    vi.restoreAllMocks();
  });

  test('renders offline fallback route, ETA pill, recenter button, and legend when WebGL is unavailable', () => {
    const onRouteInfo = vi.fn();
    const { unmount } = render(
      <RealMap
        from="мкр. Асанбай"
        to="ЦУМ (Центр)"
        fromCoords={[42.824, 74.6305]}
        toCoords={[42.8757, 74.6131]}
        onRouteInfo={onRouteInfo}
      />
    );

    expect(screen.getByLabelText('Расстояние и время в пути')).toHaveTextContent(/км.*мин/);
    const recenterBtn = screen.getByRole('button', { name: 'Показать весь маршрут' });
    fireEvent.click(recenterBtn);
    expect(screen.getByText('мкр. Асанбай')).toBeInTheDocument();
    expect(screen.getByText('ЦУМ (Центр)')).toBeInTheDocument();
    expect(onRouteInfo).toHaveBeenCalledWith(
      expect.objectContaining({
        distance_km: expect.any(Number),
        eta_minutes: expect.any(Number),
      })
    );

    unmount();
  });

  test('hides ETA pill in full-screen preview mode when showEtaPill=false', () => {
    const { unmount } = render(
      <RealMap
        from="мкр. Асанбай"
        to="ЦУМ (Центр)"
        showLegend={false}
        showEtaPill={false}
        isOverlayPreview={true}
      />
    );

    expect(screen.queryByLabelText('Расстояние и время в пути')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Показать весь маршрут' })).toHaveClass('in-preview');
    unmount();
  });

  test('initializes MapLibre Map with OpenFreeMap style and converts [lat, lng] to [lng, lat]', () => {
    window.__BIRGE_FORCE_WEBGL_MAP__ = true;

    const { unmount } = render(
      <RealMap
        from="мкр. Асанбай"
        to="ЦУМ (Центр)"
        fromCoords={[42.824, 74.6305]}
        toCoords={[42.8757, 74.6131]}
        showLegend={false}
        showEtaPill={false}
        isOverlayPreview={true}
      />
    );

    expect(mockState.mapCalls[0]).toEqual(
      expect.objectContaining({
        style: 'https://tiles.openfreemap.org/styles/liberty',
        center: [74.6037, 42.8761],
      })
    );
    expect(mockState.addSource).toHaveBeenCalledWith(
      'birge-route-source',
      expect.objectContaining({
        type: 'geojson',
        data: expect.objectContaining({
          geometry: expect.objectContaining({
            coordinates: [[74.6305, 42.824], [74.6131, 42.8757]],
          }),
        }),
      })
    );
    expect(mockState.addLayer).toHaveBeenCalledTimes(2);
    expect(mockState.fitBounds).toHaveBeenCalled();

    unmount();
    expect(mockState.remove).toHaveBeenCalledTimes(1);
  });

  test('renders isolated live participant markers and pickup stop markers', () => {
    window.__BIRGE_FORCE_WEBGL_MAP__ = true;

    const { unmount } = render(
      <RealMap
        from="мкр. Асанбай"
        to="ЦУМ (Центр)"
        fromCoords={[42.824, 74.6305]}
        toCoords={[42.8757, 74.6131]}
        liveMarkers={[
          { user_id: 2, name: 'Водитель', role: 'driver', lat: 42.835, lng: 74.626 },
        ]}
        pickupStops={[
          { index: 1, lat: 42.825, lng: 74.6305, label: 'мкр. Асанбай', passengers: [{ user_id: 3, name: 'Алия' }] },
        ]}
        showLegend={false}
        showEtaPill={false}
      />
    );

    // 2 route markers (A, B) + 1 live marker + 1 pickup stop marker = 4 markers.
    expect(mockState.markerCalls.length).toBeGreaterThanOrEqual(4);
    unmount();
  });

  test('uses the backend place catalog when coordinates are not provided', async () => {
    window.__BIRGE_FORCE_WEBGL_MAP__ = true;
    vi.spyOn(tokenStorage, 'get').mockReturnValue('token');
    vi.spyOn(api, 'getPlaces').mockResolvedValue([
      {
        id: 'asanbay',
        name: 'мкр. Асанбай',
        category: 'districts',
        lat: 42.824,
        lng: 74.6305,
        aliases: ['асанбай'],
        show_in_hubs: true,
      },
      {
        id: 'tsum',
        name: 'ЦУМ (Центр)',
        category: 'center',
        lat: 42.8757,
        lng: 74.6131,
        aliases: ['цум'],
        show_in_hubs: true,
      },
    ]);
    vi.spyOn(api, 'getRoutePreview').mockResolvedValue(null);

    const { unmount } = render(
      <RealMap
        from="Асанбай"
        to="ЦУМ"
        showLegend={false}
        showEtaPill={false}
        isOverlayPreview={true}
      />
    );

    await waitFor(() => {
      expect(mockState.addSource).toHaveBeenCalledWith(
        'birge-route-source',
        expect.objectContaining({
          data: expect.objectContaining({
            geometry: expect.objectContaining({
              coordinates: [[74.6305, 42.824], [74.6131, 42.8757]],
            }),
          }),
        }),
      );
    });
    expect(api.getRoutePreview).toHaveBeenCalledTimes(1);

    unmount();
  });

  test('does not draw default coordinates while the catalog is still loading', async () => {
    window.__BIRGE_FORCE_WEBGL_MAP__ = true;
    vi.spyOn(tokenStorage, 'get').mockReturnValue('token');
    vi.spyOn(api, 'getPlaces').mockReturnValue(new Promise(() => {}));

    const { unmount } = render(
      <RealMap
        from="мкр. Асанбай"
        to="ЦУМ (Центр)"
        showLegend={false}
        showEtaPill={false}
        isOverlayPreview={true}
      />
    );

    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(mockState.addSource).not.toHaveBeenCalled();

    unmount();
  });

  test('renders clear fallback message in interactive picker mode when WebGL is unavailable', () => {
    window.__BIRGE_FORCE_WEBGL_MAP__ = false;
    render(<RealMap interactive showLegend={false} showEtaPill={false} showRecenter={false} />);
    expect(screen.getByText(/Карта на этом устройстве недоступна без WebGL/)).toBeInTheDocument();
  });

  test('renders dashed walk paths, passenger pins, and selected focus chip when pickup stops include coordinates', () => {
    window.__BIRGE_FORCE_WEBGL_MAP__ = true;
    const onSelectPassenger = vi.fn();

    const { unmount } = render(
      <RealMap
        from="Национальный госпиталь"
        to="Парк Панфилова"
        fromCoords={[42.8748, 74.5936]}
        toCoords={[42.8768, 74.6156]}
        pickupStops={[
          {
            index: 1,
            lat: 42.8748,
            lng: 74.5936,
            label: 'Национальный госпиталь',
            passengers: [
              {
                user_id: 2,
                name: 'Алия',
                origin_lat: 42.8758,
                origin_lng: 74.5936,
                destination: 'пр. Чуй, 160',
                dest_lat: 42.8732,
                dest_lng: 74.6156,
                dropoff_lat: 42.8768,
                dropoff_lng: 74.6156,
                dropoff_label: 'Парк Панфилова',
                dropoff_walk_m: 400,
                walk_distance_m: 110,
              },
            ],
          },
        ]}
        selectedPassengerId={2}
        onSelectPassenger={onSelectPassenger}
        showLegend={false}
        showEtaPill={false}
      />
    );

    expect(mockState.addSource).toHaveBeenCalledWith(
      'birge-walk-source',
      expect.objectContaining({
        type: 'geojson',
        data: expect.objectContaining({
          features: expect.arrayContaining([
            expect.objectContaining({
              geometry: expect.objectContaining({
                type: 'LineString',
              }),
            }),
          ]),
        }),
      })
    );
    expect(screen.getByText('Алия')).toBeInTheDocument();
    expect(screen.getByText(/110 м пешком → #1/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Показать всех' }));
    expect(onSelectPassenger).toHaveBeenCalledWith(null);
    unmount();
  });
});
