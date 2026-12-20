import React from 'react';
import { act, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, test, vi } from 'vitest';
import PushNotification from './PushNotification';

describe('PushNotification', () => {
  afterEach(() => {
    vi.useRealTimers();
  });

  test('hides immediately when show flips false and resets timer on replacement content', () => {
    vi.useFakeTimers();
    const onClose = vi.fn();
    const { rerender } = render(
      <PushNotification show title="First" message="Msg 1" onClose={onClose} />,
    );

    expect(screen.getByText('First')).toBeInTheDocument();

    act(() => {
      vi.advanceTimersByTime(2500);
    });
    rerender(
      <PushNotification show title="Second" message="Msg 2" onClose={onClose} />,
    );

    act(() => {
      vi.advanceTimersByTime(2500);
    });
    expect(onClose).not.toHaveBeenCalled();

    rerender(
      <PushNotification show={false} title="Second" message="Msg 2" onClose={onClose} />,
    );
    expect(screen.queryByText('Second')).not.toBeInTheDocument();
  });
});
