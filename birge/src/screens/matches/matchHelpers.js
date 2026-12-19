import { defaultSeats, MATCH_PAGE_SIZE, readHasMore } from '../../utils/api/trips';
import { formatBishkekDate, localDateStr } from '../../utils/date';

export const REQUEST_STATUS_RANK = {
  sending: 0,
  pending: 1,
  declined: 2,
  accepted: 3,
};

export const MAX_MATCH_WINDOW = 500;

export const formatChipLabel = (d, t, language) => {
  if (!d) return t('common.no_date');
  const today = localDateStr();
  const tomorrow = localDateStr(1);
  if (d === today) return t('common.today');
  if (d === tomorrow) return t('common.tomorrow');
  const locale = language === 'ky' ? 'ky-KG' : 'ru-RU';
  return formatBishkekDate(d, locale, { day: 'numeric', month: 'short' });
};

export const coordsFromCriteria = (criteria) => (
  criteria?.origin_lat != null
  || criteria?.origin_lng != null
  || criteria?.dest_lat != null
  || criteria?.dest_lng != null
) ? {
  origin_lat: criteria.origin_lat,
  origin_lng: criteria.origin_lng,
  dest_lat: criteria.dest_lat,
  dest_lng: criteria.dest_lng,
} : null;

export const resolveHasNextPage = (rawList, mappedList, offset) => {
  const hasMore = readHasMore(rawList);
  return hasMore !== null
    ? hasMore
    : (mappedList.length >= MATCH_PAGE_SIZE && offset + MATCH_PAGE_SIZE < MAX_MATCH_WINDOW);
};

export const matchPageArgs = (currentUser, searchCriteria, myTripId, offset) => [
  currentUser.id,
  searchCriteria.role,
  searchCriteria.from,
  searchCriteria.to,
  searchCriteria.time,
  searchCriteria.seats || defaultSeats(searchCriteria.role),
  searchCriteria.date || null,
  coordsFromCriteria(searchCriteria),
  myTripId,
  { limit: MATCH_PAGE_SIZE, offset },
];
