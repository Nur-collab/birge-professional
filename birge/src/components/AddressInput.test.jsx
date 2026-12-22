import React, { useState } from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, test, vi } from 'vitest';
import AddressInput from './AddressInput';
import { api } from '../utils/api';

vi.mock('../utils/api', () => ({
  api: {
    getPlaces: vi.fn(),
    geocodeAddress: vi.fn(),
  },
  tokenStorage: { get: vi.fn(() => 'token') },
}));

function Harness() {
  const [value, setValue] = useState('');
  return <AddressInput value={value} onChange={setValue} placeholder="Адрес" name="address" />;
}

beforeEach(() => {
  api.getPlaces.mockResolvedValue([
    {
      id: 'ala_archa',
      name: 'ЖК «Ала-Арча»',
      category: 'districts',
      lat: 42.838,
      lng: 74.552,
      aliases: ['жилмассив ала-арча'],
      show_in_hubs: true,
    },
  ]);
  api.geocodeAddress.mockResolvedValue([]);
});

describe('AddressInput accessibility', () => {
  test('selects a suggestion with ArrowDown and Enter', async () => {
    render(<Harness />);
    await waitFor(() => expect(api.getPlaces).toHaveBeenCalled());
    const input = screen.getByRole('combobox', { name: 'Адрес' });

    fireEvent.change(input, { target: { value: 'Ала' } });
    expect(input).toHaveAttribute('aria-expanded', 'true');
    expect(screen.getByRole('listbox')).toBeInTheDocument();

    fireEvent.keyDown(input, { key: 'ArrowDown' });
    expect(screen.getAllByRole('option')[0]).toHaveAttribute('aria-selected', 'true');

    fireEvent.keyDown(input, { key: 'Enter' });
    expect(input).toHaveValue('ЖК «Ала-Арча»');
    expect(input).toHaveAttribute('aria-expanded', 'false');
    expect(screen.queryByRole('listbox')).not.toBeInTheDocument();
  });

  test('closes suggestions with Escape', async () => {
    render(<Harness />);
    await waitFor(() => expect(api.getPlaces).toHaveBeenCalled());
    const input = screen.getByRole('combobox', { name: 'Адрес' });

    fireEvent.change(input, { target: { value: 'Ала' } });
    expect(screen.getByRole('listbox')).toBeInTheDocument();

    fireEvent.keyDown(input, { key: 'Escape' });
    expect(input).toHaveAttribute('aria-expanded', 'false');
    expect(screen.queryByRole('listbox')).not.toBeInTheDocument();
  });

  test('preserves coordinates when selecting a geocoded street and normalizes Kyrgyz letters', async () => {
    const onSelectPlace = vi.fn();
    api.getPlaces.mockResolvedValue([
      {
        id: 'ak_orgo',
        name: 'ж/м Ак-Өргө',
        category: 'districts',
        lat: 42.8476,
        lng: 74.5219,
        aliases: ['ак орго'],
        show_in_hubs: true,
      },
    ]);
    api.geocodeAddress.mockResolvedValue([
      { label: 'улица Ахунбаева Исы, 100', lat: 42.84288, lng: 74.60088, source: 'photon' },
    ]);

    function CoordsHarness() {
      const [value, setValue] = useState('');
      return (
        <AddressInput
          value={value}
          onChange={setValue}
          onSelectPlace={onSelectPlace}
          placeholder="Адрес"
          name="address"
        />
      );
    }

    render(<CoordsHarness />);
    await waitFor(() => expect(api.getPlaces).toHaveBeenCalled());
    const input = screen.getByRole('combobox', { name: 'Адрес' });

    fireEvent.change(input, { target: { value: 'Өргө' } });
    expect(screen.getByRole('option', { name: 'ж/м Ак-Өргө' })).toBeInTheDocument();

    fireEvent.change(input, { target: { value: 'Ахунбаева 100' } });
    const streetOption = await screen.findByRole('option', { name: 'улица Ахунбаева Исы, 100' });
    fireEvent.mouseDown(streetOption);
    fireEvent.click(streetOption);

    expect(onSelectPlace).toHaveBeenLastCalledWith({
      label: 'улица Ахунбаева Исы, 100',
      lat: 42.84288,
      lng: 74.60088,
    });
    const streetCalls = onSelectPlace.mock.calls.filter(
      ([arg]) => arg?.label === 'улица Ахунбаева Исы, 100',
    );
    expect(streetCalls).toHaveLength(1);
  });
});
