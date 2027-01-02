export const KG_PAYMENT_PRESETS = [
  'MBank',
  'Optima',
  'O!Деньги',
  'Bakai',
  'DemirBank',
  'Элкарт',
  'Наличные',
];

export const CAR_COLOR_PRESETS = [
  { key: 'white', ru: 'Белый', ky: 'Ак', hex: '#f8fafc' },
  { key: 'black', ru: 'Чёрный', ky: 'Кара', hex: '#1f2937' },
  { key: 'silver', ru: 'Серебристый', ky: 'Күмүш', hex: '#cbd5e1' },
  { key: 'gray', ru: 'Серый', ky: 'Боз', hex: '#6b7280' },
  { key: 'blue', ru: 'Синий', ky: 'Көк', hex: '#3b82f6' },
  { key: 'red', ru: 'Красный', ky: 'Кызыл', hex: '#ef4444' },
  { key: 'green', ru: 'Зелёный', ky: 'Жашыл', hex: '#0F6B57' },
  { key: 'yellow', ru: 'Жёлтый', ky: 'Сары', hex: '#f59e0b' },
];

const CAR_COLOR_HEX_MAP = {
  'белый': '#f8fafc', 'белая': '#f8fafc', 'ак': '#f8fafc', 'white': '#f8fafc',
  'чёрный': '#1f2937', 'чёрная': '#1f2937', 'черный': '#1f2937', 'черная': '#1f2937', 'кара': '#1f2937', 'black': '#1f2937',
  'серый': '#6b7280', 'серая': '#6b7280', 'боз': '#6b7280', 'gray': '#6b7280', 'grey': '#6b7280',
  'красный': '#ef4444', 'красная': '#ef4444', 'бордовый': '#991b1b', 'бордовая': '#991b1b', 'кызыл': '#ef4444', 'red': '#ef4444',
  'синий': '#3b82f6', 'синяя': '#3b82f6', 'голубой': '#38bdf8', 'голубая': '#38bdf8',
  'темно-синий': '#1e3a8a', 'тёмно-синий': '#1e3a8a', 'тёмно-синяя': '#1e3a8a', 'темно-синяя': '#1e3a8a',
  'көк': '#3b82f6', 'кок': '#3b82f6', 'blue': '#3b82f6',
  'зелёный': '#0F6B57', 'зелёная': '#0F6B57', 'зеленый': '#0F6B57', 'зеленая': '#0F6B57', 'жашыл': '#0F6B57', 'green': '#0F6B57',
  'жёлтый': '#f59e0b', 'жёлтая': '#f59e0b', 'желтый': '#f59e0b', 'желтая': '#f59e0b', 'золотистый': '#d97706', 'сары': '#f59e0b', 'yellow': '#f59e0b',
  'серебристый': '#cbd5e1', 'серебристая': '#cbd5e1', 'күмүш': '#cbd5e1', 'кумуш': '#cbd5e1', 'silver': '#cbd5e1',
  'бежевый': '#d4b896', 'бежевая': '#d4b896', 'beige': '#d4b896',
  'коричневый': '#92400e', 'коричневая': '#92400e', 'күрөң': '#92400e', 'курон': '#92400e', 'brown': '#92400e',
  'оранжевый': '#f97316', 'оранжевая': '#f97316', 'orange': '#f97316',
  'фиолетовый': '#7c3aed', 'фиолетовая': '#7c3aed', 'purple': '#7c3aed',
};

/**
 * Match a RU/KY/EN car color value back to its canonical preset, if any.
 * @param {string | null | undefined} color
 * @returns {{ key: string, ru: string, ky: string, hex: string } | null}
 */
export function findCarColorPreset(color) {
  if (!color || typeof color !== 'string') return null;
  const normalized = color.trim().toLowerCase();
  if (!normalized) return null;
  return CAR_COLOR_PRESETS.find(
    (p) =>
      p.key.toLowerCase() === normalized ||
      p.ru.toLowerCase() === normalized ||
      p.ky.toLowerCase() === normalized,
  ) || null;
}

/**
 * Resolve a RU/KY/EN car color label to a swatch hex color.
 * @param {string | null | undefined} color
 * @returns {string}
 */
export function getCarColorHex(color) {
  if (!color || typeof color !== 'string') return '#9ca3af';
  const normalized = color.trim().toLowerCase();
  return CAR_COLOR_HEX_MAP[normalized] || '#9ca3af';
}
