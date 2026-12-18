import React from 'react';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, test, vi } from 'vitest';
import '../i18n';
import PublicProfileModal from './PublicProfileModal';
import TripInquiryModal from './TripInquiryModal';
import { api } from '../utils/api';

vi.mock('../utils/api', () => ({
  api: {
    getUserPublicProfile: vi.fn(),
    getTripInquiries: vi.fn(),
    sendTripInquiry: vi.fn(),
  },
}));

beforeEach(() => {
  vi.clearAllMocks();
});

describe('PublicProfileModal and TripInquiryModal', () => {
  test('renders car photo, bio, reviews, and triggers ask flow', async () => {
    api.getUserPublicProfile.mockResolvedValue({
      id: 7,
      name: 'Бакыт',
      photo: 'https://i.ibb.co/demo/avatar.jpg',
      trust_rating: 4.9,
      is_verified: true,
      registered_since: '2024',
      car_model: 'Toyota Camry',
      car_color: 'Белый',
      car_photo: 'https://i.ibb.co/demo/car.jpg',
      bio: 'Без курения, музыка тихо',
      reviews_count: 1,
      recent_reviews: [{ id: 11, author_name: 'Эрлан', rating: 5, text: 'Отлично доехали' }],
    });
    const onClose = vi.fn();
    const onAskTrip = vi.fn();
    const trip = { id: 42, origin: 'мкр. Асанбай', destination: 'ЦУМ (Центр)', time: '09:00' };

    render(
      <PublicProfileModal
        userId={7}
        trip={trip}
        onClose={onClose}
        onAskTrip={onAskTrip}
      />
    );

    expect(await screen.findByText('Без курения, музыка тихо')).toBeInTheDocument();
    expect(screen.getByAltText('Фото автомобиля')).toHaveAttribute('src', 'https://i.ibb.co/demo/car.jpg');
    expect(screen.getByText('Отлично доехали')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Написать по объявлению' }));
    expect(onClose).toHaveBeenCalledTimes(1);
    expect(onAskTrip).toHaveBeenCalledWith(trip);
  });

  test('loads pre-request inquiry messages and sends a reply', async () => {
    api.getTripInquiries
      .mockResolvedValueOnce({
        trip_id: 42,
        is_owner: false,
        threads: [
          {
            asker_id: 99,
            messages: [
              { id: 1, trip_id: 42, asker_id: 99, sender_id: 7, sender_name: 'Бакыт', text: 'Выезд в 09:00' },
            ],
          },
        ],
      })
      .mockResolvedValueOnce({
        trip_id: 42,
        is_owner: false,
        threads: [
          {
            asker_id: 99,
            messages: [
              { id: 1, trip_id: 42, asker_id: 99, sender_id: 7, sender_name: 'Бакыт', text: 'Выезд в 09:00' },
              { id: 2, trip_id: 42, asker_id: 99, sender_id: 99, sender_name: 'Я', text: 'Заберёте у Политеха?' },
            ],
          },
        ],
      });
    api.sendTripInquiry.mockResolvedValue({ id: 2 });

    render(
      <TripInquiryModal
        trip={{ id: 42, origin: 'мкр. Асанбай', destination: 'ЦУМ (Центр)', time: '09:00' }}
        currentUserId={99}
        onClose={vi.fn()}
      />
    );

    expect(await screen.findByText('Выезд в 09:00')).toBeInTheDocument();
    const input = screen.getByLabelText('Например: во сколько выезд или можно с рюкзаком?');
    fireEvent.change(input, { target: { value: 'Заберёте у Политеха?' } });
    fireEvent.click(screen.getByRole('button', { name: 'Отправить' }));

    await waitFor(() => {
      expect(api.sendTripInquiry).toHaveBeenCalledWith(42, 'Заберёте у Политеха?', null);
    });
    expect(await screen.findByText('Заберёте у Политеха?')).toBeInTheDocument();
  });

  test('guest marks the active inquiry thread read when opening the modal', async () => {
    const onMarkRead = vi.fn();
    api.getTripInquiries.mockResolvedValue({
      trip_id: 42,
      is_owner: false,
      threads: [
        {
          asker_id: 99,
          messages: [
            { id: 2, trip_id: 42, asker_id: 99, sender_id: 7, sender_name: 'Бакыт', text: 'Да, место есть' },
          ],
        },
      ],
    });

    render(
      <TripInquiryModal
        trip={{ id: 42, origin: 'мкр. Асанбай', destination: 'ЦУМ (Центр)', time: '09:00' }}
        currentUserId={99}
        unreadByAsker={{ 99: { name: 'Я', count: 1 } }}
        onMarkRead={onMarkRead}
        onClose={vi.fn()}
      />
    );

    expect(await screen.findByText('Да, место есть')).toBeInTheDocument();
    await waitFor(() => {
      expect(onMarkRead).toHaveBeenCalledWith(42, 99);
    });
  });

  test('owner can start a new thread with a passenger', async () => {
    api.getTripInquiries.mockResolvedValue({
      trip_id: 42,
      is_owner: true,
      threads: [],
    });
    api.sendTripInquiry.mockResolvedValue({ id: 9 });

    render(
      <TripInquiryModal
        trip={{ id: 42, origin: 'мкр. Асанбай', destination: 'ЦУМ (Центр)', time: '09:00' }}
        currentUserId={7}
        initialAskerId={99}
        initialAskerName="Айгерим"
        onClose={vi.fn()}
      />
    );

    expect(await screen.findByText('Кому: Айгерим')).toBeInTheDocument();
    const input = screen.getByLabelText('Например: во сколько выезд или можно с рюкзаком?');
    fireEvent.change(input, { target: { value: 'Я на месте, выходите' } });
    fireEvent.click(screen.getByRole('button', { name: 'Отправить' }));

    await waitFor(() => {
      expect(api.sendTripInquiry).toHaveBeenCalledWith(42, 'Я на месте, выходите', 99);
    });
  });

  test('polls inquiry threads every 4 seconds while modal stays open', async () => {
    vi.useFakeTimers();
    try {
      api.getTripInquiries
        .mockResolvedValueOnce({
          trip_id: 42,
          is_owner: false,
          threads: [{ asker_id: 99, messages: [] }],
        })
        .mockResolvedValueOnce({
          trip_id: 42,
          is_owner: false,
          threads: [
            {
              asker_id: 99,
              messages: [{ id: 5, trip_id: 42, asker_id: 99, sender_id: 7, sender_name: 'Бакыт', text: 'Подъеду к 09:05' }],
            },
          ],
        });

      render(
        <TripInquiryModal
          trip={{ id: 42, origin: 'мкр. Асанбай', destination: 'ЦУМ (Центр)', time: '09:00' }}
          currentUserId={99}
          onClose={vi.fn()}
        />
      );

      await act(async () => {
        await vi.advanceTimersByTimeAsync(10);
      });
      expect(api.getTripInquiries).toHaveBeenCalledTimes(1);

      await act(async () => {
        await vi.advanceTimersByTimeAsync(4100);
      });
      expect(api.getTripInquiries).toHaveBeenCalledTimes(2);
      expect(screen.getByText('Подъеду к 09:05')).toBeInTheDocument();
    } finally {
      vi.useRealTimers();
    }
  });

  test('focuses message input instead of close button and keeps focus across parent re-renders', async () => {
    api.getTripInquiries.mockResolvedValue({
      trip_id: 42,
      is_owner: false,
      threads: [{ asker_id: 99, messages: [] }],
    });
    const onClose1 = vi.fn();
    const onClose2 = vi.fn();

    const { rerender } = render(
      <TripInquiryModal
        trip={{ id: 42, origin: 'мкр. Асанбай', destination: 'ЦУМ (Центр)', time: '09:00' }}
        currentUserId={99}
        onClose={onClose1}
      />
    );

    const input = await screen.findByLabelText('Например: во сколько выезд или можно с рюкзаком?');
    const closeBtn = screen.getByRole('button', { name: 'Закрыть' });
    expect(document.activeElement).toBe(input);
    expect(document.activeElement).not.toBe(closeBtn);

    fireEvent.change(input, { target: { value: 'Привет' } });

    // Simulate parent re-render (e.g. 6s Matches poll passing a new onClose reference).
    rerender(
      <TripInquiryModal
        trip={{ id: 42, origin: 'мкр. Асанбай', destination: 'ЦУМ (Центр)', time: '09:00' }}
        currentUserId={99}
        onClose={onClose2}
      />
    );

    expect(document.activeElement).toBe(input);
    expect(onClose1).not.toHaveBeenCalled();
    expect(onClose2).not.toHaveBeenCalled();
  });

  test('prioritizes unread or waiting inquiry thread, shows count badge, and marks active thread read', async () => {
    const onMarkRead = vi.fn();
    api.getTripInquiries.mockResolvedValue({
      trip_id: 42,
      is_owner: true,
      threads: [
        {
          asker_id: 88,
          asker_name: 'Тимур',
          messages: [
            { id: 1, trip_id: 42, asker_id: 88, sender_id: 88, sender_name: 'Тимур', text: 'Едете по Чуй?' },
            { id: 2, trip_id: 42, asker_id: 88, sender_id: 7, sender_name: 'Бакыт', text: 'Да' },
          ],
        },
        {
          asker_id: 99,
          asker_name: 'Айгерим',
          messages: [
            { id: 3, trip_id: 42, asker_id: 99, sender_id: 99, sender_name: 'Айгерим', text: 'Подождёте 3 минуты?' },
          ],
        },
      ],
    });

    render(
      <TripInquiryModal
        trip={{ id: 42, origin: 'мкр. Асанбай', destination: 'ЦУМ (Центр)', time: '09:00' }}
        currentUserId={7}
        unreadByAsker={{ 99: { name: 'Айгерим', count: 2 } }}
        onMarkRead={onMarkRead}
        onClose={vi.fn()}
      />
    );

    expect(await screen.findByText('Кому: Айгерим')).toBeInTheDocument();
    expect(screen.getByText('ждёт ответа')).toBeInTheDocument();
    const tabs = screen.getAllByRole('tab');
    expect(tabs[0]).toHaveTextContent(/Айгерим.*2/);
    expect(tabs[1]).toHaveTextContent(/Тимур/);
    await waitFor(() => {
      expect(onMarkRead).toHaveBeenCalledWith(42, 99);
    });
  });

  test('loads older inquiry messages by cursor and keeps chronological order', async () => {
    api.getTripInquiries
      .mockResolvedValueOnce({
        trip_id: 42,
        is_owner: false,
        threads: [
          {
            asker_id: 99,
            has_more: true,
            messages: [
              { id: 51, trip_id: 42, asker_id: 99, sender_id: 7, sender_name: 'Бакыт', text: 'Сообщение 51' },
              { id: 52, trip_id: 42, asker_id: 99, sender_id: 99, sender_name: 'Я', text: 'Сообщение 52' },
            ],
          },
        ],
      })
      .mockResolvedValueOnce({
        trip_id: 42,
        is_owner: false,
        threads: [
          {
            asker_id: 99,
            has_more: true,
            messages: [
              { id: 49, trip_id: 42, asker_id: 99, sender_id: 7, sender_name: 'Бакыт', text: 'Сообщение 49' },
              { id: 50, trip_id: 42, asker_id: 99, sender_id: 99, sender_name: 'Я', text: 'Сообщение 50' },
            ],
          },
        ],
      })
      .mockResolvedValueOnce({
        trip_id: 42,
        is_owner: false,
        threads: [
          {
            asker_id: 99,
            has_more: false,
            messages: [
              { id: 47, trip_id: 42, asker_id: 99, sender_id: 7, sender_name: 'Бакыт', text: 'Сообщение 47' },
              { id: 48, trip_id: 42, asker_id: 99, sender_id: 99, sender_name: 'Я', text: 'Сообщение 48' },
            ],
          },
        ],
      });

    render(
      <TripInquiryModal
        trip={{ id: 42, origin: 'мкр. Асанбай', destination: 'ЦУМ (Центр)', time: '09:00' }}
        currentUserId={99}
        onClose={vi.fn()}
      />
    );

    expect(await screen.findByText('Сообщение 52')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Загрузить ещё сообщения' }));

    await waitFor(() => {
      expect(api.getTripInquiries).toHaveBeenLastCalledWith(42, {
        askerId: 99,
        beforeId: 51,
        limit: 50,
      });
    });
    expect(await screen.findByText('Сообщение 49')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Загрузить ещё сообщения' })).toBeEnabled();

    fireEvent.click(screen.getByRole('button', { name: 'Загрузить ещё сообщения' }));
    await waitFor(() => {
      expect(api.getTripInquiries).toHaveBeenLastCalledWith(42, {
        askerId: 99,
        beforeId: 49,
        limit: 50,
      });
    });
    expect(await screen.findByText('Сообщение 47')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Загрузить ещё сообщения' })).not.toBeInTheDocument();
    const bubbles = Array.from(document.querySelectorAll('.inquiry-bubble'));
    expect(bubbles.map((node) => node.lastElementChild?.textContent)).toEqual([
      'Сообщение 47',
      'Сообщение 48',
      'Сообщение 49',
      'Сообщение 50',
      'Сообщение 51',
      'Сообщение 52',
    ]);
  });

  test('polls latest page without dropping older messages already loaded', async () => {
    vi.useFakeTimers();
    try {
      api.getTripInquiries
        .mockResolvedValueOnce({
          trip_id: 42,
          is_owner: false,
          threads: [
            {
              asker_id: 99,
              has_more: true,
              messages: [
                { id: 51, trip_id: 42, asker_id: 99, sender_id: 7, text: 'Сообщение 51' },
                { id: 52, trip_id: 42, asker_id: 99, sender_id: 99, text: 'Сообщение 52' },
              ],
            },
          ],
        })
        .mockResolvedValueOnce({
          trip_id: 42,
          is_owner: false,
          threads: [
            {
              asker_id: 99,
              has_more: false,
              messages: [
                { id: 49, trip_id: 42, asker_id: 99, sender_id: 7, text: 'Сообщение 49' },
                { id: 50, trip_id: 42, asker_id: 99, sender_id: 99, text: 'Сообщение 50' },
              ],
            },
          ],
        })
        .mockResolvedValueOnce({
          trip_id: 42,
          is_owner: false,
          threads: [
            {
              asker_id: 99,
              has_more: true,
              messages: [
                { id: 52, trip_id: 42, asker_id: 99, sender_id: 99, text: 'Сообщение 52' },
                { id: 53, trip_id: 42, asker_id: 99, sender_id: 7, text: 'Сообщение 53' },
              ],
            },
          ],
        });

      render(
        <TripInquiryModal
          trip={{ id: 42, origin: 'мкр. Асанбай', destination: 'ЦУМ (Центр)', time: '09:00' }}
          currentUserId={99}
          onClose={vi.fn()}
        />
      );

      await act(async () => {
        await vi.advanceTimersByTimeAsync(10);
      });
      fireEvent.click(screen.getByRole('button', { name: 'Загрузить ещё сообщения' }));
      await act(async () => {
        await vi.advanceTimersByTimeAsync(0);
      });
      expect(screen.getByText('Сообщение 49')).toBeInTheDocument();

      await act(async () => {
        await vi.advanceTimersByTimeAsync(4100);
      });
      expect(api.getTripInquiries).toHaveBeenCalledTimes(3);
      expect(screen.getByText('Сообщение 49')).toBeInTheDocument();
      expect(screen.getByText('Сообщение 53')).toBeInTheDocument();
      expect(screen.queryByRole('button', { name: 'Загрузить ещё сообщения' })).not.toBeInTheDocument();
    } finally {
      vi.useRealTimers();
    }
  });

  test('skips polling ticks while a previous inquiry poll is still pending', async () => {
    vi.useFakeTimers();
    try {
      let resolvePending;
      api.getTripInquiries
        .mockResolvedValueOnce({
          trip_id: 42,
          is_owner: false,
          threads: [{ asker_id: 99, messages: [] }],
        })
        .mockImplementationOnce(() => new Promise((resolve) => {
          resolvePending = resolve;
        }))
        .mockResolvedValueOnce({
          trip_id: 42,
          is_owner: false,
          threads: [{ asker_id: 99, messages: [] }],
        });

      render(
        <TripInquiryModal
          trip={{ id: 42, origin: 'мкр. Асанбай', destination: 'ЦУМ (Центр)', time: '09:00' }}
          currentUserId={99}
          onClose={vi.fn()}
        />
      );

      await act(async () => {
        await vi.advanceTimersByTimeAsync(10);
      });
      expect(api.getTripInquiries).toHaveBeenCalledTimes(1);

      await act(async () => {
        await vi.advanceTimersByTimeAsync(4100);
      });
      expect(api.getTripInquiries).toHaveBeenCalledTimes(2);

      await act(async () => {
        await vi.advanceTimersByTimeAsync(8200);
      });
      expect(api.getTripInquiries).toHaveBeenCalledTimes(2);

      await act(async () => {
        resolvePending({
          trip_id: 42,
          is_owner: false,
          threads: [{ asker_id: 99, messages: [] }],
        });
        await vi.advanceTimersByTimeAsync(0);
      });
      await act(async () => {
        await vi.advanceTimersByTimeAsync(4000);
      });
      expect(api.getTripInquiries).toHaveBeenCalledTimes(3);
    } finally {
      vi.useRealTimers();
    }
  });

  test('ignores a stale poll response that arrives after a newer refresh', async () => {
    vi.useFakeTimers();
    try {
      let resolvePoll;
      const staleThread = {
        asker_id: 99,
        messages: [
          { id: 1, trip_id: 42, asker_id: 99, sender_id: 7, sender_name: 'Бакыт', text: 'Старое сообщение' },
        ],
      };
      api.getTripInquiries
        .mockResolvedValueOnce({
          trip_id: 42,
          is_owner: false,
          threads: [staleThread],
        })
        .mockImplementationOnce(() => new Promise((resolve) => {
          resolvePoll = resolve;
        }))
        .mockResolvedValueOnce({
          trip_id: 42,
          is_owner: false,
          threads: [
            {
              asker_id: 99,
              messages: [
                { id: 1, trip_id: 42, asker_id: 99, sender_id: 7, sender_name: 'Бакыт', text: 'Старое сообщение' },
                { id: 2, trip_id: 42, asker_id: 99, sender_id: 99, sender_name: 'Я', text: 'Свежее сообщение' },
              ],
            },
          ],
        });
      api.sendTripInquiry.mockResolvedValue({ id: 2 });

      render(
        <TripInquiryModal
          trip={{ id: 42, origin: 'мкр. Асанбай', destination: 'ЦУМ (Центр)', time: '09:00' }}
          currentUserId={99}
          onClose={vi.fn()}
        />
      );

      await act(async () => {
        await vi.advanceTimersByTimeAsync(10);
      });
      expect(screen.getByText('Старое сообщение')).toBeInTheDocument();

      await act(async () => {
        await vi.advanceTimersByTimeAsync(4100);
      });
      expect(api.getTripInquiries).toHaveBeenCalledTimes(2);

      const input = screen.getByLabelText('Например: во сколько выезд или можно с рюкзаком?');
      fireEvent.change(input, { target: { value: 'Новое' } });
      fireEvent.click(screen.getByRole('button', { name: 'Отправить' }));
      await act(async () => {
        await vi.advanceTimersByTimeAsync(10);
      });
      expect(api.sendTripInquiry).toHaveBeenCalledWith(42, 'Новое', null);
      expect(api.getTripInquiries).toHaveBeenCalledTimes(3);
      expect(screen.getByText('Свежее сообщение')).toBeInTheDocument();

      await act(async () => {
        resolvePoll({
          trip_id: 42,
          is_owner: false,
          threads: [staleThread],
        });
        await vi.advanceTimersByTimeAsync(0);
      });
      expect(screen.getByText('Свежее сообщение')).toBeInTheDocument();
      expect(screen.getByText('Старое сообщение')).toBeInTheDocument();
    } finally {
      vi.useRealTimers();
    }
  });
});
