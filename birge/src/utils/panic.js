export const PANIC_REASON_KEYS = {
  admin_chat_missing: 'app.panic_reason_admin_chat_missing',
  bot_token_missing: 'app.panic_reason_bot_token_missing',
  delivery_failed: 'app.panic_reason_delivery_failed',
  rate_limited: 'app.panic_reason_rate_limited',
};

/**
 * Maps a panic API response or thrown error into a localized UI outcome.
 * Never leaks raw backend reason strings to the user.
 *
 * @param {{ sent?: boolean, reason?: string } | null | undefined} result
 * @param {{ status?: number } | null | undefined} error
 * @param {(key: string) => string} t
 * @returns {{ ok: boolean, title: string, message: string, variant: 'info' | 'error' }}
 */
export function resolvePanicOutcome(result, error, t) {
  if (error) {
    const message = Number(error?.status) === 429
      ? t('app.panic_reason_rate_limited')
      : t('app.panic_reason_network');
    return {
      ok: false,
      title: t('app.panic_failed_title'),
      message,
      variant: 'error',
    };
  }
  if (result?.sent) {
    return {
      ok: true,
      title: t('app.panic_sent_title'),
      message: t('app.panic_sent_desc'),
      variant: 'info',
    };
  }
  const reasonKey = result?.reason ? PANIC_REASON_KEYS[result.reason] : null;
  return {
    ok: false,
    title: t('app.panic_failed_title'),
    message: reasonKey ? t(reasonKey) : t('app.panic_failed_desc'),
    variant: 'error',
  };
}
