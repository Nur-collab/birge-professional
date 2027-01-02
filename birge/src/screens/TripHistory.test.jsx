import React, { StrictMode } from 'react';
import { fireEvent, render, screen, within } from '@testing-library/react';
import { beforeEach, describe, expect, test, vi } from 'vitest';
import '../i18n';
import TripHistory from './TripHistory';
import { api } from '../utils/api';

vi.mock('../utils/api', () => ({
  api: {
    getMyTrips: vi.fn(),
  },
}));

describe('TripHistory', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  test('resolves initial trip history load cleanly under React StrictMode and sorts by date/time desc', async () => {
    api.getMyTrips.mockResolvedValue([
      {
        id: 20,
        user_id: 1,
        origin: 'Утренняя точка',
        destination: 'ЦУМ',
        date: '2026-12-12',
        time: '08:15',
        role: 'driver',
        status: 'completed',
        price_per_seat: 100,
      },
      {
        id: 15,
        user_id: 1,
        origin: 'Дневная точка',
        destination: 'Асанбай',
        date: '2026-12-12',
        time: '13:25',
        role: 'driver',
        status: 'completed',
        price_per_seat: 150,
      },
      {
        id: 18,
        user_id: 99,
        origin: 'Ошский рынок',
        destination: 'Филармония',
        date: '2026-11-28',
        time: '10:00',
        role: 'driver',
        status: 'completed',
        price_per_seat: 80,
      },
    ]);

    render(
      <StrictMode>
        <TripHistory currentUser={{ id: 1 }} onBack={vi.fn()} />
      </StrictMode>,
    );

    const afternoon = await screen.findByText('Дневная точка');
    const morning = screen.getByText('Утренняя точка');
    const older = screen.getByText('Ошский рынок');

    // 13:25 must appear before 08:15 on the same date even though its id is lower
    expect(afternoon.compareDocumentPosition(morning) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(morning.compareDocumentPosition(older) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();

    // Month grouping headers rendered
    expect(screen.getByText(/декабрь 2026/i)).toBeInTheDocument();
    expect(screen.getByText(/ноябрь 2026/i)).toBeInTheDocument();

    // Joined driver trip (user_id !== currentUser.id) renders as Passenger without per-seat suffix
    const olderCard = older.closest('article');
    expect(within(olderCard).getByText('Пассажир')).toBeInTheDocument();
    expect(within(olderCard).getByText('80 сом')).toBeInTheDocument();

    // Driver card shows per-seat label and hides redundant completed badge
    const afternoonCard = afternoon.closest('article');
    expect(within(afternoonCard).getByText('Водитель')).toBeInTheDocument();
    expect(within(afternoonCard).getByText('150 сом · за место')).toBeInTheDocument();
    expect(within(afternoonCard).queryByText('Завершено')).not.toBeInTheDocument();
  });

  test('filters by role and date range via bottom sheet and resets cleanly', async () => {
    api.getMyTrips.mockResolvedValue([
      {
        id: 1,
        user_id: 1,
        origin: 'Старт А',
        destination: 'Финиш А',
        date: '2026-12-20',
        time: '09:00',
        role: 'driver',
        status: 'completed',
        price_per_seat: 100,
      },
      {
        id: 2,
        user_id: 77,
        origin: 'Старт Б',
        destination: 'Финиш Б',
        date: '2026-10-10',
        time: '18:30',
        role: 'driver',
        status: 'completed',
        price_per_seat: 120,
      },
    ]);

    render(<TripHistory currentUser={{ id: 1 }} onBack={vi.fn()} />);

    expect(await screen.findByText('Старт А')).toBeInTheDocument();
    expect(screen.getByText('Старт Б')).toBeInTheDocument();

    // Filter to Passenger
    fireEvent.click(screen.getByRole('button', { name: 'Пассажир' }));
    expect(screen.queryByText('Старт А')).not.toBeInTheDocument();
    expect(screen.getByText('Старт Б')).toBeInTheDocument();
    expect(screen.getByText(/Найдено: 1/i)).toBeInTheDocument();

    // Reset role filter
    fireEvent.click(screen.getByRole('button', { name: 'Сбросить' }));
    expect(screen.getByText('Старт А')).toBeInTheDocument();
    expect(screen.getByText('Старт Б')).toBeInTheDocument();

    // Open date bottom sheet and apply custom range
    fireEvent.click(screen.getByRole('button', { name: 'Даты' }));
    const dialog = screen.getByRole('dialog');
    const dateInputs = dialog.querySelectorAll('input[type="date"]');
    fireEvent.change(dateInputs[0], { target: { value: '2026-12-01' } });
    fireEvent.change(dateInputs[1], { target: { value: '2026-12-31' } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Готово' }));

    expect(screen.getByText('Старт А')).toBeInTheDocument();
    expect(screen.queryByText('Старт Б')).not.toBeInTheDocument();
    // Date trigger stays compact ("Даты") so role pills never clip; period shows in summary strip
    expect(screen.getByRole('button', { name: 'Даты' })).toBeInTheDocument();
    expect(screen.getByRole('status')).toHaveTextContent('1 дек – 31 дек');

    // Filter with no matches shows filtered empty state
    fireEvent.click(screen.getByRole('button', { name: 'Пассажир' }));
    expect(screen.getByText('Поездок за этот период нет')).toBeInTheDocument();
  });
});
