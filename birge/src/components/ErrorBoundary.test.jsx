import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest';
import '../i18n';
import ErrorBoundary from './ErrorBoundary';
import { copyToClipboardSafely } from '../utils/platform';

vi.mock('../sentry', () => ({
  captureException: vi.fn(),
}));

vi.mock('../utils/platform', () => ({
  copyToClipboardSafely: vi.fn().mockResolvedValue(true),
}));

function BrokenChild({ shouldThrow }) {
  if (shouldThrow) throw new Error('Boom render crash');
  return <div>Healthy content</div>;
}

describe('ErrorBoundary', () => {
  let consoleSpy;

  beforeEach(() => {
    consoleSpy = vi.spyOn(console, 'error').mockImplementation(() => {});
    vi.clearAllMocks();
  });

  afterEach(() => {
    consoleSpy.mockRestore();
  });

  test('catches render errors, copies stack safely, and resets when retry is clicked', async () => {
    const onReset = vi.fn();
    const { container, rerender } = render(
      <ErrorBoundary onReset={onReset}>
        <BrokenChild shouldThrow />
      </ErrorBoundary>,
    );

    expect(screen.getByText('Что-то пошло не так')).toBeInTheDocument();

    const details = container.querySelector('details');
    if (details) details.open = true;
    fireEvent.click(screen.getByRole('button', { name: 'Скопировать' }));

    await waitFor(() => {
      expect(copyToClipboardSafely).toHaveBeenCalledTimes(1);
      expect(screen.getByRole('button', { name: 'Скопировано' })).toBeInTheDocument();
    });

    rerender(
      <ErrorBoundary onReset={onReset}>
        <BrokenChild shouldThrow={false} />
      </ErrorBoundary>,
    );
    fireEvent.click(screen.getByRole('button', { name: 'Попробовать снова' }));
    expect(onReset).toHaveBeenCalledTimes(1);
    expect(screen.getByText('Healthy content')).toBeInTheDocument();
  });
});
