import { act, renderHook, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import useIncomingRequests from './useIncomingRequests';
import { api } from '../utils/api';
import { showSystemNotificationSafely } from '../utils/platform';

vi.mock('../utils/platform', async (importOriginal) => {
  const actual = await importOriginal();
  return {
    ...actual,
    showSystemNotificationSafely: vi.fn(),
  };
});

describe('useIncomingRequests', () => {
  let audioInstances;
  let eventSources;

  beforeEach(() => {
    audioInstances = [];
    eventSources = [];
    showSystemNotificationSafely.mockClear();

    global.AudioContext = class FakeAudioContext {
      constructor() {
        this.state = 'running';
        this.currentTime = 0;
        this.destination = {};
        this.close = vi.fn().mockResolvedValue(undefined);
        this.resume = vi.fn().mockResolvedValue(undefined);
        audioInstances.push(this);
      }
      createOscillator() {
        return {
          connect: vi.fn(),
          frequency: { setValueAtTime: vi.fn() },
          start: vi.fn(),
          stop: vi.fn(),
        };
      }
      createGain() {
        return {
          connect: vi.fn(),
          gain: {
            setValueAtTime: vi.fn(),
            exponentialRampToValueAtTime: vi.fn(),
          },
        };
      }
    };

    global.EventSource = class FakeEventSource {
      constructor(url) {
        this.url = url;
        this.listeners = {};
        this.close = vi.fn();
        eventSources.push(this);
      }
      addEventListener(type, fn) {
        this.listeners[type] = fn;
      }
    };
  });

  afterEach(() => {
    vi.restoreAllMocks();
    delete global.AudioContext;
    delete global.EventSource;
  });

  it('subscribes to driver SSE, surfaces incoming requests immediately, and closes AudioContext on unmount', async () => {
    vi.spyOn(api, 'getIncomingRequests').mockResolvedValue([]);
    vi.spyOn(api, 'createSseTicket').mockResolvedValue({ ticket: 'driver-sse-ticket', expires_in: 60 });

    const { result, unmount } = renderHook(() =>
      useIncomingRequests({
        currentUser: { id: 5 },
        myTripId: 12,
        activeTrip: null,
        isDriver: true,
      })
    );

    await waitFor(() => expect(eventSources).toHaveLength(1));
    expect(eventSources[0].url).toContain('/trip-requests/driver-events/5?ticket=driver-sse-ticket');

    act(() => {
      eventSources[0].listeners.new_request?.({
        data: JSON.stringify({
          id: 44,
          trip_id: 12,
          status: 'pending',
          requester_name: 'Айбек',
        }),
      });
    });

    expect(result.current.incomingRequest?.id).toBe(44);
    expect(result.current.pendingRequestCount).toBe(1);
    expect(audioInstances).toHaveLength(1);

    act(() => {
      eventSources[0].listeners.new_request?.({
        data: JSON.stringify({
          id: 45,
          trip_id: 12,
          status: 'pending',
          requester_name: 'Бермет',
        }),
      });
    });

    // Queues the second request instead of overwriting the open first modal.
    expect(result.current.incomingRequest?.id).toBe(44);
    act(() => {
      result.current.dismissIncomingRequest();
    });
    expect(result.current.incomingRequest?.id).toBe(45);

    // Reuses the same AudioContext across notifications instead of leaking one per event.
    expect(audioInstances).toHaveLength(1);

    unmount();
    expect(eventSources[0].close).toHaveBeenCalled();
    expect(audioInstances[0].close).toHaveBeenCalledOnce();
  });

  it('does not replay sound or system notifications for requests already pending on mount', async () => {
    vi.spyOn(api, 'getIncomingRequests').mockResolvedValue([
      { id: 44, trip_id: 12, status: 'pending', requester_name: 'Айбек' },
      { id: 45, trip_id: 12, status: 'pending', requester_name: 'Бермет' },
    ]);
    vi.spyOn(api, 'createSseTicket').mockResolvedValue({ ticket: 'driver-sse-ticket', expires_in: 60 });

    const { result } = renderHook(() =>
      useIncomingRequests({
        currentUser: { id: 5 },
        myTripId: 12,
        activeTrip: null,
        isDriver: true,
      })
    );

    await waitFor(() => expect(result.current.pendingRequestCount).toBe(2));

    // The modal still opens for the first pending request, but the driver
    // gets no sound and no system notification for work that arrived earlier.
    expect(result.current.incomingRequest?.id).toBe(44);
    expect(audioInstances).toHaveLength(0);
    expect(showSystemNotificationSafely).not.toHaveBeenCalled();
  });

  it('keeps an SSE request that arrives while the first snapshot is in flight', async () => {
    const first = { id: 44, trip_id: 12, status: 'pending', requester_name: 'Айбек' };
    const late = { id: 45, trip_id: 12, status: 'pending', requester_name: 'Бермет' };
    let resolveSnapshot;
    const snapshot = new Promise((resolve) => {
      resolveSnapshot = resolve;
    });
    vi.spyOn(api, 'getIncomingRequests')
      .mockReturnValueOnce(snapshot)
      .mockResolvedValue([first, late]);
    vi.spyOn(api, 'createSseTicket').mockResolvedValue({ ticket: 'driver-sse-ticket', expires_in: 60 });

    const { result } = renderHook(() =>
      useIncomingRequests({
        currentUser: { id: 5 },
        myTripId: 12,
        activeTrip: null,
        isDriver: true,
      })
    );

    await waitFor(() => expect(eventSources).toHaveLength(1));

    // The new request arrives on SSE while the first snapshot is still open.
    act(() => {
      eventSources[0].listeners.new_request?.({ data: JSON.stringify(late) });
    });
    expect(result.current.incomingRequest?.id).toBe(45);
    expect(result.current.pendingRequestCount).toBe(1);
    expect(audioInstances).toHaveLength(1);

    // The snapshot was taken before the new request, so it does not include it.
    await act(async () => {
      resolveSnapshot([first]);
      await snapshot;
    });

    await waitFor(() => expect(result.current.pendingRequestCount).toBe(2));
    expect(audioInstances).toHaveLength(1);
    expect(showSystemNotificationSafely).toHaveBeenCalledTimes(1);

    // The request survived the snapshot merge and still has its modal.
    act(() => {
      result.current.dismissIncomingRequest();
    });
    expect(result.current.incomingRequest?.id).toBe(45);
  });

  it('counts an SSE request once when the first snapshot already includes it', async () => {
    const late = { id: 45, trip_id: 12, status: 'pending', requester_name: 'Бермет' };
    let resolveSnapshot;
    const snapshot = new Promise((resolve) => {
      resolveSnapshot = resolve;
    });
    vi.spyOn(api, 'getIncomingRequests')
      .mockReturnValueOnce(snapshot)
      .mockResolvedValue([late]);
    vi.spyOn(api, 'createSseTicket').mockResolvedValue({ ticket: 'driver-sse-ticket', expires_in: 60 });

    const { result } = renderHook(() =>
      useIncomingRequests({
        currentUser: { id: 5 },
        myTripId: 12,
        activeTrip: null,
        isDriver: true,
      })
    );

    await waitFor(() => expect(eventSources).toHaveLength(1));
    act(() => {
      eventSources[0].listeners.new_request?.({ data: JSON.stringify(late) });
    });
    expect(result.current.pendingRequestCount).toBe(1);

    // This snapshot already has the request, so the count must not grow to 2
    // and the queue must not hold two copies of it.
    await act(async () => {
      resolveSnapshot([late]);
      await snapshot;
    });
    expect(result.current.pendingRequestCount).toBe(1);
    expect(audioInstances).toHaveLength(1);
    expect(showSystemNotificationSafely).toHaveBeenCalledTimes(1);

    act(() => {
      result.current.dismissIncomingRequest();
    });
    expect(result.current.incomingRequest).toBeNull();
  });

  it('notifies once when a new request arrives after the initial snapshot', async () => {
    vi.useFakeTimers();
    try {
      const first = { id: 44, trip_id: 12, status: 'pending', requester_name: 'Айбек' };
      const second = { id: 45, trip_id: 12, status: 'pending', requester_name: 'Бермет' };
      vi.spyOn(api, 'getIncomingRequests')
        .mockResolvedValueOnce([first])
        .mockResolvedValueOnce([first, second]);
      vi.spyOn(api, 'createSseTicket').mockResolvedValue({ ticket: 'driver-sse-ticket', expires_in: 60 });

      const { result } = renderHook(() =>
        useIncomingRequests({
          currentUser: { id: 5 },
          myTripId: 12,
          activeTrip: null,
          isDriver: true,
        })
      );

      await act(async () => {
        await vi.advanceTimersByTimeAsync(0);
      });
      expect(result.current.pendingRequestCount).toBe(1);
      expect(audioInstances).toHaveLength(0);

      await act(async () => {
        await vi.advanceTimersByTimeAsync(15000);
      });
      expect(result.current.pendingRequestCount).toBe(2);
      expect(audioInstances).toHaveLength(1);
      expect(showSystemNotificationSafely).toHaveBeenCalledTimes(1);
    } finally {
      vi.useRealTimers();
    }
  });

  it('does not open driver SSE for a passenger search trip', async () => {
    vi.spyOn(api, 'getIncomingRequests').mockResolvedValue([]);
    const ticketSpy = vi.spyOn(api, 'createSseTicket');

    renderHook(() =>
      useIncomingRequests({
        currentUser: { id: 5 },
        myTripId: 12,
        activeTrip: { id: 77, role: 'driver', user_id: 99 },
        isDriver: false,
      })
    );

    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(ticketSpy).not.toHaveBeenCalled();
    expect(eventSources).toHaveLength(0);
  });
});
