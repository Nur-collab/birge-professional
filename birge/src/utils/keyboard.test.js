import { describe, expect, it } from 'vitest';
import { isKeyboardInput, shouldHideBottomNav } from './keyboard';

const input = (type) => {
  const el = document.createElement('input');
  el.type = type;
  return el;
};

describe('bottom nav visibility around mobile keyboards', () => {
  it('keeps the bottom nav visible when a native time picker has focus', () => {
    expect(shouldHideBottomNav({
      activeElement: input('time'),
      viewportShrunk: true,
      touchOrNarrow: true,
    })).toBe(false);
  });

  it('keeps the bottom nav visible for other native date pickers', () => {
    for (const type of ['date', 'datetime-local', 'month', 'week']) {
      expect(shouldHideBottomNav({
        activeElement: input(type),
        viewportShrunk: true,
        touchOrNarrow: true,
      })).toBe(false);
    }
  });

  it('hides the bottom nav for a focused text field on mobile', () => {
    expect(shouldHideBottomNav({
      activeElement: input('text'),
      touchOrNarrow: true,
    })).toBe(true);
  });

  it('hides the bottom nav when the mobile viewport shrinks for the keyboard', () => {
    expect(shouldHideBottomNav({
      activeElement: document.body,
      viewportShrunk: true,
      touchOrNarrow: true,
    })).toBe(true);
  });

  it('keeps the bottom nav on desktop unless the viewport shrank', () => {
    expect(shouldHideBottomNav({
      activeElement: input('text'),
      touchOrNarrow: false,
    })).toBe(false);
    expect(shouldHideBottomNav({
      activeElement: input('text'),
      viewportShrunk: true,
      touchOrNarrow: false,
    })).toBe(true);
  });

  it('does not classify native pickers or non-typing inputs as keyboard input', () => {
    expect(isKeyboardInput(input('time'))).toBe(false);
    expect(isKeyboardInput(input('checkbox'))).toBe(false);
    expect(isKeyboardInput(document.createElement('textarea'))).toBe(true);
  });
});
