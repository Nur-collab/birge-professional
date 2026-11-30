import { act, renderHook } from '@testing-library/react';
import { beforeEach, describe, expect, test, vi } from 'vitest';
import useTripActions from './useTripActions';
import { api } from '../utils/api';

vi.mock('../utils/api', () => ({
  api: {
    updateTripStatus: vi.fn(),
    submitReview: vi.fn(),
    getCurrentUser: vi.fn(),
    respondToRequest: vi.fn(),
    cancelTrip: vi.fn(),
  },
}));

const activeTrip = {
  id: 42,
  user: { id: 7, name: 'Айгуль', trust_rating: 4.9 },
  isDriver: true,
};

function setup(overrides = {}) {
  const props = {
    activeTrip,
    currentUser: { id: 1, name: 'Эрмек' },
    incomingRequest: null,
    orphanedTrip: null,
    setActiveTrip: vi.fn(),
    setActiveTab: vi.fn(),
    setCurrentUser: vi.fn(),
    setMatches: vi.fn(),
    setMyTripId: vi.fn(),
    setOrphanedTrip: vi.fn(),
    setSearchCriteria: vi.fn(),
    setShowReview: vi.fn(),
    setUnreadCount: vi.fn(),
    dismissIncomingRequest: vi.fn(),
    decrementPendingRequestCount: vi.fn(),
    showNotification: vi.fn(),
    ...overrides,
  };
  return { ...renderHook(() => useTripActions(props)), props };
}

describe('useTripActions — trip completion', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  test('finishing a trip marks it completed before showing the review modal', async () => {
    api.updateTripStatus.mockResolvedValue({ id: 42, status: 'completed' });
    const { result, props } = setup();

    await act(async () => {
      await result.current.handleFinishTrip();
    });

    expect(api.updateTripStatus).toHaveBeenCalledWith(42, 'completed');
    expect(api.updateTripStatus).toHaveBeenCalledTimes(1);
    expect(props.setShowReview).toHaveBeenCalledWith(true);
    expect(props.showNotification).not.toHaveBeenCalled();
  });

  test('a passenger whose request was already completed still gets the review modal', async () => {
    api.updateTripStatus.mockRejectedValue(
      Object.assign(new Error('Вы не участник этой поездки'), { status: 403 }),
    );
    const { result, props } = setup({
      activeTrip: { ...activeTrip, isDriver: false },
    });

    await act(async () => {
      await result.current.handleFinishTrip();
    });

    expect(props.setShowReview).toHaveBeenCalledWith(true);
    expect(props.showNotification).not.toHaveBeenCalled();
  });

  test('a server error keeps the trip active and surfaces the error', async () => {
    api.updateTripStatus.mockRejectedValue(
      Object.assign(new Error('Сервер недоступен'), { status: 500 }),
    );
    const { result, props } = setup();

    await act(async () => {
      await result.current.handleFinishTrip();
    });

    expect(props.setShowReview).not.toHaveBeenCalled();
    expect(props.showNotification).toHaveBeenCalled();
  });

  test('driver sees 400/404 errors instead of hiding an unfinished trip', async () => {
    api.updateTripStatus.mockRejectedValue(
      Object.assign(new Error('Trip not found'), { status: 404 }),
    );
    const { result, props } = setup({
      activeTrip: { ...activeTrip, isDriver: true },
    });

    await act(async () => {
      await result.current.handleFinishTrip();
    });

    expect(props.setShowReview).not.toHaveBeenCalled();
    expect(props.showNotification).toHaveBeenCalled();
  });

  test('alreadyCompleted skips redundant status PATCH and clears stored trip', async () => {
    localStorage.setItem('birge_active_trip', JSON.stringify(activeTrip));
    const { result, props } = setup({
      activeTrip: { ...activeTrip, isDriver: false },
    });

    await act(async () => {
      await result.current.handleFinishTrip({ alreadyCompleted: true });
    });

    expect(api.updateTripStatus).not.toHaveBeenCalled();
    expect(props.setShowReview).toHaveBeenCalledWith(true);
    expect(localStorage.getItem('birge_active_trip')).toBeNull();
  });

  test('closing the review modal never sends completion a second time', async () => {
    const { result } = setup();

    await act(async () => {
      await result.current.handleReviewSkip();
    });

    expect(api.updateTripStatus).not.toHaveBeenCalled();
  });
});
