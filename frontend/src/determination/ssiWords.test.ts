/**
 * The pages of the programs counted by the SSI method have words, in both languages, for every
 * reason code their decisions can give and every group a decision can grant (#48), and for every
 * step, value, choice and figure their rules can show (#254). The API harvests those from the
 * golden cases of msp.application, abd.ead_application and ltss.application into
 * `ssiRuleTokens.json` (regenerate with `make snap-words`; a backend test keeps it current).
 */
import { describe, expect, it } from 'vitest';

import en from '../i18n/locales/en.json';
import es from '../i18n/locales/es.json';
import { MSP_GROUPS, REASONS, SSI_KINDS } from '../lib/ssiApplications';
import { missingWords } from '../test/ruleWords';
import tokens from './ssiRuleTokens.json';

describe.each(Object.entries({ en, es }))('%s words of the SSI-method pages', (lang, locale) => {
  it('has words for every token the rules show', () => {
    const missing = missingWords(tokens, locale);
    expect(missing, `missing ${lang} words:\n${missing.join('\n')}`).toEqual([]);
  });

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
