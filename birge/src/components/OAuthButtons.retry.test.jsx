import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest';
import '../i18n';
import OAuthButtons from './OAuthButtons';

vi.mock('../utils/oauth', () => ({
  oauthConfig: {
    google: { enabled: true, clientId: 'test-google-client' },
    apple: { enabled: false, clientId: '' },
  },
  loadGoogleIdentity: vi.fn(),
  initializeGoogleIdentity: vi.fn(),
  releaseGoogleCredentialHandler: vi.fn(),
  loadAppleIdentity: vi.fn(),
}));

vi.mock('../utils/api', () => ({
  api: {
    loginWithProvider: vi.fn(),
    linkProvider: vi.fn(),
  },
}));

import { initializeGoogleIdentity, loadGoogleIdentity } from '../utils/oauth';

describe('OAuthButtons Google load retry', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    window.google = { accounts: { id: { renderButton: vi.fn() } } };
  });

  afterEach(() => {
    delete window.google;
  });

  test('retries the GIS script from the error state and renders the Google button', async () => {
    loadGoogleIdentity
      .mockRejectedValueOnce(new Error('script_load_failed'))
      .mockResolvedValueOnce(undefined);
    initializeGoogleIdentity.mockReturnValue(true);

    render(<OAuthButtons />);

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Не удалось войти через соцсеть',
    );
    const retry = screen.getByRole('button', { name: 'Повторить' });

    fireEvent.click(retry);

    await waitFor(() => expect(loadGoogleIdentity).toHaveBeenCalledTimes(2));
    await waitFor(() => expect(screen.queryByRole('alert')).not.toBeInTheDocument());
    expect(screen.queryByRole('button', { name: 'Повторить' })).not.toBeInTheDocument();
    expect(window.google.accounts.id.renderButton).toHaveBeenCalledTimes(1);
  });

  test('does not mount web OAuth SDKs inside Capacitor native WebView', () => {
    window.Capacitor = { isNativePlatform: () => true };
    try {
      const { container } = render(<OAuthButtons />);
      expect(container).toBeEmptyDOMElement();
      expect(loadGoogleIdentity).not.toHaveBeenCalled();
    } finally {
      delete window.Capacitor;
    }
  });

  test('re-renders the Google button when data-theme changes between light and dark', async () => {
    document.documentElement.setAttribute('data-theme', 'light');
    loadGoogleIdentity.mockResolvedValue(undefined);
    initializeGoogleIdentity.mockReturnValue(true);

    try {
      render(<OAuthButtons />);
      await waitFor(() => expect(window.google.accounts.id.renderButton).toHaveBeenCalledTimes(1));
      expect(window.google.accounts.id.renderButton.mock.calls[0][1]).toEqual(
        expect.objectContaining({ theme: 'outline', width: 320 }),
      );

      document.documentElement.setAttribute('data-theme', 'dark');
      await waitFor(() => expect(window.google.accounts.id.renderButton).toHaveBeenCalledTimes(2));
      expect(window.google.accounts.id.renderButton.mock.calls[1][1]).toEqual(
        expect.objectContaining({ theme: 'filled_black', width: 320 }),
      );
      expect(loadGoogleIdentity).toHaveBeenCalledTimes(1);
    } finally {
      document.documentElement.removeAttribute('data-theme');
    }
  });
});
