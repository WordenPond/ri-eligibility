/**
 * The SNAP decision page has words, in both languages, for everything the rules can show (#135).
 *
 * The API harvests every token the rules can put on a decision page — step labels, value names and
 * facts, choices, policy figures and reason codes — into `snapRuleTokens.json` (regenerate with
 * `make snap-words`; a backend test keeps it current with the rules). The page looks each up under
 * `explain` in the locale files; a missing one is a silent fallback to the API's English. This
 * test fails when any token has no words in English or Spanish.
 */
import { describe, expect, it } from 'vitest';

import en from '../i18n/locales/en.json';
import es from '../i18n/locales/es.json';
import { missingWords } from '../test/ruleWords';
import tokens from './snapRuleTokens.json';

// Value names the rules derive but the page never shows under their own name: a step that asks one
// yes/no question shows its answer as "answer", and a value shown at a lower step is not repeated
// at its parent (frontend explain.ts). Confirmed by rendering the determination pages. The "no
// stale exceptions" test below keeps this list honest.
const RELABELLED_OR_UNSHOWN = new Set<string>([
  'adults_elderly_or_disabled',
  'all_receive_assistance',
  'certification_period_over',
  'dependent_under_6',
  'eligible_residence',
  'exempting_status_or_group',
  'extension_month',
  'full_time_single_parent',
  'household_member_under_14',
  'meets_work_requirement',
  'no_adequate_child_care',
  'normal_processing',
  'not_a_boarder_alone',
  'not_a_student',
  'not_felony_not_in_compliance',
  'not_fleeing_felon',
  'not_intentional_program_violation',
  'not_work_requirement',
  'number_or_good_reason',
  'outside_abawd_ages',
  'status_can_qualify',
  'status_given',
  'verified',
  'works_20_hours',
]);

const LOCALES = { en, es } as const;

describe('SNAP rule words', () => {
  it.each(Object.entries(LOCALES))(
    'has %s words for every token the rules show',
    (lang, locale) => {
      const missing = missingWords(tokens, locale, RELABELLED_OR_UNSHOWN);
      expect(missing, `missing ${lang} words:\n${missing.join('\n')}`).toEqual([]);
    },
  );

  it('keeps no exception the rules no longer produce', () => {
    const names = new Set(tokens.names);
    const stale = [...RELABELLED_OR_UNSHOWN].filter((name) => !names.has(name));
    expect(stale, `stale exceptions:\n${stale.join('\n')}`).toEqual([]);
  });
});
