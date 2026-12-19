/**
 * Formats a user's trust rating for UI display.
 * Returns null when the user has no reviews yet or no valid positive rating,
 * so UI components can display an honest "New" label instead of a fake 5.0.
 *
 * @param {number | string | null | undefined} rating
 * @param {number | null | undefined} [reviewsCount]
 * @returns {string | null}
 */
export function formatUserRating(rating, reviewsCount = undefined) {
  if (reviewsCount !== undefined && reviewsCount !== null && Number(reviewsCount) === 0) {
    return null;
  }
  if (rating === null || rating === undefined || rating === '') {
    return null;
  }
  const value = Number(rating);
  if (!Number.isFinite(value) || value <= 0) {
    return null;
  }
  return value.toFixed(1);
}
