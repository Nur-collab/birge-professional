import React from 'react';
import { act, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, test, vi } from 'vitest';
import '../i18n';
import TripAcceptedCard from './TripAcceptedCard';
import { localDateStr } from '../utils/date';

describe('TripAcceptedCard', () => {
  afterEach(() => {
    vi.useRealTimers();
  });

  test('does not auto-dismiss after 8 seconds and shows honest New label when reviews_count is 0', () => {
    vi.useFakeTimers();
    const onDismiss = vi.fn();

    render(
      <TripAcceptedCard
        trip={{
          id: 1,
          date: localDateStr(),
          time: '09:00',
          from: 'Асанбай',
          to: 'ЦУМ',
          status: 'waiting',
          driverCarModel: 'Honda Fit',
          driverCarColor: 'ак',
          user: { name: 'Бакыт', trust_rating: 5.0, reviews_count: 0 },
        }}
        onDismiss={onDismiss}
      />,
    );

    act(() => {
      vi.advanceTimersByTime(10000);
    });

    expect(onDismiss).not.toHaveBeenCalled();
    expect(screen.getByText('Договоритесь о точке посадки в чате')).toBeInTheDocument();
    expect(screen.getByText('Новый')).toBeInTheDocument();
    expect(screen.getByText('Маршрут поездки')).toBeInTheDocument();
  });

  test('shows scheduled subtitle for future trip dates', () => {
    render(
      <TripAcceptedCard
        trip={{
          id: 2,
          date: localDateStr(2),
          time: '08:00',
          from: 'БГУ',
          to: 'Ала-Тоо',
          user: { name: 'Нурбек', trust_rating: 4.9, reviews_count: 5 },
        }}
        onDismiss={vi.fn()}
      />,
    );

    expect(screen.getByText('Поездка запланирована — детали в чате')).toBeInTheDocument();
    expect(screen.getByText('4.9')).toBeInTheDocument();
  });
});
