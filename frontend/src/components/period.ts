/** The most days the API counts at once. */
export const MAX_PERIOD_DAYS = 92;

/** Whether the API would count these days: both given, in order, at most ``MAX_PERIOD_DAYS``. */
export function periodOk(since: string, until: string): boolean {
  const day = /^\d{4}-\d{2}-\d{2}$/;
  if (!day.test(since) || !day.test(until)) return false;
  const days = (Date.parse(`${until}T00:00:00Z`) - Date.parse(`${since}T00:00:00Z`)) / 86_400_000;
  return days >= 0 && days < MAX_PERIOD_DAYS;
}
