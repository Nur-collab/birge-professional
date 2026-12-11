import React from 'react';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import Matches from './Matches';
import { api } from '../utils/api';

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
    );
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
});
