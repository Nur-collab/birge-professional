import React from 'react';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import Matches from './Matches';
import { api } from '../utils/api';
import { loadMatchRequestIds, saveMatchRequestIds } from '../utils/matchRequestStorage';

vi.mock('../utils/api', () => ({
  API_URL: 'http://api.test',
  api: {
    checkRequestsStatuses: vi.fn().mockResolvedValue([]),
    createSseTicket: vi.fn(),
    findMatches: vi.fn().mockResolvedValue([]),
    sendTripRequest: vi.fn(),
    getTripInquiries: vi.fn().mockResolvedValue({ is_owner: true, threads: [] }),
    sendTripInquiry: vi.fn().mockResolvedValue({ id: 1 }),
  },
}));

const baseProps = {
  matches: [
    {
      id: 42,
      role: 'driver',
      from: 'Ала-Арча',
      to: 'ЦУМ',
      time: '08:15',
      date: null,
      price_per_seat: 0,
      seats: 3,
      seats_taken: 1,
      match_type: 'exact',
      user: {
        id: 7,
        name: 'Водитель',
        photo: '/avatar.png',
        trust_rating: 4.9,
        is_verified: true,
        car_model: 'Toyota',
      },
    },
  ],
  setMatches: vi.fn(),
  onConnect: vi.fn(),
  onCancel: vi.fn(),
  isLoading: false,
  searchCriteria: { role: 'passenger', from: 'Ала-Арча', to: 'ЦУМ' },
  currentUser: { id: 5 },
  activeTrip: null,
  onGoToActiveTrip: vi.fn(),
};

beforeEach(() => {
  localStorage.clear();
});

