import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, test, vi } from 'vitest';
import '../i18n';
import { api } from '../utils/api';
import Settings from './Settings';

// Must run before Settings (and utils/oauth) are evaluated, otherwise the
// section is hidden because no provider looks configured.
vi.hoisted(() => {
  vi.stubEnv('VITE_GOOGLE_CLIENT_ID', 'test-google-client');
  vi.stubEnv('VITE_APPLE_CLIENT_ID', '');
});

vi.mock('../utils/api', () => ({
  api: {
    getLinkedProviders: vi.fn(),
    unlinkProvider: vi.fn(),
    updateProfile: vi.fn(),
    uploadProfilePhoto: vi.fn(),
    uploadCarPhoto: vi.fn(),
    exportMyData: vi.fn(),
    deleteAccount: vi.fn(),
    setBackupPassword: vi.fn(),
    removeBackupPassword: vi.fn(),
  },
}));

describe('Settings linked OAuth accounts', () => {
  const user = {
    id: 1,
    name: 'Айбек',
    phone: '+996555123456',
    is_verified: true,
  };

  beforeEach(() => {
    vi.clearAllMocks();
  });

  test('shows linked providers, hides their button and unlinks the account', async () => {
    api.getLinkedProviders.mockResolvedValue({ providers: ['google'] });
    api.unlinkProvider.mockResolvedValue({ linked: false, provider: 'google' });

    render(
      <Settings
        currentUser={user}
        onBack={vi.fn()}
        onUpdate={vi.fn()}
        onAccountDeleted={vi.fn()}
      />,
    );

    expect(await screen.findByText('Связанные аккаунты')).toBeInTheDocument();
    await waitFor(() => expect(api.getLinkedProviders).toHaveBeenCalledTimes(1));
    expect(await screen.findByText('Google')).toBeInTheDocument();

    // A provider that is already linked is not offered a second time.
    await waitFor(() => {
      expect(document.querySelector('.oauth-google-slot')).toBeNull();
    });

    fireEvent.click(screen.getByRole('button', { name: 'Отвязать: Google' }));

    await waitFor(() => expect(api.unlinkProvider).toHaveBeenCalledWith('google'));
    await waitFor(() => {
      expect(screen.queryByText('Google')).not.toBeInTheDocument();
    });
  });

  test('shows an error and retries loading linked providers', async () => {
    api.getLinkedProviders
      .mockRejectedValueOnce(new Error())
      .mockResolvedValueOnce({ providers: ['google'] });

    render(
      <Settings
        currentUser={user}
        onBack={vi.fn()}
        onUpdate={vi.fn()}
        onAccountDeleted={vi.fn()}
      />,
    );

    const error = await screen.findByRole('alert');
    expect(error).toHaveTextContent('Не удалось загрузить привязанные аккаунты');
    expect(document.querySelector('.oauth-google-slot')).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: 'Повторить' }));

    await waitFor(() => expect(api.getLinkedProviders).toHaveBeenCalledTimes(2));
    expect(await screen.findByText('Google')).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  test('does not refetch linked providers when only the profile changes', async () => {
    api.getLinkedProviders.mockResolvedValue({ providers: ['google'] });
    const props = {
      currentUser: user,
      onBack: vi.fn(),
      onUpdate: vi.fn(),
      onAccountDeleted: vi.fn(),
    };
    const { rerender } = render(<Settings {...props} />);

    await waitFor(() => expect(api.getLinkedProviders).toHaveBeenCalledTimes(1));

    rerender(<Settings {...props} currentUser={{ ...user, name: 'Новое имя' }} />);

    await waitFor(() => expect(api.getLinkedProviders).toHaveBeenCalledTimes(1));
  });

  test('ignores repeated unlink clicks while the request is in flight', async () => {
    api.getLinkedProviders.mockResolvedValue({ providers: ['google'] });
    api.unlinkProvider.mockResolvedValue({ linked: false, provider: 'google' });

    render(
      <Settings
        currentUser={user}
        onBack={vi.fn()}
        onUpdate={vi.fn()}
        onAccountDeleted={vi.fn()}
      />,
    );

    const unlink = await screen.findByRole('button', { name: 'Отвязать: Google' });
    fireEvent.click(unlink);
    fireEvent.click(unlink);

    expect(api.unlinkProvider).toHaveBeenCalledTimes(1);
    await waitFor(() => {
      expect(screen.queryByText('Google')).not.toBeInTheDocument();
    });
  });
});
