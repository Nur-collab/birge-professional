import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, test, vi } from 'vitest';
import '../../i18n';
import Feed from './Feed';
import { api } from '../../utils/api';
import { localDateStr } from '../../utils/date';

vi.mock('../../utils/api', () => ({
  api: { getFeed: vi.fn() },
}));

const ROWS = [
  {
    id: 1,
    role: 'driver',
    origin: 'мкр. Асанбай',
    destination: 'ЦУМ (Центр)',
    date: '2026-11-29',
    time: '09:00',
    seats: 3,
    seats_taken: 1,
    price_per_seat: 100,
    status: 'active',
    location_hidden: true,
    user: { name: 'Айбек', trust_rating: 4.8, car_plate: null },
  },
  {
    id: 2,
    role: 'passenger',
    origin: 'ЖК «Ала-Арча»',
    destination: 'Площадь Ала-Тоо',
    date: '2026-11-29',
    time: '09:30',
    seats: 1,
    seats_taken: 0,
    price_per_seat: 0,
    status: 'active',
    location_hidden: true,
    user: { name: 'Айгуль', trust_rating: 5, car_plate: null },
  },
];

beforeEach(() => {
  api.getFeed.mockReset();
  api.getFeed.mockResolvedValue(ROWS);
});

const openFeed = () => {
  fireEvent.click(screen.getByRole('button', { name: /Активные поездки/ }));
};

describe('Feed', () => {
  test('standalone tab loads active trips automatically and supports adding own trip', async () => {
    const onAddTrip = vi.fn();
    render(<Feed standalone onUseRoute={vi.fn()} onAddTrip={onAddTrip} />);

    expect(await screen.findByText('мкр. Асанбай')).toBeInTheDocument();
    expect(screen.getByText('ЖК «Ала-Арча»')).toBeInTheDocument();
    expect(api.getFeed).toHaveBeenCalledWith({ role: 'all' });

    fireEvent.click(screen.getByRole('button', { name: 'Сегодня' }));
    await waitFor(() => {
      expect(api.getFeed).toHaveBeenLastCalledWith({ role: 'all', date: localDateStr() });
    });

    fireEvent.click(screen.getByRole('button', { name: /Добавить свою/ }));
    expect(onAddTrip).toHaveBeenCalledWith({ date: localDateStr() });
  });

  test('collapsible mode starts collapsed and loads active trips on expand', async () => {
    render(<Feed standalone={false} onUseRoute={vi.fn()} />);

    expect(api.getFeed).not.toHaveBeenCalled();
    expect(screen.queryByText('мкр. Асанбай')).not.toBeInTheDocument();

    openFeed();

    expect(await screen.findByText('мкр. Асанбай')).toBeInTheDocument();
    expect(screen.getByText('ЖК «Ала-Арча»')).toBeInTheDocument();
    expect(screen.getByText('Показаны районы. Точный адрес откроется после принятия заявки.')).toBeInTheDocument();
    expect(api.getFeed).toHaveBeenCalledWith({ role: 'all' });
  });

  test('hides the list when collapsed and refetches on re-expand', async () => {
    render(<Feed standalone={false} onUseRoute={vi.fn()} />);
    openFeed();
    await screen.findByText('мкр. Асанбай');

    openFeed();
    expect(screen.queryByText('мкр. Асанбай')).not.toBeInTheDocument();

    openFeed();
    expect(await screen.findByText('мкр. Асанбай')).toBeInTheDocument();
    expect(api.getFeed).toHaveBeenCalledTimes(2);
  });

  test('switches the role filter', async () => {
    render(<Feed standalone onUseRoute={vi.fn()} />);
    await screen.findByText('мкр. Асанбай');

    fireEvent.click(screen.getByRole('button', { name: 'Попутчики' }));

    await waitFor(() => {
      expect(api.getFeed).toHaveBeenLastCalledWith({ role: 'passenger' });
    });
  });

  test('prefills the route form without starting a search', async () => {
    const onUseRoute = vi.fn();
    render(<Feed standalone onUseRoute={onUseRoute} />);
    await screen.findByText('мкр. Асанбай');

    fireEvent.click(screen.getAllByRole('button', { name: /Подставить в форму/ })[0]);

    expect(onUseRoute).toHaveBeenCalledWith({
      role: 'passenger',
      from: 'мкр. Асанбай',
      to: 'ЦУМ (Центр)',
      origin_lat: null,
      origin_lng: null,
      dest_lat: null,
      dest_lng: null,
      time: '09:00',
      date: '2026-11-29',
    });
  });
});
