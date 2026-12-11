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
});
