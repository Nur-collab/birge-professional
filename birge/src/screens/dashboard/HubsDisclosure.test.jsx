import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, test, vi } from 'vitest';
import '../../i18n';
import HubsDisclosure from './HubsDisclosure';
import { api } from '../../utils/api';

vi.mock('../../utils/api', () => ({
  api: {
    getPlaces: vi.fn(),
  },
}));

describe('HubsDisclosure', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  test('filters education hubs correctly', async () => {
    api.getPlaces.mockResolvedValue([
      { name: 'Политех', category: 'education', lat: 42.8467, lng: 74.5872, show_in_hubs: true },
      { name: 'ЦУМ', category: 'center', lat: 42.8757, lng: 74.6131, show_in_hubs: true },
    ]);

    render(
      <HubsDisclosure
        showHubs
        onToggleHubs={vi.fn()}
        tagTarget="to"
        onChangeTarget={vi.fn()}
        selectedCategory="education"
        onChangeCategory={vi.fn()}
        from=""
        to=""
        onSelectHub={vi.fn()}
      />,
    );

    expect(await screen.findByRole('button', { name: 'Политех' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'ЦУМ' })).not.toBeInTheDocument();
  });

  test('shows user-visible error message when catalog fetch fails', async () => {
    api.getPlaces.mockRejectedValue(new Error('offline'));

    render(
      <HubsDisclosure
        showHubs
        onToggleHubs={vi.fn()}
        tagTarget="to"
        onChangeTarget={vi.fn()}
        selectedCategory="all"
        onChangeCategory={vi.fn()}
        from=""
        to=""
        onSelectHub={vi.fn()}
      />,
    );

    await waitFor(() => {
      expect(screen.getByText('Не удалось загрузить популярные точки')).toBeInTheDocument();
    });
    expect(screen.getByRole('button', { name: 'Вузы' })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Вузы' }));
  });
});
