import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, test, vi } from 'vitest';
import '../i18n';
import ResumeTripBanner from './ResumeTripBanner';

describe('ResumeTripBanner', () => {
  test('shows draft search wording and requires confirmation before discarding', async () => {
    const onResume = vi.fn();
    const onDiscard = vi.fn().mockResolvedValue(undefined);

    render(
      <ResumeTripBanner
        trip={{
          found: true,
          role: 'passenger',
          status: 'active',
          origin: 'СДЭК',
          destination: 'Киевская, 58',
          time: '15:00',
        }}
        onResume={onResume}
        onDiscard={onDiscard}
      />,
    );

    expect(screen.getByText('Незавершённый поиск')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Продолжить' }));
    expect(onResume).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole('button', { name: 'Отменить незавершённый поиск' }));
    expect(screen.getByRole('dialog')).toBeInTheDocument();
    expect(onDiscard).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole('button', { name: 'Отмена' }));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(onDiscard).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole('button', { name: 'Отменить незавершённый поиск' }));
    fireEvent.click(screen.getByRole('button', { name: 'Да, отменить' }));
    await waitFor(() => expect(onDiscard).toHaveBeenCalledTimes(1));
  });

  test('switches wording to active trip for confirmed rides', () => {
    render(
      <ResumeTripBanner
        trip={{
          found: true,
          role: 'driver',
          status: 'matched',
          driver_id: 1,
          origin: 'Асанбай',
          destination: 'ЦУМ',
          time: '16:30',
        }}
        onResume={vi.fn()}
        onDiscard={vi.fn()}
      />,
    );

    expect(screen.getByText('Активная поездка')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Открыть' })).toBeInTheDocument();
  });
});
