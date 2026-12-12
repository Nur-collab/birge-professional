import React, { useRef, useState } from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, test, vi } from 'vitest';
import { useModalFocusTrap } from './useModalFocusTrap';

function DummyModal({ onClose, canClose = true, label = 'Test Modal' }) {
  const ref = useRef(null);
  const canCloseRef = useRef(canClose);
  canCloseRef.current = canClose;
  useModalFocusTrap({ containerRef: ref, onClose, canCloseRef });
  return (
    <div ref={ref} role="dialog" aria-modal="true" aria-label={label}>
      <button type="button">First</button>
      <input type="text" aria-label="Middle" />
      <button type="button">Last</button>
    </div>
  );
}

describe('useModalFocusTrap', () => {
  test('locks body scroll, traps Tab/Shift+Tab, and closes on Escape', () => {
    const onClose = vi.fn();
    document.body.style.overflow = 'auto';
    const { unmount } = render(<DummyModal onClose={onClose} />);

    expect(document.body.style.overflow).toBe('hidden');
    const first = screen.getByRole('button', { name: 'First' });
    const last = screen.getByRole('button', { name: 'Last' });
    expect(document.activeElement).toBe(first);

    last.focus();
    fireEvent.keyDown(document, { key: 'Tab' });
    expect(document.activeElement).toBe(first);

    fireEvent.keyDown(document, { key: 'Tab', shiftKey: true });
    expect(document.activeElement).toBe(last);

    fireEvent.keyDown(document, { key: 'Escape' });
    expect(onClose).toHaveBeenCalledTimes(1);

    unmount();
    expect(document.body.style.overflow).toBe('auto');
  });

  test('respects canCloseRef and refcounts stacked modals on body scroll lock', () => {
    function Stacked() {
      const [showSecond, setShowSecond] = useState(true);
      return (
        <>
          <DummyModal onClose={vi.fn()} label="Outer" />
          {showSecond && (
            <DummyModal onClose={() => setShowSecond(false)} canClose={false} label="Inner" />
          )}
          <button type="button" onClick={() => setShowSecond(false)}>Force Close Inner</button>
        </>
      );
    }

    document.body.style.overflow = '';
    const { unmount } = render(<Stacked />);
    expect(document.body.style.overflow).toBe('hidden');

    fireEvent.keyDown(document, { key: 'Escape' });
    expect(screen.getByRole('dialog', { name: 'Inner' })).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Force Close Inner' }));
    expect(screen.queryByRole('dialog', { name: 'Inner' })).not.toBeInTheDocument();
    expect(document.body.style.overflow).toBe('hidden');

    unmount();
    expect(document.body.style.overflow).toBe('');
  });
});
