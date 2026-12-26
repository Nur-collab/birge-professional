import { act, renderHook, waitFor } from '@testing-library/react';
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

const deferred = () => {
  let resolve;
  let reject;
  const promise = new Promise((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
};

describe('useTripSearch', () => {
  beforeEach(() => {
    vi.resetAllMocks();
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

  test('cancels the created passenger search and clears state when findMatches fails', async () => {
    const setActiveTab = vi.fn();
    const showNotification = vi.fn();
    api.createTrip.mockResolvedValue({ id: 101 });
    api.findMatches.mockRejectedValue(new Error('Сеть недоступна'));
    api.cancelTrip.mockResolvedValue({ deleted: true });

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
    expect(result.current.matches).toEqual([]);
    expect(result.current.myTripId).toBeNull();
    expect(result.current.searchCriteria).toBeNull();
    expect(api.cancelTrip).toHaveBeenCalledWith(101);
    expect(api.updateTripStatus).not.toHaveBeenCalled();
    expect(setActiveTab).toHaveBeenLastCalledWith('home');
    expect(showNotification).toHaveBeenCalledWith('Ошибка', 'Сеть недоступна');
  });

  test('cancels a driver search and clears state even if cleanup fails', async () => {
    const setActiveTab = vi.fn();
    const showNotification = vi.fn();
    api.createTrip.mockResolvedValue({ id: 404, seats: 3 });
    api.findMatches.mockRejectedValue(new Error('Сеть недоступна'));
    api.updateTripStatus.mockRejectedValue(new Error('Сервер недоступен'));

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
        role: 'driver',
        from: 'Джал',
        to: 'ЦУМ',
        time: '09:00',
        date: '2026-12-01',
        seats: 3,
        price: 0,
      });
    });

    expect(api.updateTripStatus).toHaveBeenCalledWith(404, 'cancelled');
    expect(api.cancelTrip).not.toHaveBeenCalled();
    expect(result.current.isSearching).toBe(false);
    expect(result.current.matches).toEqual([]);
    expect(result.current.myTripId).toBeNull();
    expect(result.current.searchCriteria).toBeNull();
    expect(setActiveTab).toHaveBeenLastCalledWith('home');
    expect(showNotification).toHaveBeenCalledWith('Ошибка', 'Сеть недоступна');
  });

  test('clears search state when createTrip fails', async () => {
    const setActiveTab = vi.fn();
    const showNotification = vi.fn();
    api.createTrip.mockRejectedValue(new Error('Лимит поездок'));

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
    expect(result.current.matches).toEqual([]);
    expect(result.current.myTripId).toBeNull();
    expect(result.current.searchCriteria).toBeNull();
    expect(api.cancelTrip).not.toHaveBeenCalled();
    expect(api.updateTripStatus).not.toHaveBeenCalled();
    expect(setActiveTab).not.toHaveBeenCalled();
    expect(showNotification).toHaveBeenCalledWith('Ошибка', 'Лимит поездок');
  });

  test('cancels the created trip when the search is cancelled before createTrip resolves', async () => {
    const setActiveTab = vi.fn();
    const showNotification = vi.fn();
    const createTrip = deferred();
    api.createTrip.mockReturnValue(createTrip.promise);
    api.cancelTrip.mockResolvedValue({ deleted: true });

    const { result } = renderHook(() =>
      useTripSearch({
        currentUser: { id: 1, name: 'Test' },
        setCurrentUser: vi.fn(),
        setActiveTrip: vi.fn(),
        setActiveTab,
        showNotification,
      }),
    );

    let searchPromise;
    await act(async () => {
      searchPromise = result.current.handleSearch({
        role: 'passenger',
        from: 'Джал',
        to: 'ЦУМ',
        time: '09:00',
        date: '2026-12-01',
        seats: 1,
        price: 0,
      });
      await Promise.resolve();
    });

    await act(async () => {
      await result.current.handleCancelSearch();
    });
    expect(result.current.isSearching).toBe(false);
    expect(result.current.searchCriteria).toBeNull();

    await act(async () => {
      createTrip.resolve({ id: 707, seats: 1 });
      await searchPromise;
    });

    expect(api.findMatches).not.toHaveBeenCalled();
    expect(api.cancelTrip).toHaveBeenCalledWith(707);
    expect(result.current.myTripId).toBeNull();
    expect(result.current.searchCriteria).toBeNull();
    expect(result.current.isSearching).toBe(false);
    expect(showNotification).not.toHaveBeenCalled();
  });

  test('ignores a stale findMatches failure after cancel and a new search', async () => {
    const setActiveTab = vi.fn();
    const showNotification = vi.fn();
    const firstMatches = deferred();
    api.createTrip
      .mockResolvedValueOnce({ id: 808, seats: 1 })
      .mockResolvedValueOnce({ id: 909, seats: 1 });
    api.findMatches
      .mockReturnValueOnce(firstMatches.promise)
      .mockResolvedValueOnce([]);
    api.cancelTrip.mockResolvedValue({ deleted: true });

    const { result } = renderHook(() =>
      useTripSearch({
        currentUser: { id: 1, name: 'Test' },
        setCurrentUser: vi.fn(),
        setActiveTrip: vi.fn(),
        setActiveTab,
        showNotification,
      }),
    );

    let firstSearch;
    await act(async () => {
      firstSearch = result.current.handleSearch({
        role: 'passenger',
        from: 'Джал',
        to: 'ЦУМ',
        time: '09:00',
        date: '2026-12-01',
        seats: 1,
        price: 0,
      });
      await Promise.resolve();
    });
    await waitFor(() => expect(api.findMatches).toHaveBeenCalledTimes(1));
    expect(result.current.myTripId).toBe(808);

    await act(async () => {
      await result.current.handleCancelSearch();
    });
    expect(api.cancelTrip).toHaveBeenCalledTimes(1);
    expect(api.cancelTrip).toHaveBeenCalledWith(808);

    await act(async () => {
      await result.current.handleSearch({
        role: 'passenger',
        from: 'Аламедин',
        to: 'ЦУМ',
        time: '10:00',
        date: '2026-12-02',
        seats: 1,
        price: 0,
      });
    });
    expect(result.current.myTripId).toBe(909);
    expect(result.current.searchCriteria.from).toBe('Аламедин');

    await act(async () => {
      firstMatches.reject(new Error('Сеть недоступна'));
      await firstSearch;
    });

    expect(api.cancelTrip).toHaveBeenCalledTimes(1);
    expect(result.current.myTripId).toBe(909);
    expect(result.current.searchCriteria.from).toBe('Аламедин');
    expect(result.current.isSearching).toBe(false);
    expect(showNotification).not.toHaveBeenCalledWith('Ошибка', 'Сеть недоступна');
  });

  test('cancels the created trip when unmounted during findMatches', async () => {
    const matchesDeferred = deferred();
    api.createTrip.mockResolvedValue({ id: 606, seats: 1 });
    api.findMatches.mockReturnValue(matchesDeferred.promise);
    api.cancelTrip.mockResolvedValue({ deleted: true });

    const { result, unmount } = renderHook(() =>
      useTripSearch({
        currentUser: { id: 1, name: 'Test' },
        setCurrentUser: vi.fn(),
        setActiveTrip: vi.fn(),
        setActiveTab: vi.fn(),
        showNotification: vi.fn(),
      }),
    );

    let searchPromise;
    await act(async () => {
      searchPromise = result.current.handleSearch({
        role: 'passenger',
        from: 'Джал',
        to: 'ЦУМ',
        time: '09:00',
        date: '2026-12-01',
        seats: 1,
        price: 0,
      });
      await Promise.resolve();
    });
    await waitFor(() => expect(api.findMatches).toHaveBeenCalled());

    unmount();
    await act(async () => {
      matchesDeferred.resolve([]);
      await searchPromise;
    });

    expect(api.cancelTrip).toHaveBeenCalledWith(606);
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

  test('keeps Dashboard mounted (does not navigate to matches) when createTrip fails', async () => {
    const setActiveTab = vi.fn();
    const showNotification = vi.fn();
    api.createTrip.mockRejectedValue(Object.assign(new Error('Лимит 3 поездки'), { status: 429 }));

    const { result } = renderHook(() =>
      useTripSearch({
        currentUser: { id: 1, name: 'Test', trips_today: 3 },
        setCurrentUser: vi.fn(),
        setActiveTrip: vi.fn(),
        setActiveTab,
        showNotification,
      }),
    );

    await act(async () => {
      await result.current.handleSearch({
        role: 'driver',
        from: 'Джал',
        to: 'ЦУМ',
        time: '09:00',
        date: '2026-12-26',
        seats: 3,
        price: 100,
      });
    });

    expect(setActiveTab).not.toHaveBeenCalled();
    expect(result.current.isSearching).toBe(false);
    expect(showNotification).toHaveBeenCalledWith('Ошибка', 'Лимит 3 поездки');
  });
});
