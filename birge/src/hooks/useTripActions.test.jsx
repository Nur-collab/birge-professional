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

  test('discarding a driver orphan cancels through the status endpoint', async () => {
    api.updateTripStatus.mockResolvedValue({ id: 77, status: 'cancelled' });
    const orphanedTrip = {
      found: true,
      trip_id: 77,
      role: 'driver',
      origin: 'Джал',
      destination: 'ЦУМ',
      time: '09:00',
    };
    const { result, props } = setup({ orphanedTrip });

    await act(async () => {
      await result.current.handleDiscardOrphan();
    });

    expect(api.updateTripStatus).toHaveBeenCalledWith(77, 'cancelled');
    expect(api.cancelTrip).not.toHaveBeenCalled();
    expect(props.setOrphanedTrip).toHaveBeenCalledWith(null);
  });

  test('discarding a passenger orphan hard-deletes the search', async () => {
    api.cancelTrip.mockResolvedValue({ deleted: true });
    const orphanedTrip = {
      found: true,
      trip_id: 78,
      role: 'passenger',
      origin: 'Джал',
      destination: 'ЦУМ',
      time: '09:00',
    };
    const { result, props } = setup({ orphanedTrip });

    await act(async () => {
      await result.current.handleDiscardOrphan();
    });

    expect(api.cancelTrip).toHaveBeenCalledWith(78);
    expect(api.updateTripStatus).not.toHaveBeenCalled();
    expect(props.setOrphanedTrip).toHaveBeenCalledWith(null);
  });

  test('discarding an accepted passenger orphan cancels participation through status', async () => {
    api.updateTripStatus.mockResolvedValue({ id: 79, status: 'passenger_cancelled' });
    const orphanedTrip = {
      found: true,
      trip_id: 79,
      role: 'passenger',
      driver_id: 9,
      origin: 'Джал',
      destination: 'ЦУМ',
      time: '09:00',
    };
    const { result, props } = setup({ orphanedTrip });

    await act(async () => {
      await result.current.handleDiscardOrphan();
    });

    expect(api.updateTripStatus).toHaveBeenCalledWith(79, 'passenger_cancelled');
    expect(api.cancelTrip).not.toHaveBeenCalled();
    expect(props.setOrphanedTrip).toHaveBeenCalledWith(null);
  });

  test('hydrated driver trip reviews explicit passenger instead of self, and skips when solo', async () => {
    api.updateTripStatus.mockResolvedValue({ id: 42, status: 'completed' });
    api.submitReview.mockResolvedValue({ id: 100 });
    const hydratedSelfTrip = {
      id: 42,
      role: 'driver',
      isDriver: true,
      user_id: 1,
      user: { id: 1, name: 'Эрмек' },
    };

    const solo = setup({ activeTrip: hydratedSelfTrip });
    await act(async () => {
      await solo.result.current.handleFinishTrip();
    });
    expect(solo.props.setShowReview).not.toHaveBeenCalled();

    const withPassenger = setup({ activeTrip: hydratedSelfTrip });
    await act(async () => {
      await withPassenger.result.current.handleFinishTrip({ partner: { id: 9, name: 'Алия' } });
    });
    expect(withPassenger.props.setShowReview).toHaveBeenCalledWith(true);
    expect(withPassenger.result.current.reviewPartner?.id).toBe(9);

    await act(async () => {
      await withPassenger.result.current.handleReviewSubmit(5, 'Отлично');
    });
    expect(api.submitReview).toHaveBeenCalledWith(9, 5, 'Отлично', 42);
  });

  test('driver finishing a trip with several passengers reviews each of them in turn', async () => {
    api.updateTripStatus.mockResolvedValue({ id: 42, status: 'completed' });
    api.submitReview.mockResolvedValue({ id: 101 });
    api.getCurrentUser.mockResolvedValue({ id: 1, name: 'Эрмек' });
    const selfTrip = {
      id: 42,
      role: 'driver',
      isDriver: true,
      user_id: 1,
      user: { id: 1, name: 'Эрмек' },
    };
    const { result, props } = setup({ activeTrip: selfTrip });

    await act(async () => {
      await result.current.handleFinishTrip({
        partners: [
          { id: 9, name: 'Алия' },
          { id: 10, name: 'Тимур' },
        ],
      });
    });
    expect(result.current.reviewPartner?.id).toBe(9);
    expect(props.setShowReview).toHaveBeenCalledWith(true);

    await act(async () => {
      await result.current.handleReviewSubmit(5, 'Отлично');
    });
    expect(api.submitReview).toHaveBeenCalledWith(9, 5, 'Отлично', 42);
    expect(result.current.reviewPartner?.id).toBe(10);

    await act(async () => {
      await result.current.handleReviewSubmit(4, 'Хорошо');
    });
    expect(api.submitReview).toHaveBeenCalledWith(10, 4, 'Хорошо', 42);
    expect(api.submitReview).toHaveBeenCalledTimes(2);
  });

  test('resuming an accepted passenger orphan opens /trips/:id instead of /matches', () => {
    const orphanedTrip = {
      found: true,
      trip_id: 79,
      status: 'matched',
      role: 'passenger',
      driver_id: 9,
      origin: 'Джал',
      destination: 'ЦУМ',
      time: '09:00',
    };
    const { result, props } = setup({ orphanedTrip });

    act(() => {
      result.current.handleResumeOrphan();
    });

    expect(props.setActiveTrip).toHaveBeenCalledWith(expect.objectContaining({ id: 79, driver_id: 9 }));
    expect(props.setActiveTab).toHaveBeenCalledWith('trip', 79);
    expect(props.setOrphanedTrip).toHaveBeenCalledWith(null);
  });

  test('handleAcceptRequest sets driver user_id and normalizes missing date to ISO instead of Сегодня', async () => {
    api.respondToRequest.mockResolvedValue({ ok: true });
    const incomingRequest = {
      id: 501,
      origin: 'Асанбай',
      destination: 'ЦУМ',
      time: '09:30',
      date: null,
      seats: 3,
      requester_name: 'Алия',
      requester_rating: null,
    };
    const { result, props } = setup({
      currentUser: { id: 7, name: 'Азамат' },
      incomingRequest,
      activeTrip: null,
    });

    await act(async () => {
      await result.current.handleAcceptRequest(501, 88, 99);
    });

    expect(props.setActiveTrip).toHaveBeenCalledWith(expect.objectContaining({
      id: 88,
      user_id: 7,
      isDriver: true,
      date: expect.stringMatching(/^\d{4}-\d{2}-\d{2}$/),
    }));
  });
});
