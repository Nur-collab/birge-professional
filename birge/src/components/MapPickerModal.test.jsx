import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, test, vi } from 'vitest';
import '../i18n';
import MapPickerModal from './MapPickerModal';
import { api } from '../utils/api';

vi.mock('../utils/api', () => ({
  api: { reverseGeocode: vi.fn() },
}));

vi.mock('./RealMap', () => ({
  default: ({ onPickPoint }) => (
    <button
      type="button"
      onClick={() => onPickPoint({ lat: 42.8746, lng: 74.6123 })}
    >
      pick-map-point
    </button>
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

  test('turns a tapped point into an exact address and confirms it', async () => {
    const onConfirm = vi.fn();
    render(
      <MapPickerModal
        mode="from"
        initialPoint={{ lat: 42.871, lng: 74.601 }}
        onConfirm={onConfirm}
        onClose={vi.fn()}
      />,
    );

    await waitFor(() => expect(api.reverseGeocode).toHaveBeenCalledWith(42.871, 74.601));

    fireEvent.click(await screen.findByText('pick-map-point'));

    expect(await screen.findByText(/Киевская, 95/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Готово' }));

    expect(onConfirm).toHaveBeenCalledWith({
      label: 'ул. Киевская, 95',
      lat: 42.8746,
      lng: 74.6123,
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
    expect(await screen.findByText(/Не удалось получить адрес/)).toBeInTheDocument();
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

    const labelInput = await screen.findByPlaceholderText('Подпись точки (например, ул. или ориентир)');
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
