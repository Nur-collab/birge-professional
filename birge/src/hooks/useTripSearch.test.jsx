import { act, renderHook } from '@testing-library/react';
import { beforeEach, describe, expect, test, vi } from 'vitest';
import useTripSearch from './useTripSearch';
import { api } from '../utils/api';
import { loadMatchRequestIds, saveMatchRequestIds } from '../utils/matchRequestStorage';

vi.mock('../utils/api', () => ({
  api: {
    createTrip: vi.fn(),
    findMatches: vi.fn(),
    cancelTrip: vi.fn(),
    updateTripStatus: vi.fn(),
  },
}));

describe('useTripSearch', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
  });

  test('clears tracked request ids when a new search starts', async () => {
    saveMatchRequestIds(1, 99, [42]);
    api.createTrip.mockResolvedValue({ id: 101, seats: 1 });
    api.findMatches.mockResolvedValue([]);

    const { result } = renderHook(() =>
      useTripSearch({
        currentUser: { id: 1, name: 'Test' },
        setCurrentUser: vi.fn(),
        setActiveTrip: vi.fn(),
        setActiveTab: vi.fn(),
        showNotification: vi.fn(),
      }),
    );

    await act(async () => {
      await result.current.handleSearch({
        role: 'passenger',
        from: 'Джал',
        to: 'ЦУМ',
        time: '09:00',
        date: '2026-12-01',
        seats: 1,
        price: 0,
      });
    });

    expect(loadMatchRequestIds(1, 99)).toEqual([]);
  });

  test('stops loading and notifies when findMatches fails', async () => {
    const setActiveTab = vi.fn();
    const showNotification = vi.fn();
    api.createTrip.mockResolvedValue({ id: 101 });
    api.findMatches.mockRejectedValue(new Error('Сеть недоступна'));

    const { result } = renderHook(() =>
      useTripSearch({
        currentUser: { id: 1, name: 'Test' },
        setCurrentUser: vi.fn(),
        setActiveTrip: vi.fn(),
        setActiveTab,
        showNotification,
      }),
    );

    await act(async () => {
      await result.current.handleSearch({
        role: 'passenger',
        from: 'Джал',
        to: 'ЦУМ',
        time: '09:00',
        date: '2026-12-01',
        seats: 1,
        price: 0,
      });
    });

    expect(result.current.isSearching).toBe(false);
    expect(setActiveTab).toHaveBeenLastCalledWith('home');
    expect(showNotification).toHaveBeenCalledWith('Ошибка', 'Сеть недоступна');
  });

  test('maps seats and seats_taken from findMatches response', async () => {
    const showNotification = vi.fn();
    api.createTrip.mockResolvedValue({ id: 202 });
    api.findMatches.mockResolvedValue([
      {
        id: 303,
        role: 'driver',
        origin: 'Джал',
        destination: 'ЦУМ',
        time: '09:00',
        date: '2026-12-01',
        seats: 4,
        seats_taken: 1,
        price_per_seat: 120,
        user_id: 9,
        user: { id: 9, name: 'Азамат', trust_rating: 4.9, is_verified: true },
      },
    ]);

    const { result } = renderHook(() =>
      useTripSearch({
        currentUser: { id: 1, name: 'Test' },
        setCurrentUser: vi.fn(),
        setActiveTrip: vi.fn(),
        setActiveTab: vi.fn(),
        showNotification,
      }),
    );

    await act(async () => {
      await result.current.handleSearch({
        role: 'passenger',
        from: 'Джал',
        to: 'ЦУМ',
        time: '09:00',
        date: '2026-12-01',
        seats: 1,
        price: 0,
      });
    });

    expect(result.current.isSearching).toBe(false);
    expect(result.current.matches).toHaveLength(1);
    expect(result.current.matches[0]).toMatchObject({
      id: 303,
      seats: 4,
      seats_taken: 1,
      price_per_seat: 120,
    });
  });

  test('searches with the seats and id of the created trip', async () => {
    const showNotification = vi.fn();
    // The driver asked for the default, but the saved trip is what the
    // first-message permission uses, so search must use its seats.
    api.createTrip.mockResolvedValue({ id: 707, seats: 2 });
    api.findMatches.mockResolvedValue([]);

    const { result } = renderHook(() =>
      useTripSearch({
        currentUser: { id: 1, name: 'Test' },
        setCurrentUser: vi.fn(),
        setActiveTrip: vi.fn(),
        setActiveTab: vi.fn(),
        showNotification,
      }),
    );

    await act(async () => {
      await result.current.handleSearch({
        role: 'driver',
        from: 'Джал',
        to: 'ЦУМ',
        time: '09:00',
        date: '2026-12-01',
        price: 0,
      });
    });

    expect(api.createTrip).toHaveBeenCalledWith(
      expect.objectContaining({ seats: 3 }),
    );
    expect(result.current.searchCriteria.seats).toBe(2);
    expect(api.findMatches).toHaveBeenCalledWith(
      1,
      'driver',
      'Джал',
      'ЦУМ',
      '09:00',
      2,
      '2026-12-01',
      null,
      707,
    );
  });

  test('cancels a driver search through the status endpoint', async () => {
    api.createTrip.mockResolvedValue({ id: 404 });
    api.findMatches.mockResolvedValue([]);
    api.updateTripStatus.mockResolvedValue({ id: 404, status: 'cancelled' });

    const { result } = renderHook(() =>
      useTripSearch({
        currentUser: { id: 1, name: 'Test' },
        setCurrentUser: vi.fn(),
        setActiveTrip: vi.fn(),
        setActiveTab: vi.fn(),
        showNotification: vi.fn(),
      }),
    );

    await act(async () => {
      await result.current.handleSearch({
        role: 'driver',
        from: 'Джал',
        to: 'ЦУМ',
        time: '09:00',
        date: '2026-12-01',
        seats: 3,
        price: 0,
      });
    });

    expect(result.current.myTripId).toBe(404);

    await act(async () => {
      await result.current.handleCancelSearch();
    });

    expect(api.updateTripStatus).toHaveBeenCalledWith(404, 'cancelled');
    expect(api.cancelTrip).not.toHaveBeenCalled();
    expect(result.current.myTripId).toBeNull();
  });

  test('keeps hard delete for passenger search cleanup', async () => {
    api.createTrip.mockResolvedValue({ id: 505 });
    api.findMatches.mockResolvedValue([]);
    api.cancelTrip.mockResolvedValue({ deleted: true });

    const { result } = renderHook(() =>
      useTripSearch({
        currentUser: { id: 1, name: 'Test' },
        setCurrentUser: vi.fn(),
        setActiveTrip: vi.fn(),
        setActiveTab: vi.fn(),
        showNotification: vi.fn(),
      }),
    );

    await act(async () => {
      await result.current.handleSearch({
        role: 'passenger',
        from: 'Джал',
        to: 'ЦУМ',
        time: '09:00',
        date: '2026-12-01',
        seats: 1,
        price: 0,
      });
    });

    await act(async () => {
      await result.current.handleCancelSearch();
    });

    expect(api.cancelTrip).toHaveBeenCalledWith(505);
    expect(api.updateTripStatus).not.toHaveBeenCalled();
  });

  test('preserves activeTrip when planning another search', async () => {
    const setActiveTrip = vi.fn();
    api.createTrip.mockResolvedValue({ id: 606, seats: 1 });
    api.findMatches.mockResolvedValue([]);

    const { result } = renderHook(() =>
      useTripSearch({
        currentUser: { id: 1, name: 'Test' },
        setCurrentUser: vi.fn(),
        setActiveTrip,
        setActiveTab: vi.fn(),
        showNotification: vi.fn(),
      }),
    );

    await act(async () => {
      await result.current.handleSearch({
        role: 'passenger',
        from: 'Джал',
        to: 'ЦУМ',
        time: '09:00',
        date: '2099-01-01',
        seats: 1,
        price: 0,
      });
    });

    expect(setActiveTrip).not.toHaveBeenCalledWith(null);
  });
});
