import React from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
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
    expect(screen.getByText('Виден только вам')).toBeInTheDocument();
    expect(screen.getByText('Лимит защищает от коммерческого извоза.')).toBeInTheDocument();
  });

  test('puts settings gear in header, history row above reviews, and hides duplicate verified card', async () => {
    const onShowSettings = vi.fn();
    const onShowHistory = vi.fn();
    const { container } = render(
      <Profile
        currentUser={{
          id: 3,
          name: 'Нурбек',
          phone: '+996777505511',
          is_verified: true,
          reviews: [
            { id: 1, author_name: 'Алия', rating: 5, text: 'Отличная поездка' },
          ],
          trust_rating: 5.0,
          registered_since: 2024,
        }}
        onUpdate={vi.fn()}
        onShowSettings={onShowSettings}
        onShowHistory={onShowHistory}
        onBack={vi.fn()}
      />,
    );

    const settingsBtn = await screen.findByRole('button', { name: 'Настройки' });
    expect(settingsBtn.closest('.profile-top-bar')).toBeTruthy();
    fireEvent.click(settingsBtn);
    expect(onShowSettings).toHaveBeenCalledTimes(1);

    expect(screen.queryByText('Аккаунт верифицирован')).not.toBeInTheDocument();
    expect(screen.getByRole('img', { name: 'Верифицированный пользователь' })).toBeInTheDocument();

    const historyBtn = screen.getByRole('button', { name: /История поездок/i });
    const reviewsHeading = screen.getByRole('heading', { name: 'Отзывы' });
    expect(
      historyBtn.compareDocumentPosition(reviewsHeading) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
    fireEvent.click(historyBtn);
    expect(onShowHistory).toHaveBeenCalledTimes(1);

    // No legacy overlay text on avatar
    expect(container.querySelector('.avatar-overlay')).toBeNull();
    expect(screen.queryByText('ИЗМЕНИТЬ')).not.toBeInTheDocument();
  });

  test('hides empty review quotes and caps initial reviews at 3 with expand/collapse toggle', async () => {
    render(
      <Profile
        currentUser={{
          id: 2,
          name: 'Тимур',
          phone: '+996555222333',
          reviews: [
            { id: 1, author_name: 'Первый', rating: 4, text: '' },
            { id: 2, author_name: 'Второй', rating: -2, text: '   ' },
            { id: 3, author_name: 'Третий', rating: 9, text: 'Отлично' },
            { id: 4, author_name: 'Четвёртый', rating: 5, text: 'Супер водитель' },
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

    // Sorted newest first by id: 4, 3, 2 visible initially; 1 hidden
    expect(await screen.findByText('Четвёртый')).toBeInTheDocument();
    expect(screen.getByText('Третий')).toBeInTheDocument();
    expect(screen.getByText('Второй')).toBeInTheDocument();
    expect(screen.queryByText('Первый')).not.toBeInTheDocument();

    // Empty review quote is never rendered as quotes
    expect(screen.queryByText('""')).not.toBeInTheDocument();
    expect(document.querySelectorAll('.review-text')).toHaveLength(2);

    const expandBtn = screen.getByRole('button', { name: 'Все отзывы (4)' });
    fireEvent.click(expandBtn);
    expect(screen.getByText('Первый')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Свернуть' })).toBeInTheDocument();
  });
});
