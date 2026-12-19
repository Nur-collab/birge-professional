import React from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, test, vi } from 'vitest';
import '../../i18n';
import DriverParameters from './DriverParameters';

describe('DriverParameters', () => {
  test('caps carpool seats at 6 and applies KG price presets and negotiable toggle', () => {
    const onChangeSeats = vi.fn();
    const onChangePrice = vi.fn();
    const onToggleNegotiable = vi.fn();

    render(
      <DriverParameters
        role="driver"
        showDetails
        onToggleDetails={vi.fn()}
        seats={6}
        onChangeSeats={onChangeSeats}
        price={100}
        onChangePrice={onChangePrice}
        negotiable={false}
        onToggleNegotiable={onToggleNegotiable}
        recurrenceDays={['0']}
        onToggleRecurrenceDay={vi.fn()}
      />,
    );

    expect(screen.getByRole('button', { name: 'Увеличить количество свободных мест' })).toBeDisabled();

    fireEvent.click(screen.getByRole('button', { name: '80 сом' }));
    expect(onChangePrice).toHaveBeenCalledWith(80);

    fireEvent.click(screen.getByRole('button', { name: 'договорная', pressed: false }));
    expect(onToggleNegotiable).toHaveBeenCalledWith(true);

    expect(screen.getByText(/лимите 3\/день/i)).toBeInTheDocument();
  });
});
