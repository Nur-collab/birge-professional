import React, { useState } from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest';
import '../i18n';
import Dashboard from './Dashboard';

vi.mock('../utils/api', () => ({
  api: { reverseGeocode: vi.fn() },
  tokenStorage: { get: vi.fn(() => null) },
}));

vi.mock('../components/AddressInput', () => ({
  default: ({ value, placeholder }) => (
    <input role="combobox" aria-label={placeholder} value={value} readOnly />
  ),
}));

vi.mock('../components/MapPickerModal', () => ({
  default: () => null,
}));

vi.mock('../components/RouteMapPreview', () => ({
  default: () => null,
}));

describe('Dashboard route prefill', () => {
  const originalScrollIntoView = HTMLElement.prototype.scrollIntoView;
  let scrollIntoView;

  beforeEach(() => {
    scrollIntoView = vi.fn();
    HTMLElement.prototype.scrollIntoView = scrollIntoView;
  });

  afterEach(() => {
    if (originalScrollIntoView) {
      HTMLElement.prototype.scrollIntoView = originalScrollIntoView;
    } else {
      delete HTMLElement.prototype.scrollIntoView;
    }
    vi.restoreAllMocks();
  });

  test('consumes the prefill once and does not apply it after returning home', async () => {
    const onPrefillConsumed = vi.fn();

    function DashboardHost() {
      const [routePrefill, setRoutePrefill] = useState({
        key: 'feed-route-1',
        role: 'passenger',
        from: 'мкр. Асанбай',
        to: 'ЦУМ (Центр)',
        date: '2026-12-03',
        time: '08:15',
      });
      const [visible, setVisible] = useState(true);

      return (
        <>
          <button type="button" onClick={() => setVisible(false)}>leave</button>
          <button type="button" onClick={() => setVisible(true)}>return</button>
          {visible && (
            <Dashboard
              onSearch={vi.fn()}
              currentUser={{ name: 'E2E Passenger' }}
              onShowSettings={vi.fn()}
              routePrefill={routePrefill}
              onPrefillConsumed={() => {
                onPrefillConsumed();
                setRoutePrefill(null);
              }}
            />
          )}
        </>
      );
    }

    render(<DashboardHost />);

    const from = await screen.findByRole('combobox', { name: 'Откуда?' });
    expect(from).toHaveValue('мкр. Асанбай');
    await waitFor(() => expect(onPrefillConsumed).toHaveBeenCalledTimes(1));
    expect(scrollIntoView).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole('button', { name: 'leave' }));
    fireEvent.click(screen.getByRole('button', { name: 'return' }));

    expect(await screen.findByRole('combobox', { name: 'Откуда?' })).toHaveValue('');
    expect(scrollIntoView).toHaveBeenCalledTimes(1);
    expect(onPrefillConsumed).toHaveBeenCalledTimes(1);
  });

  test('hides region kicker and GMT+6 hint, and expands seats/price immediately for driver role', () => {
    render(
      <Dashboard
        onSearch={vi.fn()}
        currentUser={{ name: 'Бакыт Асанов', car_model: 'Toyota Camry' }}
        onShowSettings={vi.fn()}
      />,
    );

    expect(screen.queryByText('Бишкек · Чуйская область')).not.toBeInTheDocument();
    expect(screen.queryByText('Бишкек · GMT+6')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Детали поездки/ })).toBeInTheDocument();
    expect(screen.queryByRole('spinbutton', { name: /Взнос за место/ })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Водитель' }));
    expect(screen.queryByRole('button', { name: /Детали поездки/ })).not.toBeInTheDocument();
    expect(screen.getByRole('spinbutton', { name: /Взнос за место/ })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Опубликовать поездку' })).toBeInTheDocument();
  });
});
