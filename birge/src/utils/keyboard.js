const NATIVE_PICKER_TYPES = ['date', 'time', 'datetime-local', 'month', 'week', 'color'];
const NON_KEYBOARD_INPUT_TYPES = [
  'checkbox',
  'radio',
  'file',
  'range',
  'button',
  'submit',
  'reset',
  ...NATIVE_PICKER_TYPES,
];

const inputType = (el) => String(el?.type || 'text').toLowerCase();

export function isNativePickerInput(el) {
  return el?.tagName?.toUpperCase() === 'INPUT' && NATIVE_PICKER_TYPES.includes(inputType(el));
}

export function isKeyboardInput(el) {
  if (!el || typeof el.tagName !== 'string') return false;
  const tag = el.tagName.toUpperCase();
  if (tag === 'TEXTAREA' || tag === 'SELECT') return true;
  if (tag !== 'INPUT') return false;
  return !NON_KEYBOARD_INPUT_TYPES.includes(inputType(el));
}

/**
 * The floating tab bar is hidden only while a real on-screen keyboard is up.
 * Native date/time pickers can shrink the visual viewport and keep focus on
 * the input after closing, so they must not be treated as keyboard input.
 */
export function shouldHideBottomNav({
  activeElement,
  viewportShrunk = false,
  touchOrNarrow = false,
}) {
  if (isNativePickerInput(activeElement)) return false;
  return Boolean(viewportShrunk) || Boolean(touchOrNarrow && isKeyboardInput(activeElement));
}
