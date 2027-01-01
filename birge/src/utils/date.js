const BISHKEK_TZ = 'Asia/Bishkek';
const ISO_DATE_RE = /^(\d{4})-(\d{2})-(\d{2})$/;

/**
 * Date string in Asia/Bishkek (YYYY-MM-DD), matching backend calendar semantics.
 * @param {number} [offsetDays=0]
 * @returns {string}
 */
export function localDateStr(offsetDays = 0) {
  const parts = new Intl.DateTimeFormat('en-CA', {
    timeZone: BISHKEK_TZ,
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  }).formatToParts(new Date());

  const value = (type) => Number(parts.find((part) => part.type === type)?.value);
  const date = new Date(Date.UTC(value('year'), value('month') - 1, value('day')));
  date.setUTCDate(date.getUTCDate() + offsetDays);

  const year = date.getUTCFullYear();
  const month = String(date.getUTCMonth() + 1).padStart(2, '0');
  const day = String(date.getUTCDate()).padStart(2, '0');
  return `${year}-${month}-${day}`;
}

/**
 * Parse a YYYY-MM-DD string as midnight in Asia/Bishkek (+06:00).
 * @param {string | null | undefined} dateStr
 * @returns {Date | null}
 */
export function parseBishkekDate(dateStr) {
  if (!dateStr || typeof dateStr !== 'string') return null;
  const trimmed = dateStr.trim();
  if (ISO_DATE_RE.test(trimmed)) {
    const parsed = new Date(`${trimmed}T00:00:00+06:00`);
    return Number.isNaN(parsed.getTime()) ? null : parsed;
  }
  const parsed = new Date(trimmed);
  return Number.isNaN(parsed.getTime()) ? null : parsed;
}

/**
 * Format a YYYY-MM-DD trip date strictly in the Asia/Bishkek timezone.
 * @param {string | null | undefined} dateStr
 * @param {string} [locale='ru-RU']
 * @param {Intl.DateTimeFormatOptions} [options]
 * @returns {string}
 */
export function formatBishkekDate(
  dateStr,
  locale = 'ru-RU',
  options = { weekday: 'short', day: 'numeric', month: 'long' },
) {
  const dt = parseBishkekDate(dateStr);
  if (!dt) return String(dateStr || '');
  return dt.toLocaleDateString(locale, { ...options, timeZone: BISHKEK_TZ });
}

/**
 * Default departure { date, time } rounded up to the next 15-minute slot in Asia/Bishkek.
 * Rolls over to tomorrow's date cleanly between 23:31 and 23:59 so time is never in the past.
 * @param {number} [minAhead=15]
 * @returns {{ date: string, time: string }}
 */
export function defaultBishkekDeparture(minAhead = 15) {
  const now = new Date();
  const safeAhead = Number.isFinite(minAhead) ? Math.max(0, Math.round(minAhead)) : 15;
  const shifted = new Date(now.getTime() + safeAhead * 60000);
  const parts = new Intl.DateTimeFormat('en-CA', {
    timeZone: BISHKEK_TZ,
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hourCycle: 'h23',
  }).formatToParts(shifted);
  const val = (type) => parts.find((p) => p.type === type)?.value;
  const year = Number(val('year'));
  const month = Number(val('month'));
  const day = Number(val('day'));
  const hour = Number(val('hour') ?? 8);
  const minute = Number(val('minute') ?? 0);
  const rawMinutes = hour * 60 + Math.ceil(minute / 15) * 15;
  const dayOverflow = Math.floor(rawMinutes / (24 * 60));
  const totalMinutes = rawMinutes % (24 * 60);
  const dateObj = new Date(Date.UTC(year, month - 1, day + dayOverflow));
  const date = `${dateObj.getUTCFullYear()}-${String(dateObj.getUTCMonth() + 1).padStart(2, '0')}-${String(dateObj.getUTCDate()).padStart(2, '0')}`;
  const time = `${String(Math.floor(totalMinutes / 60)).padStart(2, '0')}:${String(totalMinutes % 60).padStart(2, '0')}`;
  return { date, time };
}

/**
 * Default departure time string (HH:MM) rounded up to the next 15-minute slot in Asia/Bishkek.
 * @param {number} [minAhead=15]
 * @returns {string}
 */
export function defaultBishkekTimeStr(minAhead = 15) {
  return defaultBishkekDeparture(minAhead).time;
}

/**
 * Whole calendar day difference between target YYYY-MM-DD and base YYYY-MM-DD in Asia/Bishkek.
 * @param {string | null | undefined} targetDateStr
 * @param {string} [baseDateStr]
 * @returns {number | null}
 */
export function diffBishkekDays(targetDateStr, baseDateStr = localDateStr()) {
  const tMatch = ISO_DATE_RE.exec(String(targetDateStr || '').trim());
  const bMatch = ISO_DATE_RE.exec(String(baseDateStr || '').trim());
  if (!tMatch || !bMatch) return null;
  const targetUtc = Date.UTC(Number(tMatch[1]), Number(tMatch[2]) - 1, Number(tMatch[3]));
  const baseUtc = Date.UTC(Number(bMatch[1]), Number(bMatch[2]) - 1, Number(bMatch[3]));
  return Math.round((targetUtc - baseUtc) / 86400000);
}

/**
 * Human-friendly short trip date in Asia/Bishkek ("Сегодня", "Завтра", or "2 янв").
 * @param {string | null | undefined} dateStr
 * @param {string} [locale='ru-RU']
 * @param {((key: string) => string) | null} [t=null]
 * @returns {string}
 */
export function formatTripDateShort(dateStr, locale = 'ru-RU', t = null) {
  const raw = String(dateStr || '').trim();
  if (!raw || raw === 'Сегодня') {
    return t ? t('common.today') : 'Сегодня';
  }
  const diff = diffBishkekDays(raw);
  if (diff === 0) return t ? t('common.today') : 'Сегодня';
  if (diff === 1) return t ? t('common.tomorrow') : 'Завтра';
  const formatted = formatBishkekDate(raw, locale, { day: 'numeric', month: 'short' });
  return formatted.replace(/\.$/, '');
}
