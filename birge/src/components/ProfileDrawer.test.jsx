import React from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, test, vi } from 'vitest';
import '../i18n';
import ProfileDrawer from './ProfileDrawer';

describe('ProfileDrawer', () => {
  const user = {
    id: 5,
    name: 'Нурбек',
    phone: '+996555112233',
    trust_rating: 4.9,
    is_verified: true,
    trips_today: 1,
    car_model: 'Toyota Camry',
    car_plate: '01KG123ABC',
  };

  beforeEach(() => {
    document.body.style.overflow = '';
  });

  test('renders user summary, car badge, and handles navigation actions', () => {
    const onClose = vi.fn();
    const onOpenProfile = vi.fn();
    const onOpenHistory = vi.fn();
    const onOpenSettings = vi.fn();
    const onToggleTheme = vi.fn();
    const onLogout = vi.fn();

    render(
      <ProfileDrawer
        open
        onClose={onClose}
        currentUser={user}
        theme="light"
        onToggleTheme={onToggleTheme}
        onOpenProfile={onOpenProfile}
        onOpenHistory={onOpenHistory}
        onOpenSettings={onOpenSettings}
        onLogout={onLogout}
      />,
    );

    const dialog = screen.getByRole('dialog', { name: 'Меню профиля' });
    expect(dialog).toBeInTheDocument();
    expect(screen.getByText('Нурбек')).toBeInTheDocument();
    expect(screen.getByText('Toyota Camry')).toBeInTheDocument();
    expect(screen.getByText('01KG123ABC')).toBeInTheDocument();
    expect(document.body.style.overflow).toBe('hidden');

    fireEvent.click(screen.getByRole('button', { name: 'Профиль и отзывы' }));
    expect(onClose).toHaveBeenCalledTimes(1);
    expect(onOpenProfile).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole('button', { name: 'Тёмная тема' }));
    expect(onToggleTheme).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole('button', { name: 'Выйти' }));
    expect(onLogout).toHaveBeenCalledTimes(1);
  });

  test('closes on Escape key and restores body scroll', () => {
    const onClose = vi.fn();
    const { rerender } = render(
      <ProfileDrawer
        open
        onClose={onClose}
        currentUser={user}
        theme="dark"
        onToggleTheme={vi.fn()}
        onOpenProfile={vi.fn()}
        onOpenHistory={vi.fn()}
        onOpenSettings={vi.fn()}
        onLogout={vi.fn()}
      />,
    );

    expect(document.body.style.overflow).toBe('hidden');
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(onClose).toHaveBeenCalledTimes(1);

    rerender(
      <ProfileDrawer
        open={false}
        onClose={onClose}
        currentUser={user}
        theme="dark"
        onToggleTheme={vi.fn()}
        onOpenProfile={vi.fn()}
        onOpenHistory={vi.fn()}
        onOpenSettings={vi.fn()}
        onLogout={vi.fn()}
      />,
    );
    expect(document.body.style.overflow).toBe('');
  });
});
