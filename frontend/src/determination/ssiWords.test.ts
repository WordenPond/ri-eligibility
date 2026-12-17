/**
 * The pages of the programs counted by the SSI method have words, in both languages, for every
 * reason code their decisions can give and every group a decision can grant (#48). The steps of
 * their rules still fall back to the API's English, marked as English, until they have words of
 * their own (#254).
 */
import { describe, expect, it } from 'vitest';

import en from '../i18n/locales/en.json';
import es from '../i18n/locales/es.json';
import { MSP_GROUPS, REASONS, SSI_KINDS } from '../lib/ssiApplications';

describe.each(Object.entries({ en, es }))('%s words of the SSI-method pages', (_, locale) => {
  it.each(SSI_KINDS)('has every reason code of %s', (kind) => {
    const reasons: Record<string, string> = locale.explain.reasons;
    expect(REASONS[kind].filter((code) => !reasons[code])).toEqual([]);
  });

  it('has every group', () => {
    const groups: Record<string, string> = locale.ssi.groups;
    expect([...MSP_GROUPS, 'ead'].filter((group) => !groups[group])).toEqual([]);
  });

  it.each(SSI_KINDS)('has the words of each page of %s', (kind) => {
    const own = (locale as unknown as Record<string, Record<string, Record<string, unknown>>>)[
      kind
    ];
    for (const page of ['list', 'decide', 'result', 'apply'])
      expect(own?.[page]?.title, `${kind}.${page}.title`).toBeTruthy();
  });
});
