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
 * Default departure time string (HH:MM) rounded up to the next 15-minute slot in Asia/Bishkek.
 * @param {number} [minAhead=15]
 * @returns {string}
 */
export function defaultBishkekTimeStr(minAhead = 15) {
  const now = new Date();
  const safeAhead = Number.isFinite(minAhead) ? Math.max(0, Math.round(minAhead)) : 15;
  const shifted = new Date(now.getTime() + safeAhead * 60000);
  const parts = new Intl.DateTimeFormat('en-GB', {
    timeZone: BISHKEK_TZ,
    hour: '2-digit',
    minute: '2-digit',
    hourCycle: 'h23',
  }).formatToParts(shifted);
  const hour = Number(parts.find((p) => p.type === 'hour')?.value ?? 8);
  const minute = Number(parts.find((p) => p.type === 'minute')?.value ?? 0);
  const totalMinutes = (hour * 60 + Math.ceil(minute / 15) * 15) % (24 * 60);
  const hh = String(Math.floor(totalMinutes / 60)).padStart(2, '0');
  const mm = String(totalMinutes % 60).padStart(2, '0');
  return `${hh}:${mm}`;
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
