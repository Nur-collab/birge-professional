import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, test, vi } from 'vitest';
import '../i18n';
import ScheduledTrips from './ScheduledTrips';
import { api } from '../utils/api';
import { localDateStr } from '../utils/date';

vi.mock('../utils/api', () => ({
  api: {
    getScheduledTrips: vi.fn(),
    getActiveTrip: vi.fn(),
    updateTripStatus: vi.fn(),
    submitReview: vi.fn(),
  },
}));

describe('ScheduledTrips unified My Trips hub', () => {
  const today = localDateStr();
  const tomorrow = localDateStr(1);

  const liveTrip = {
    id: 10,
    role: 'driver',
    isDriver: true,
    origin: 'Асанбай',
    destination: 'Дордой',
    date: today,
    time: '09:00',
    status: 'in_progress',
    seats: 3,
  };

  const plannedRow = {
    trip_id: 22,
    role: 'passenger',
    origin: 'Восток-5',
    destination: 'Аэропорт Манас',
    date: tomorrow,
    time: '07:30',
    seats: 3,
    seats_taken: 1,
    driver: {
      id: 9,
      name: 'Бакыт',
      trust_rating: 4.9,
      is_verified: true,
      car_model: 'Honda Fit',
      car_plate: '01KG777ZZZ',
    },
    passengers: [],
  };

  beforeEach(() => {
    vi.clearAllMocks();
    api.getScheduledTrips.mockResolvedValue([plannedRow]);
    api.getActiveTrip.mockResolvedValue({ found: false });
  });

  test('shows both active LIVE card and upcoming scheduled trips together', async () => {
    const onOpenActiveTrip = vi.fn();
    const onAddTrip = vi.fn();

    render(
      <ScheduledTrips
        currentUser={{ id: 1, name: 'Айбек' }}
        activeTrip={liveTrip}
        onOpenActiveTrip={onOpenActiveTrip}
        onOpenTrip={vi.fn()}
        onAddTrip={onAddTrip}
      />,
    );

    expect(await screen.findByText('Асанбай')).toBeInTheDocument();
    expect(screen.getByText('LIVE · Сейчас')).toBeInTheDocument();
    expect(screen.getByText('Восток-5')).toBeInTheDocument();
    expect(screen.getByText('Бакыт')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /Открыть чат и детали/ }));
    expect(onOpenActiveTrip).toHaveBeenCalledTimes(1);

    // Filter to Planned only -> hides LIVE section
    fireEvent.click(screen.getByRole('tab', { name: /По плану/ }));
    expect(screen.queryByText('LIVE · Сейчас')).not.toBeInTheDocument();
    expect(screen.getByText('Восток-5')).toBeInTheDocument();

    // "+ Добавить" presets tomorrow when in Planned segment
    fireEvent.click(screen.getByRole('button', { name: 'Добавить' }));
    expect(onAddTrip).toHaveBeenCalledWith({ date: tomorrow });

    // Filter to Live only -> hides Planned section
    fireEvent.click(screen.getByRole('tab', { name: /Активные/ }));
    expect(screen.getByText('LIVE · Сейчас')).toBeInTheDocument();
    expect(screen.queryByText('Восток-5')).not.toBeInTheDocument();
  });

  test('does not classify a future scheduled preview as LIVE and deduplicates by trip_id', async () => {
    api.getActiveTrip.mockResolvedValue({
      found: true,
      trip_id: 22,
      role: 'passenger',
      origin: 'Восток-5',
      destination: 'Аэропорт Манас',
      date: today,
      time: '07:30',
    });

    render(
      <ScheduledTrips
        currentUser={{ id: 1, name: 'Айбек' }}
        onOpenTrip={vi.fn()}
        onOpenActiveTrip={vi.fn()}
      />,
    );

    await waitFor(() => {
      expect(screen.getByText('LIVE · Сейчас')).toBeInTheDocument();
    });
    expect(screen.getAllByText('Восток-5')).toHaveLength(1);
  });

  test('uses two-step inline confirmation for planned trip cancel without window.confirm', async () => {
    api.updateTripStatus.mockResolvedValue({ id: 22, status: 'passenger_cancelled' });

    render(
      <ScheduledTrips
        currentUser={{ id: 1, name: 'Айбек' }}
        onOpenTrip={vi.fn()}
        onOpenActiveTrip={vi.fn()}
      />,
    );

    const firstBtn = await screen.findByRole('button', { name: 'Отказаться от поездки' });
    fireEvent.click(firstBtn);
    expect(api.updateTripStatus).not.toHaveBeenCalled();

    const confirmBtn = screen.getByRole('button', { name: 'Нажмите еще раз для подтверждения' });
    fireEvent.click(confirmBtn);
    await waitFor(() => {
      expect(api.updateTripStatus).toHaveBeenCalledWith(22, 'passenger_cancelled');
    });
  });

  test('keeps ReviewModal open with error and allows closing when submitReview fails', async () => {
    api.getScheduledTrips.mockResolvedValueOnce([
      {
        ...plannedRow,
        date: today,
      },
    ]);
    api.submitReview.mockRejectedValueOnce(new Error('Вы уже оценили эту поездку'));

    render(
      <ScheduledTrips
        currentUser={{ id: 1, name: 'Айбек' }}
        onOpenTrip={vi.fn()}
        onOpenActiveTrip={vi.fn()}
      />,
    );

    const reviewBtn = await screen.findByRole('button', { name: /Оценить водителя/i });
    fireEvent.click(reviewBtn);

    fireEvent.click(screen.getByRole('button', { name: '5 / 5' }));
    fireEvent.click(screen.getByRole('button', { name: 'Отправить' }));

    expect(await screen.findByText('Вы уже оценили эту поездку')).toBeInTheDocument();
    expect(screen.queryByText('Спасибо за отзыв!')).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Отмена' }));
    await waitFor(() => {
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    });
  });
});
