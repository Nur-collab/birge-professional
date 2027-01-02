import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, test, vi } from 'vitest';
import '../i18n';
import MapPickerModal from './MapPickerModal';
import { api } from '../utils/api';

vi.mock('../utils/api', () => ({
  api: { reverseGeocode: vi.fn(), getPlaces: vi.fn(() => Promise.resolve([])) },
  tokenStorage: { get: vi.fn(() => null) },
}));

vi.mock('./AddressInput', () => ({
  default: ({ placeholder, onSelectPlace }) => (
    <div>
      <input aria-label={placeholder} placeholder={placeholder} readOnly value="" />
      <button
        type="button"
        onClick={() => onSelectPlace?.({ label: 'ТРК Asia Mall', lat: 42.8559, lng: 74.5852 })}
      >
        select-search-place
      </button>
    </div>
  ),
}));

vi.mock('./RealMap', () => ({
  default: ({ onPickPoint, centerPickMode, otherPoint }) => (
    <div>
      <span data-testid="center-mode">{String(Boolean(centerPickMode))}</span>
      <span data-testid="other-point">{otherPoint ? otherPoint.label : 'none'}</span>
      <button
        type="button"
        onClick={() => onPickPoint({ lat: 42.8746, lng: 74.6123 })}
      >
        pick-map-point
      </button>
    </div>
  ),
}));

describe('MapPickerModal', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    api.reverseGeocode.mockResolvedValue({
      label: 'ул. Киевская, 95',
      lat: 42.8746,
      lng: 74.6123,
    });
  });

  test('uses center-pin mode, removes subtitle, debounces reverse geocode, and confirms point', async () => {
    const onConfirm = vi.fn();
    render(
      <MapPickerModal
        mode="from"
        initialPoint={{ lat: 42.871, lng: 74.601 }}
        otherPoint={{ lat: 42.88, lng: 74.62, label: 'B', color: '#dc2626' }}
        onConfirm={onConfirm}
        onClose={vi.fn()}
      />,
    );

    expect(screen.queryByText(/Нажмите на карту, чтобы выбрать точку/)).not.toBeInTheDocument();
    expect(await screen.findByTestId('center-mode')).toHaveTextContent('true');
    expect(screen.getByTestId('other-point')).toHaveTextContent('B');

    await waitFor(() => expect(api.reverseGeocode).toHaveBeenCalledWith(42.871, 74.601));

    fireEvent.click(screen.getByText('pick-map-point'));
    await waitFor(
      () => expect(api.reverseGeocode).toHaveBeenCalledWith(42.8746, 74.6123),
      { timeout: 1500 },
    );

    expect(await screen.findByText(/Киевская, 95/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Готово' }));

    expect(onConfirm).toHaveBeenCalledWith({
      label: 'ул. Киевская, 95',
      lat: 42.8746,
      lng: 74.6123,
    });
  });

  test('uses selected search suggestion directly without waiting for reverse geocode', async () => {
    const onConfirm = vi.fn();
    render(<MapPickerModal mode="to" initialPoint={null} onConfirm={onConfirm} onClose={vi.fn()} />);

    fireEvent.click(screen.getByText('select-search-place'));
    expect(await screen.findByText('ТРК Asia Mall')).toBeInTheDocument();
    expect(api.reverseGeocode).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole('button', { name: 'Готово' }));
    expect(onConfirm).toHaveBeenCalledWith({
      label: 'ТРК Asia Mall',
      lat: 42.8559,
      lng: 74.5852,
    });
  });

  test('allows confirming valid coordinates with fallback label when geocoder fails', async () => {
    api.reverseGeocode.mockRejectedValueOnce(new Error('geocoder unavailable'));
    const onConfirm = vi.fn();
    render(
      <MapPickerModal mode="to" initialPoint={null} onConfirm={onConfirm} onClose={vi.fn()} />,
    );

    const confirm = screen.getByRole('button', { name: 'Готово' });
    expect(confirm).toBeDisabled();
    fireEvent.click(await screen.findByText('pick-map-point'));
    expect(await screen.findByText(/Не удалось получить адрес/, {}, { timeout: 1500 })).toBeInTheDocument();
    expect(confirm).not.toBeDisabled();
    fireEvent.click(confirm);
    expect(onConfirm).toHaveBeenCalledWith({
      label: 'Точка на карте (42.8746, 74.6123)',
      lat: 42.8746,
      lng: 74.6123,
    });
  });

  test('allows confirming valid coordinates with custom label when reverse geocode returns empty', async () => {
    api.reverseGeocode.mockResolvedValueOnce({ label: '' });
    const onConfirm = vi.fn();
    render(<MapPickerModal mode="from" onConfirm={onConfirm} onClose={vi.fn()} />);

    fireEvent.click(await screen.findByText('pick-map-point'));

    const labelInput = await screen.findByPlaceholderText(
      'Подпись точки (например, ул. или ориентир)',
      {},
      { timeout: 1500 },
    );
    fireEvent.change(labelInput, { target: { value: 'Арча-Бешик, конечная' } });
    fireEvent.click(screen.getByRole('button', { name: 'Готово' }));

    await waitFor(() => {
      expect(onConfirm).toHaveBeenCalledWith({
        label: 'Арча-Бешик, конечная',
        lat: 42.8746,
        lng: 74.6123,
      });
    });
  });
});
