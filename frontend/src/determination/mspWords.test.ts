/**
 * The Medicare Savings Program pages have words, in both languages, for every reason code an MSP
 * decision can give and every group it can place a month in (#48). The steps of its rules still
 * fall back to the API's English, marked as English, until they have words of their own.
 */
import { describe, expect, it } from 'vitest';

import en from '../i18n/locales/en.json';
import es from '../i18n/locales/es.json';
import { MSP_GROUPS, MSP_REASONS } from '../lib/mspApplications';

describe.each(Object.entries({ en, es }))('%s words of the MSP pages', (_, locale) => {
  it('has every reason code', () => {
    const reasons: Record<string, string> = locale.explain.reasons;
    expect(MSP_REASONS.filter((code) => !reasons[code])).toEqual([]);
  });

  it('has every group', () => {
    const groups: Record<string, string> = locale.msp.groups;
    expect(MSP_GROUPS.filter((group) => !groups[group])).toEqual([]);
  });
});
