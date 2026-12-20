import { useEffect, useRef } from 'react';

const FOCUSABLE_SELECTOR = [
  'a[href]',
  'button:not([disabled])',
  'input:not([disabled]):not([type="hidden"])',
  'select:not([disabled])',
  'textarea:not([disabled])',
  '[tabindex]:not([tabindex="-1"])',
].join(', ');

let activeScrollLocks = 0;
let savedBodyOverflow = '';

/**
 * Check whether an element can participate in Tab traversal in both browsers and jsdom.
 * @param {HTMLElement} element
 * @returns {boolean}
 */
function isFocusableElement(element) {
  if (element.hasAttribute('hidden') || element.getAttribute('aria-hidden') === 'true') {
    return false;
  }
  if (typeof window !== 'undefined' && typeof window.getComputedStyle === 'function') {
    const style = window.getComputedStyle(element);
    if (style.display === 'none' || style.visibility === 'hidden') return false;
  }
  return true;
}

/**
 * Acquire refcounted body scroll lock and restore previous overflow when the last modal unmounts.
 * @returns {() => void}
 */
export function lockBodyScroll() {
  if (typeof document === 'undefined' || !document.body) return () => {};
  if (activeScrollLocks === 0) {
    savedBodyOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
  }
  activeScrollLocks += 1;
  let released = false;
  return () => {
    if (released) return;
    released = true;
    activeScrollLocks = Math.max(0, activeScrollLocks - 1);
    if (activeScrollLocks === 0 && document.body) {
      document.body.style.overflow = savedBodyOverflow;
    }
  };
}

/**
 * Trap Tab focus, lock body scroll, manage initial focus and Escape dismissal for modals.
 * @param {{
 *   containerRef: import('react').RefObject<HTMLElement | null>,
 *   onClose?: () => void,
 *   canCloseRef?: import('react').RefObject<boolean>,
 *   initialFocusSelector?: string | string[],
 *   initialFocusRef?: import('react').RefObject<HTMLElement | null>,
 *   restoreFocus?: boolean,
 *   lockScroll?: boolean,
 *   enabled?: boolean,
 *   resetKey?: unknown,
 * }} options
 */
export function useModalFocusTrap({
  containerRef,
  onClose,
  canCloseRef,
  initialFocusSelector = '',
  initialFocusRef,
  restoreFocus = true,
  lockScroll = true,
  enabled = true,
  resetKey = null,
}) {
  const onCloseRef = useRef(onClose);
  const canCloseFallbackRef = useRef(true);
  const effectiveCanCloseRef = canCloseRef || canCloseFallbackRef;
  const initialFocusSelectorRef = useRef(initialFocusSelector);
  initialFocusSelectorRef.current = initialFocusSelector;

  useEffect(() => {
    onCloseRef.current = onClose;
  }, [onClose]);

  useEffect(() => {
    if (!enabled || typeof document === 'undefined') return undefined;
    const previousActive = restoreFocus
      ? /** @type {HTMLElement | null} */ (document.activeElement)
      : null;
    const releaseScroll = lockScroll ? lockBodyScroll() : () => {};

    const dialog = containerRef.current;
    if (dialog) {
      const selectorValue = initialFocusSelectorRef.current;
      const candidates = Array.isArray(selectorValue)
        ? selectorValue
        : (selectorValue ? [selectorValue] : []);
      let preferred = initialFocusRef?.current || null;
      for (const selector of candidates) {
        if (preferred) break;
        const match = /** @type {HTMLElement | null} */ (dialog.querySelector(selector));
        if (match && isFocusableElement(match)) {
          preferred = match;
        }
      }
      if (!preferred) {
        preferred = /** @type {HTMLElement | null} */ (dialog.querySelector(FOCUSABLE_SELECTOR));
      }
      preferred?.focus?.({ preventScroll: true });
    }

    /**
     * @param {KeyboardEvent} event
     */
    const handleKeyDown = (event) => {
      if (event.key === 'Escape') {
        if (effectiveCanCloseRef.current !== false) {
          event.preventDefault();
          onCloseRef.current?.();
        }
        return;
      }

      if (event.key !== 'Tab') return;
      const root = containerRef.current;
      if (!root) return;

      const focusable = /** @type {HTMLElement[]} */ (
        [...root.querySelectorAll(FOCUSABLE_SELECTOR)]
      ).filter(isFocusableElement);

      if (focusable.length === 0) {
        event.preventDefault();
        return;
      }

      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      const active = document.activeElement;

      if (!root.contains(active)) {
        event.preventDefault();
        (event.shiftKey ? last : first).focus();
        return;
      }

      if (event.shiftKey && active === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && active === last) {
        event.preventDefault();
        first.focus();
      }
    };

    document.addEventListener('keydown', handleKeyDown);
    return () => {
      document.removeEventListener('keydown', handleKeyDown);
      releaseScroll();
      if (restoreFocus) {
        previousActive?.focus?.({ preventScroll: true });
      }
    };
  }, [containerRef, enabled, initialFocusRef, lockScroll, restoreFocus, resetKey, effectiveCanCloseRef]);
}
