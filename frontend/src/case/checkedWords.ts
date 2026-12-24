import type { TFunction } from 'i18next';

import type { Check, Checked } from '../lib/medicaidChecks';

/** What asking a source came to, in counts: the API never says what was found. */
export function checkedWords(t: TFunction, check: Check, result: Checked): string {
  const parts = [t('checks.asked', { check: t(`checks.source.${check}`), count: result.asked })];
  if (result.found !== undefined) parts.push(t('checks.found', { count: result.found }));
  if (result.confirmed !== undefined)
    parts.push(t('checks.confirmed', { count: result.confirmed }));
  if (result.without_ssn) parts.push(t('checks.withoutSsn', { count: result.without_ssn }));
  return parts.join(' ');
}
