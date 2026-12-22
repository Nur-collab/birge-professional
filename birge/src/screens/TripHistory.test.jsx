import React, { StrictMode } from 'react';
import { render, screen } from '@testing-library/react';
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

  test('resolves initial trip history load cleanly under React StrictMode', async () => {
    api.getMyTrips.mockResolvedValue([
      {
        id: 10,
        origin: 'Асанбай',
        destination: 'ЦУМ',
        date: '2026-12-20',
        time: '09:00',
        role: 'driver',
        status: 'completed',
        price_per_seat: 100,
      },
    ]);

    render(
      <StrictMode>
        <TripHistory onBack={vi.fn()} />
      </StrictMode>,
    );

    expect(await screen.findByText('Асанбай')).toBeInTheDocument();
    expect(screen.getByText('ЦУМ')).toBeInTheDocument();
  });
});