describe('Matches driver inquiries', () => {
  it('lets the driver start a conversation from a passenger card', async () => {
    const props = {
      ...baseProps,
      matches: [{
        id: 77,
        role: 'passenger',
        from: 'Ала-Арча',
        to: 'ЦУМ',
        time: '08:15',
        date: null,
        user: {
          id: 9,
          name: 'Айгерим',
          photo: '/avatar.png',
          trust_rating: 4.9,
          is_verified: false,
        },
      }],
      searchCriteria: { role: 'driver', from: 'Ала-Арча', to: 'ЦУМ', time: '08:15' },
      currentUser: { id: 1 },
      myTripId: 12,
    };

    render(<Matches {...props} />);

    fireEvent.click(screen.getByRole('button', { name: 'Написать' }));

    expect(await screen.findByText('Кому: Айгерим')).toBeInTheDocument();
    const input = screen.getByLabelText('Например: во сколько выезд или можно с рюкзаком?');
    fireEvent.change(input, { target: { value: 'Я рядом, могу забрать' } });
    fireEvent.click(screen.getByRole('button', { name: 'Отправить' }));

    await waitFor(() => {
      expect(api.sendTripInquiry).toHaveBeenCalledWith(12, 'Я рядом, могу забрать', 9);
    });
  });

  it('routes profile modal ask button through the driver listing', async () => {
    api.sendTripInquiry.mockClear();
    const props = {
      ...baseProps,
      matches: [{
        id: 77,
        role: 'passenger',
        from: 'Ала-Арча',
        to: 'ЦУМ',
        time: '08:15',
        date: null,
        user: {
          id: 9,
          name: 'Айгерим',
          photo: '/avatar.png',
          trust_rating: 4.9,
          is_verified: false,
        },
      }],
      searchCriteria: { role: 'driver', from: 'Ала-Арча', to: 'ЦУМ', time: '08:15' },
      currentUser: { id: 1 },
      myTripId: 12,
    };

    render(<Matches {...props} />);

    fireEvent.click(screen.getByRole('button', { name: 'Открыть профиль Айгерим' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Написать по объявлению' }));

    expect(await screen.findByText('Кому: Айгерим')).toBeInTheDocument();
    const input = screen.getByLabelText('Например: во сколько выезд или можно с рюкзаком?');
    fireEvent.change(input, { target: { value: 'Пишу из профиля' } });
    fireEvent.click(screen.getByRole('button', { name: 'Отправить' }));

    await waitFor(() => {
      expect(api.sendTripInquiry).toHaveBeenCalledWith(12, 'Пишу из профиля', 9);
    });
  });

  it('lets the driver open inquiries modal when matches list is empty', async () => {
    render(
      <Matches
        {...baseProps}
        matches={[]}
        searchCriteria={{ role: 'driver', from: 'Ала-Арча', to: 'ЦУМ', time: '08:15' }}
        currentUser={{ id: 1 }}
        myTripId={12}
      />,
    );

    fireEvent.click(screen.getByRole('button', { name: 'Вопросы' }));
    expect(await screen.findByRole('dialog')).toBeInTheDocument();
  });

  it('shows sender unread badges on header Вопросы button and matching passenger card', () => {
    render(
      <Matches
        {...baseProps}
        matches={[{
          id: 77,
          role: 'passenger',
          from: 'Ала-Арча',
          to: 'ЦУМ',
          time: '08:15',
          date: null,
          user: {
            id: 9,
            name: 'Айгерим',
            photo: '/avatar.png',
            trust_rating: 4.9,
            is_verified: false,
          },
        }]}
        searchCriteria={{ role: 'driver', from: 'Ала-Арча', to: 'ЦУМ', time: '08:15' }}
        currentUser={{ id: 1 }}
        myTripId={12}
        inquiryUnread={{
          total: 2,
          byTrip: {
            12: {
              count: 2,
              lastAskerId: 9,
              lastSenderName: 'Айгерим',
              senders: { 9: { name: 'Айгерим', count: 2 } },
            },
          },
        }}
      />,
    );

    expect(screen.getByText('Айгерим (2)')).toBeInTheDocument();
    expect(screen.getByText('Новое (2)')).toBeInTheDocument();
  });
});

describe('Matches auto-poll', () => {
  afterEach(() => {
    vi.useRealTimers();
    vi.clearAllMocks();
  });

  it('loads the next match page with a 100-result offset', async () => {
    api.findMatches.mockReset();
    api.findMatches.mockResolvedValue([
      {
        ...baseProps.matches[0],
        id: 999,
      },
    ]);
    const setMatches = vi.fn();
    const page = Array.from({ length: 100 }, (_, index) => ({
      ...baseProps.matches[0],
      id: 1000 + index,
      user: { ...baseProps.matches[0].user, id: 100 + index },
    }));

    render(
      <Matches
        {...baseProps}
        matches={page}
        setMatches={setMatches}
        searchCriteria={{
          role: 'passenger',
          from: 'Ала-Арча',
          to: 'ЦУМ',
          time: '09:00',
          date: null,
        }}
        currentUser={{ id: 5 }}
        myTripId={null}
      />,
    );

    fireEvent.click(await screen.findByRole('button', { name: 'Далее' }));

    await waitFor(() => expect(api.findMatches).toHaveBeenCalledWith(
      5,
      'passenger',
      'Ала-Арча',
      'ЦУМ',
      '09:00',
      1,
      null,
      null,
      null,
      { limit: 100, offset: 100 },
    ));
    expect(setMatches).toHaveBeenCalled();
  });

  it('ignores an auto-poll response for the previous page', async () => {
    const setMatches = vi.fn();
    const page = Array.from({ length: 100 }, (_, index) => ({
      ...baseProps.matches[0],
      id: 1000 + index,
      user: { ...baseProps.matches[0].user, id: 100 + index },
    }));
    const nextPage = Array.from({ length: 100 }, (_, index) => ({
      ...baseProps.matches[0],
      id: 2000 + index,
      user: { ...baseProps.matches[0].user, id: 200 + index },
    }));
    const laterPage = Array.from({ length: 100 }, (_, index) => ({
      ...baseProps.matches[0],
      id: 3000 + index,
      user: { ...baseProps.matches[0].user, id: 300 + index },
    }));
    let resolvePoll;
    api.findMatches.mockReset();
    api.findMatches
      .mockResolvedValueOnce(nextPage)
      .mockReturnValueOnce(new Promise((resolve) => { resolvePoll = resolve; }))
      .mockResolvedValueOnce(laterPage);

    vi.useFakeTimers();
    render(
      <Matches
        {...baseProps}
        matches={page}
        setMatches={setMatches}
        searchCriteria={{
          role: 'passenger',
          from: 'Ала-Арча',
          to: 'ЦУМ',
          time: '09:00',
          date: null,
        }}
        currentUser={{ id: 5 }}
        myTripId={null}
      />,
    );

    fireEvent.click(screen.getByRole('button', { name: 'Далее' }));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(0);
    });
    expect(api.findMatches.mock.calls[0][9]).toEqual({ limit: 100, offset: 100 });

    await act(async () => {
      await vi.advanceTimersByTimeAsync(6000);
    });
    expect(api.findMatches.mock.calls[1][9]).toEqual({ limit: 100, offset: 100 });

    fireEvent.click(screen.getByRole('button', { name: 'Далее' }));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(0);
    });
    expect(api.findMatches.mock.calls[2][9]).toEqual({ limit: 100, offset: 200 });

    await act(async () => {
      resolvePoll([{ ...baseProps.matches[0], id: 777 }]);
      await Promise.resolve();
    });
    expect(setMatches).toHaveBeenCalledTimes(2);
    expect(setMatches.mock.calls.at(-1)[0][0].id).toBe(3000);
  });

  it('ignores a poll response that resolves while a new page request is in flight', async () => {
    const setMatches = vi.fn();
    const page = Array.from({ length: 100 }, (_, index) => ({
      ...baseProps.matches[0],
      id: 1000 + index,
      user: { ...baseProps.matches[0].user, id: 100 + index },
    }));
    const nextPage = Array.from({ length: 100 }, (_, index) => ({
      ...baseProps.matches[0],
      id: 2000 + index,
      user: { ...baseProps.matches[0].user, id: 200 + index },
    }));
    const laterPage = Array.from({ length: 100 }, (_, index) => ({
      ...baseProps.matches[0],
      id: 3000 + index,
      user: { ...baseProps.matches[0].user, id: 300 + index },
    }));
    let resolvePoll;
    let resolvePage;
    api.findMatches.mockReset();
    api.findMatches
      .mockResolvedValueOnce(nextPage)
      .mockReturnValueOnce(new Promise((resolve) => { resolvePoll = resolve; }))
      .mockReturnValueOnce(new Promise((resolve) => { resolvePage = resolve; }));

    vi.useFakeTimers();
    render(
      <Matches
        {...baseProps}
        matches={page}
        setMatches={setMatches}
        searchCriteria={{
          role: 'passenger',
          from: 'Ала-Арча',
          to: 'ЦУМ',
          time: '09:00',
          date: null,
        }}
        currentUser={{ id: 5 }}
        myTripId={null}
      />,
    );

    fireEvent.click(screen.getByRole('button', { name: 'Далее' }));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(0);
    });
    expect(api.findMatches.mock.calls[0][9]).toEqual({ limit: 100, offset: 100 });
    expect(setMatches).toHaveBeenCalledTimes(1);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(6000);
    });
    expect(api.findMatches.mock.calls[1][9]).toEqual({ limit: 100, offset: 100 });

    // Start a new page request. Its response is still pending when the poll
    // for the old page resolves.
    fireEvent.click(screen.getByRole('button', { name: 'Далее' }));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(0);
    });
    expect(api.findMatches.mock.calls[2][9]).toEqual({ limit: 100, offset: 200 });

    await act(async () => {
      resolvePoll([{ ...baseProps.matches[0], id: 777 }]);
      await Promise.resolve();
    });
    expect(setMatches).toHaveBeenCalledTimes(1);

    await act(async () => {
      resolvePage(laterPage);
      await Promise.resolve();
    });
    expect(setMatches).toHaveBeenCalledTimes(2);
    expect(setMatches.mock.calls.at(-1)[0][0].id).toBe(3000);
  });

  it('returns to the first page when the current page becomes empty', async () => {
    const setMatches = vi.fn();
    const page = Array.from({ length: 100 }, (_, index) => ({
      ...baseProps.matches[0],
      id: 1000 + index,
      user: { ...baseProps.matches[0].user, id: 100 + index },
    }));
    const nextPageCard = { ...baseProps.matches[0], id: 999 };
    const firstPageCard = { ...baseProps.matches[0], id: 111 };
    api.findMatches.mockReset();
    api.findMatches.mockResolvedValueOnce([nextPageCard]);

    vi.useFakeTimers();
    render(
      <Matches
        {...baseProps}
        matches={page}
        setMatches={setMatches}
        searchCriteria={{
          role: 'passenger',
          from: 'Ала-Арча',
          to: 'ЦУМ',
          time: '09:00',
          date: null,
        }}
        currentUser={{ id: 5 }}
        myTripId={null}
      />,
    );

    fireEvent.click(screen.getByRole('button', { name: 'Далее' }));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(0);
    });

    api.findMatches.mockImplementation((...args) => Promise.resolve(
      args[9]?.offset === 100 ? [] : [firstPageCard],
    ));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(6000);
    });

    expect(api.findMatches.mock.calls.slice(-2).map((call) => call[9])).toEqual([
      { limit: 100, offset: 100 },
      { limit: 100, offset: 0 },
    ]);
    expect(setMatches.mock.calls.at(-1)[0][0].id).toBe(111);
  });

  it('polls current page ids together with tracked request ids', async () => {
    vi.useFakeTimers();
    api.checkRequestsStatuses.mockClear();
    api.sendTripRequest.mockResolvedValue({});
    const firstCard = { ...baseProps.matches[0], id: 42 };
    const secondCard = { ...baseProps.matches[0], id: 999 };
    const criteria = {
      role: 'passenger',
      from: 'Ала-Арча',
      to: 'ЦУМ',
      time: '09:00',
      date: null,
    };

    const { rerender } = render(
      <Matches
        {...baseProps}
        matches={[firstCard]}
        searchCriteria={criteria}
        currentUser={{ id: 5 }}
        myTripId={12}
      />,
    );

    await act(async () => {
      await vi.advanceTimersByTimeAsync(15000);
    });
    expect(api.checkRequestsStatuses).toHaveBeenCalledWith([42]);

    fireEvent.click(screen.getByRole('button', { name: 'Запросить поездку' }));
    await act(async () => {
      await Promise.resolve();
    });

    await act(async () => {
      rerender(
        <Matches
          {...baseProps}
          matches={[secondCard]}
          searchCriteria={criteria}
          currentUser={{ id: 5 }}
          myTripId={12}
        />,
      );
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(15000);
    });
    expect(api.checkRequestsStatuses).toHaveBeenLastCalledWith([42, 999]);
  });

  it('keeps tracked request ids after a reload and polls them with another page', async () => {
    vi.useFakeTimers();
    api.checkRequestsStatuses.mockClear();
    api.sendTripRequest.mockResolvedValue({});
    const firstCard = { ...baseProps.matches[0], id: 42 };
    const secondCard = { ...baseProps.matches[0], id: 999 };
    const criteria = {
      role: 'passenger',
      from: 'Ала-Арча',
      to: 'ЦУМ',
      time: '09:00',
      date: null,
    };

    const firstSession = render(
      <Matches
        {...baseProps}
        matches={[firstCard]}
        searchCriteria={criteria}
        currentUser={{ id: 5 }}
        myTripId={12}
      />,
    );

    fireEvent.click(screen.getByRole('button', { name: 'Запросить поездку' }));
    await act(async () => {
      await Promise.resolve();
    });
    expect(loadMatchRequestIds(5, 12)).toEqual([42]);

    firstSession.unmount();
    api.checkRequestsStatuses.mockClear();
    api.findMatches.mockResolvedValue([]);

    render(
      <Matches
        {...baseProps}
        matches={[secondCard]}
        searchCriteria={criteria}
        currentUser={{ id: 5 }}
        myTripId={12}
      />,
    );

    await act(async () => {
      await vi.advanceTimersByTimeAsync(15000);
    });
    expect(api.checkRequestsStatuses).toHaveBeenCalledWith([42, 999]);
  });

  it('polls with the created trip id and its seats', async () => {
    vi.useFakeTimers();
    api.findMatches.mockClear();

    render(
      <Matches
        {...baseProps}
        matches={[]}
        searchCriteria={{
          role: 'driver',
          from: 'Ала-Арча',
          to: 'ЦУМ',
          time: '08:15',
          date: null,
          seats: 2,
        }}
        currentUser={{ id: 5 }}
        myTripId={12}
      />,
    );

    await act(async () => {
      await vi.advanceTimersByTimeAsync(6000);
    });

    expect(api.findMatches).toHaveBeenCalledWith(
      5,
      'driver',
      'Ала-Арча',
      'ЦУМ',
      '08:15',
      2,
      null,
      null,
      12,
      { limit: 100, offset: 0 },
      { poll: true },
    );
  });

  it('hides Next button on an exact 100-item page when X-Has-More is false and renders date reset empty state', () => {
    const page = Array.from({ length: 100 }, (_, index) => ({
      ...baseProps.matches[0],
      id: 1000 + index,
      date: '2026-12-12',
      user: { ...baseProps.matches[0].user, id: 100 + index },
    }));
    Object.defineProperty(page, 'hasMore', { value: false, enumerable: false });

    const { rerender } = render(
      <Matches
        {...baseProps}
        matches={page}
        searchCriteria={{
          role: 'passenger',
          from: 'Ала-Арча',
          to: 'ЦУМ',
          time: '09:00',
          date: null,
        }}
        currentUser={{ id: 5 }}
        myTripId={null}
      />,
    );

    expect(screen.queryByRole('button', { name: 'Далее' })).toBeNull();

    // Selecting a date chip when a subsequent page lacks that date renders a reset prompt instead of a blank list.
    const multiDate = [
      { ...baseProps.matches[0], id: 1, date: '2099-05-15' },
      { ...baseProps.matches[0], id: 2, date: '2099-05-16' },
    ];
    rerender(
      <Matches
        {...baseProps}
        matches={multiDate}
        searchCriteria={{
          role: 'passenger',
          from: 'Ала-Арча',
          to: 'ЦУМ',
          time: '09:00',
          date: null,
        }}
        currentUser={{ id: 5 }}
        myTripId={null}
      />,
    );
    fireEvent.click(screen.getByRole('button', { name: /16 мая/i }));
    const nextOnlyFirstDate = [
      { ...baseProps.matches[0], id: 3, date: '2099-05-15' },
      { ...baseProps.matches[0], id: 4, date: '2099-05-17' },
    ];
    rerender(
      <Matches
        {...baseProps}
        matches={nextOnlyFirstDate}
        searchCriteria={{
          role: 'passenger',
          from: 'Ала-Арча',
          to: 'ЦУМ',
          time: '09:00',
          date: null,
        }}
        currentUser={{ id: 5 }}
        myTripId={null}
      />,
    );
    expect(screen.getByRole('button', { name: 'Показать все даты' })).toBeInTheDocument();
  });
});

