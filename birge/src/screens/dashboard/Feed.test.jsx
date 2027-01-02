import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, test, vi } from 'vitest';
import '../../i18n';
import Feed from './Feed';
import { api } from '../../utils/api';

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
    user: { name: 'Айбек', trust_rating: 4.8, car_model: 'Toyota Camry', car_plate: null },
  },
  {
    id: 2,
    role: 'passenger',
    origin: 'ЖК «Ала-Арча»',
    destination: 'Площадь Ала-Тоо',
    date: '2026-11-29',
    time: '09:30',
    seats: 2,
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
  fireEvent.click(screen.getByRole('button', { name: /Лента поездок/ }));
};

describe('Feed', () => {
  test('standalone tab loads active trips, shows seats & consistent pricing, and filters by date select', async () => {
    const onAddTrip = vi.fn();
    render(<Feed standalone onUseRoute={vi.fn()} onAddTrip={onAddTrip} />);

    expect(await screen.findByText('мкр. Асанбай')).toBeInTheDocument();
    expect(screen.getByText('ЖК «Ала-Арча»')).toBeInTheDocument();
    expect(screen.getByText('Свободно: 2')).toBeInTheDocument();
    expect(screen.getByText('2 чел.')).toBeInTheDocument();
    expect(screen.getByText('100 сом')).toBeInTheDocument();
    expect(screen.getByText('Бесплатно')).toBeInTheDocument();
    expect(screen.getByText('Пассажир')).toBeInTheDocument();
    expect(screen.queryByText('Открытые заявки водителей и попутчиков')).not.toBeInTheDocument();
    expect(api.getFeed).toHaveBeenCalledWith({ role: 'all' });

    fireEvent.click(screen.getByRole('button', { name: 'Фильтр ленты по дате' }));
    expect(screen.getByRole('dialog')).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('Выбрать другую дату'), {
      target: { value: '2027-01-22' },
    });
    await waitFor(() => {
      expect(api.getFeed).toHaveBeenLastCalledWith({ role: 'all', date: '2027-01-22' });
    });
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Фильтр ленты по дате' })).toHaveTextContent('22 янв');

    fireEvent.click(screen.getByRole('button', { name: 'Заявка' }));
    expect(onAddTrip).toHaveBeenCalledWith({ date: '2027-01-22' });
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

  test('switches the role filter to Пассажиры', async () => {
    render(<Feed standalone onUseRoute={vi.fn()} />);
    await screen.findByText('мкр. Асанбай');

    fireEvent.click(screen.getByRole('button', { name: 'Пассажиры' }));

    await waitFor(() => {
      expect(api.getFeed).toHaveBeenLastCalledWith({ role: 'passenger' });
    });
  });

  test('prefills the route form without starting a search via Выбрать маршрут', async () => {
    const onUseRoute = vi.fn();
    render(<Feed standalone onUseRoute={onUseRoute} />);
    await screen.findByText('мкр. Асанбай');

    fireEvent.click(screen.getAllByRole('button', { name: /Выбрать маршрут/ })[0]);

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
