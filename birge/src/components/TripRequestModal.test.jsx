import React from 'react';
import { act, fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import '../i18n';
import TripRequestModal from './TripRequestModal';

describe('TripRequestModal route and detour fit display', () => {
  it('shows passenger route, seats, and detour warning when passenger is off-route', () => {
    const onAccept = vi.fn();
    const onDecline = vi.fn();

    render(
      <TripRequestModal
        request={{
          id: 99,
          trip_id: 35,
          requester_trip_id: 40,
          requester_id: 7,
          requester_name: 'Айбек',
          requester_rating: 4.8,
          origin: 'Национальный госпиталь',
          destination: 'Парк Панфилова',
          time: '09:15',
          passenger_origin: 'ул. Токтогула, 210',
          passenger_destination: 'ул. Логвиненко, 55',
          passenger_time: '09:10',
          seats_needed: 2,
          pickup_distance_m: 620,
          dropoff_distance_m: 410,
          detour_minutes: 2,
        }}
        onAccept={onAccept}
        onDecline={onDecline}
      />,
    );

    expect(screen.getByText('Маршрут пассажира')).toBeInTheDocument();
    expect(screen.getByText('ул. Токтогула, 210')).toBeInTheDocument();
    expect(screen.getByText('ул. Логвиненко, 55')).toBeInTheDocument();
    expect(screen.getByText('09:10')).toBeInTheDocument();
    expect(screen.getByText('Мест: 2')).toBeInTheDocument();
    expect(screen.getByText(/посадка \+620 м · финиш \+410 м · Объезд ~\+2 мин/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Принять' }));
    expect(onAccept).toHaveBeenCalledWith(99, 35, 7, 40);
  });

  it('dismisses on Escape without declining the passenger request', () => {
    const onDecline = vi.fn();
    const onDismiss = vi.fn();

    render(
      <TripRequestModal
        request={{
          id: 99,
          trip_id: 35,
          requester_id: 7,
          requester_name: 'Айбек',
          origin: 'Национальный госпиталь',
          destination: 'Парк Панфилова',
          time: '09:15',
        }}
        onAccept={vi.fn()}
        onDecline={onDecline}
        onDismiss={onDismiss}
      />,
    );

    fireEvent.keyDown(document, { key: 'Escape' });
    expect(onDismiss).toHaveBeenCalledWith(99);
    expect(onDecline).not.toHaveBeenCalled();
  });

  it('prevents double submission while accept is still pending', async () => {
    let resolveAccept;
    const onAccept = vi.fn(() => new Promise((r) => { resolveAccept = r; }));

    render(
      <TripRequestModal
        request={{
          id: 77,
          trip_id: 35,
          requester_id: 7,
          requester_name: 'Айбек',
          origin: 'Джал',
          destination: 'ЦУМ',
          time: '09:15',
        }}
        onAccept={onAccept}
        onDecline={vi.fn()}
      />,
    );

    const acceptBtn = screen.getByRole('button', { name: 'Принять' });
    const declineBtn = screen.getByRole('button', { name: 'Отклонить' });
    fireEvent.click(acceptBtn);
    fireEvent.click(acceptBtn);
    fireEvent.click(declineBtn);

    expect(onAccept).toHaveBeenCalledTimes(1);
    expect(acceptBtn).toBeDisabled();
    expect(declineBtn).toBeDisabled();
    await act(async () => {
      resolveAccept?.();
    });
  });
});