describe('Matches requester SSE', () => {
  let eventSources;

  beforeEach(() => {
    eventSources = [];
    api.createSseTicket.mockReset().mockResolvedValue({
      ticket: 'requester-ticket',
      expires_in: 60,
    });

    global.EventSource = class FakeEventSource {
      static CLOSED = 2;

      constructor(url) {
        this.url = url;
        this.readyState = 0;
        this.listeners = {};
        this.close = vi.fn();
        eventSources.push(this);
      }

      addEventListener(type, handler) {
        this.listeners[type] = handler;
      }
    };
  });

  afterEach(() => {
    vi.clearAllMocks();
    delete global.EventSource;
  });

  it('uses accepted event data when the trip is on another page', async () => {
    baseProps.onConnect.mockClear();
    const firstCard = { ...baseProps.matches[0], id: 42 };
    const acceptedCard = {
      ...baseProps.matches[0],
      id: 999,
      user: { ...baseProps.matches[0].user, id: 55, name: 'Айбек' },
    };
    const criteria = {
      role: 'passenger',
      from: 'Ала-Арча',
      to: 'ЦУМ',
      time: '09:00',
      date: null,
    };

    const { rerender } = render(
      <Matches
        {...baseProps}
        matches={[firstCard]}
        searchCriteria={criteria}
        myTripId={12}
      />,
    );
    await waitFor(() => expect(eventSources).toHaveLength(1));

    act(() => {
      eventSources[0].listeners.request_update({
        data: JSON.stringify({
          status: 'accepted',
          trip_id: 999,
          driver_id: 55,
          driver_name: 'Айбек',
          driver_car_model: 'Toyota',
        }),
      });
    });

    await waitFor(() => expect(baseProps.onConnect).toHaveBeenCalled());
    const connectedTrip = baseProps.onConnect.mock.calls[0][0];
    expect(connectedTrip).toMatchObject({
      id: 999,
      user: { name: 'Айбек', car_model: 'Toyota' },
      requestInfo: { driver_car_model: 'Toyota' },
    });
    expect(connectedTrip.id).not.toBe(firstCard.id);

    // The accepted status stays keyed by trip id when its page is opened.
    rerender(
      <Matches
        {...baseProps}
        matches={[acceptedCard]}
        searchCriteria={criteria}
        myTripId={12}
      />,
    );
    expect(await screen.findByText('Водитель принял — открываем чат')).toBeInTheDocument();
  });

  it('checks saved requests immediately after reload while SSE is open', async () => {
    baseProps.onConnect.mockClear();
    saveMatchRequestIds(5, 12, [42]);
    api.findMatches.mockResolvedValue([]);
    let resolveStatuses;
    api.checkRequestsStatuses.mockReset().mockReturnValue(
      new Promise((resolve) => { resolveStatuses = resolve; }),
    );
    const otherPageCard = { ...baseProps.matches[0], id: 999 };
    const restoredCard = { ...baseProps.matches[0], id: 42 };
    const criteria = {
      role: 'passenger',
      from: 'Ала-Арча',
      to: 'ЦУМ',
      time: '09:00',
      date: null,
    };

    const { rerender } = render(
      <Matches
        {...baseProps}
        matches={[otherPageCard]}
        searchCriteria={criteria}
        myTripId={12}
      />,
    );

    await waitFor(() => expect(api.checkRequestsStatuses).toHaveBeenCalledWith([42]));
    await waitFor(() => expect(eventSources).toHaveLength(1));
    act(() => {
      eventSources[0].onopen();
    });
    await act(async () => {
      resolveStatuses([{
        trip_id: 42,
        status: 'accepted',
        driver_id: 7,
        driver_name: 'Водитель',
      }]);
      await Promise.resolve();
    });

    await waitFor(() => expect(baseProps.onConnect).toHaveBeenCalledWith(
      expect.objectContaining({ id: 42 }),
    ));
    rerender(
      <Matches
        {...baseProps}
        matches={[restoredCard]}
        searchCriteria={criteria}
        myTripId={12}
      />,
    );
    expect(await screen.findByText('Водитель принял — открываем чат')).toBeInTheDocument();
  });

  it('does not downgrade a declined status when the send response arrives later', async () => {
    let resolveSend;
    api.sendTripRequest.mockReturnValueOnce(
      new Promise((resolve) => { resolveSend = resolve; }),
    );
    const card = { ...baseProps.matches[0], id: 42 };

    render(
      <Matches
        {...baseProps}
        matches={[card]}
        searchCriteria={{
          role: 'passenger',
          from: 'Ала-Арча',
          to: 'ЦУМ',
          time: '09:00',
          date: null,
        }}
        myTripId={12}
      />,
    );

    await waitFor(() => expect(eventSources).toHaveLength(1));
    fireEvent.click(screen.getByRole('button', { name: 'Запросить поездку' }));
    act(() => {
      eventSources[0].listeners.request_update({
        data: JSON.stringify({ status: 'declined', trip_id: 42 }),
      });
    });
    expect(await screen.findByText('Запрос отклонён')).toBeInTheDocument();

    await act(async () => {
      resolveSend({});
      await Promise.resolve();
    });
    expect(screen.getByText('Запрос отклонён')).toBeInTheDocument();
    expect(screen.queryByText('Ожидаем ответ водителя')).toBeNull();
  });

  it('opens requester SSE only after the passenger trip exists and closes it when the trip is gone', async () => {
    const { rerender } = render(<Matches {...baseProps} myTripId={null} />);

    await new Promise((resolve) => setTimeout(resolve, 40));
    expect(api.createSseTicket).not.toHaveBeenCalled();
    expect(eventSources).toHaveLength(0);

    rerender(<Matches {...baseProps} myTripId={12} />);

    await waitFor(() => expect(api.createSseTicket).toHaveBeenCalledWith('requester'));
    expect(eventSources).toHaveLength(1);
    expect(eventSources[0].url).toBe(
      'http://api.test/trip-requests/events/5?ticket=requester-ticket'
    );

    rerender(<Matches {...baseProps} myTripId={null} />);

    await waitFor(() => expect(eventSources[0].close).toHaveBeenCalled());
  });

  it('stops retrying the requester ticket after a terminal 403', async () => {
    vi.useFakeTimers();
    try {
      api.createSseTicket.mockRejectedValue(
        Object.assign(new Error('No active trip for this SSE stream'), { status: 403 })
      );

      render(<Matches {...baseProps} myTripId={12} />);

      await act(async () => {
        await Promise.resolve();
      });
      expect(api.createSseTicket).toHaveBeenCalledTimes(1);

      await act(async () => {
        await vi.advanceTimersByTimeAsync(16000);
      });

      expect(api.createSseTicket).toHaveBeenCalledTimes(1);
      expect(eventSources).toHaveLength(0);
    } finally {
      vi.useRealTimers();
    }
  });

  it('resets sending state so user can retry when sendTripRequest fails', async () => {
    api.sendTripRequest.mockRejectedValueOnce(new Error('Сбой сети'));
    const card = { ...baseProps.matches[0], id: 42 };

    render(
      <Matches
        {...baseProps}
        matches={[card]}
        searchCriteria={{
          role: 'passenger',
          from: 'Ала-Арча',
          to: 'ЦУМ',
          time: '09:00',
          date: null,
        }}
        myTripId={12}
      />,
    );

    const reqBtn = screen.getByRole('button', { name: 'Запросить поездку' });
    fireEvent.click(reqBtn);

    expect(await screen.findByText('Сбой сети')).toBeInTheDocument();
    const retryBtn = screen.getByRole('button', { name: 'Запросить поездку' });
    expect(retryBtn).toBeEnabled();
  });

  it('removes trip on trip_completed SSE event without launching onConnect', async () => {
    const onConnect = vi.fn();
    const setMatches = vi.fn();
    const card = { ...baseProps.matches[0], id: 42 };

    render(
      <Matches
        {...baseProps}
        matches={[card]}
        setMatches={setMatches}
        onConnect={onConnect}
        myTripId={12}
      />,
    );

    await waitFor(() => expect(eventSources).toHaveLength(1));
    act(() => {
      eventSources[0].listeners.request_update({
        data: JSON.stringify({ event: 'trip_completed', trip_id: 42 }),
      });
    });

    expect(onConnect).not.toHaveBeenCalled();
    expect(setMatches).toHaveBeenCalled();
  });
});
