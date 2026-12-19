import { describe, expect, test } from 'vitest';
import { resolvePanicOutcome } from './panic';

const t = (key) => `tr:${key}`;

describe('resolvePanicOutcome', () => {
  test('returns info success outcome when sent is true', () => {
    expect(resolvePanicOutcome({ sent: true }, null, t)).toEqual({
      ok: true,
      title: 'tr:app.panic_sent_title',
      message: 'tr:app.panic_sent_desc',
      variant: 'info',
    });
  });

  test('maps known backend reason keys to localized messages without leaking raw codes', () => {
    for (const reason of ['admin_chat_missing', 'bot_token_missing', 'delivery_failed', 'rate_limited']) {
      const out = resolvePanicOutcome({ sent: false, reason }, null, t);
      expect(out.ok).toBe(false);
      expect(out.variant).toBe('error');
      expect(out.message).toBe(`tr:app.panic_reason_${reason}`);
    }
  });

  test('falls back to generic message for unknown backend reason', () => {
    const out = resolvePanicOutcome({ sent: false, reason: 'unexpected_code' }, null, t);
    expect(out.ok).toBe(false);
    expect(out.message).toBe('tr:app.panic_failed_desc');
  });

  test('maps thrown 429 and generic network errors', () => {
    expect(resolvePanicOutcome(null, { status: 429 }, t).message).toBe('tr:app.panic_reason_rate_limited');
    expect(resolvePanicOutcome(null, new Error('offline'), t).message).toBe('tr:app.panic_reason_network');
  });
});
