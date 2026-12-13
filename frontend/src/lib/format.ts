/** How amounts and dates are written: US dollars in every language, dates in the page's own. */

/** Whole dollars without cents, and anything else with both digits: $668, $1,250.50. */
export function money(amount: string | number): string {
  const value = Number(amount);
  return new Intl.NumberFormat('en-US', {
    style: 'currency',
    currency: 'USD',
    minimumFractionDigits: Number.isInteger(value) ? 0 : 2,
    maximumFractionDigits: 2,
  }).format(value);
}

/** A calendar date, YYYY-MM-DD: the same day wherever the browser is. */
export const longDate = (iso: string, language: string): string =>
  new Intl.DateTimeFormat(language, { dateStyle: 'long', timeZone: 'UTC' }).format(new Date(iso));

export const monthOf = (iso: string, language: string): string =>
  new Intl.DateTimeFormat(language, { month: 'long', year: 'numeric', timeZone: 'UTC' }).format(
    new Date(iso),
  );

/** A moment, in Rhode Island time. */
export const moment = (iso: string, language: string): string =>
  new Intl.DateTimeFormat(language, {
    dateStyle: 'long',
    timeStyle: 'short',
    timeZone: 'America/New_York',
  }).format(new Date(iso));
