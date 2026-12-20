import React from 'react';
import { render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, test, vi } from 'vitest';
import '../i18n';
import Profile from './Profile';

vi.mock('../utils/api', () => ({
  api: {
    getCurrentUser: vi.fn(),
    uploadProfilePhoto: vi.fn(),
    verifyAccount: vi.fn(),
  },
}));

describe('Profile', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  test('shows honest New rating label when user has zero reviews and renders trips_today limit', async () => {
    render(
      <Profile
        currentUser={{
          id: 1,
          name: 'Айгуль',
          phone: '+996555111222',
          reviews: [],
          trust_rating: 5.0,
          registered_since: 2026,
          trips_today: 2,
          car_model: 'Toyota Prius',
        }}
        onUpdate={vi.fn()}
        onShowSettings={vi.fn()}
        onShowHistory={vi.fn()}
        onBack={vi.fn()}
      />,
    );

    expect(await screen.findByText('Новый')).toBeInTheDocument();
    expect(screen.getByText('2 / 3')).toBeInTheDocument();
    expect(screen.getByText('Айгуль')).toBeInTheDocument();
    expect(screen.getByText('+996 555 111 222')).toBeInTheDocument();
  });

  test('safely renders reviews even if rating is invalid or out of bounds', async () => {
    render(
      <Profile
        currentUser={{
          id: 2,
          name: 'Тимур',
          phone: '+996555222333',
          reviews: [
            { id: 1, author_name: 'Алия', rating: -2, text: 'Ок' },
            { id: 2, author_name: 'Нурбек', rating: 9, text: 'Отлично' },
          ],
          trust_rating: 4.5,
          registered_since: 2026,
        }}
        onUpdate={vi.fn()}
        onShowSettings={vi.fn()}
        onShowHistory={vi.fn()}
        onBack={vi.fn()}
      />,
    );

    expect(await screen.findByText('Алия')).toBeInTheDocument();
    expect(screen.getByText('Нурбек')).toBeInTheDocument();
  });
});
