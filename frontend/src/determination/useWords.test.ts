import { act, renderHook } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import i18n from '../i18n';
import type { Outcome, Role, Value } from '../lib/determinations';
import { ANA, LUIS, input } from '../test/decisions';
import type { Status } from './explain';
import { slug, useWords } from './useWords';

const PEOPLE = [
  { id: ANA, given_name: 'Ana', family_name: 'Prueba' },
  { id: LUIS, given_name: 'Luis', family_name: 'Prueba' },
];
const DISQUALIFIED = 'Disqualified for an intentional program violation';
const words = (people = PEOPLE) => renderHook(() => useWords(people)).result.current;

afterEach(() => act(() => i18n.changeLanguage('en')));

describe('values in words', () => {
  it.each<[string, Value, string]>([
    ['anything', null, 'None'],
    ['disqualifications', [], 'None'],
    ['expedited', true, 'Yes'],
    ['age', 36, '36'],
    ['household_member_ages', [9, 15], '9, 15'],
    ['net_income', '1182.50', '$1,182.50'],
    ['weekly_work_hours', '12.5', '12.5'],
    ['certification_end', '2027-10-31', 'October 31, 2027'],
    ['interim_report_month', '2027-04-01', 'April 2027'],
    ['time_limit_period', '2026-09-01 to 2029-08-31', 'September 1, 2026 to August 31, 2029'],
    ['immigration_status', 'lpr', 'Lawful permanent resident'],
    ['ineligible_members', { [LUIS]: ['SNAP-DISQ-IPV'] }, `Luis Prueba: ${DISQUALIFIED}`],
    ['member_roles', { [ANA]: 'member' }, 'Ana Prueba: Takes part'],
    ['owner', ANA, 'Ana Prueba'],
    ['arrangement', 'roomer', 'A roomer, who pays for a room only'],
    ['relationship', 'child_in_care', 'Child in the care of another adult'],
    ['something', 'a_later_choice', 'a later choice'],
    ['reasons', ['MSP-INCOME-OVER'], 'Countable income is over the limit'],
    ['something', {}, 'None'],
  ])('%s: %j', (name, value, shown) => {
    expect(words().value(value, name)).toBe(shown);
  });

  it('reads a record out in a fixed order, with its kind in the words of the form', () => {
    const income = { amount: '1800', frequency: 'monthly', type: 'wages', person: ANA };
    expect(words().value(income, 'income')).toBe(
      'Ana Prueba; Wages or salary; $1,800; Every month',
    );
    const counted = { kind: 'wages', monthly_amount: '1800' };
    expect(words().value(counted, 'income')).toBe('Wages or salary; Each month: $1,800');
    const share = { people: 3, share: '0.5', later_field: null };
    expect(words().value(share, 'divided_among')).toBe('People who share it: 3; Their share: 50%');
  });

  it('shows only what there is to deduct', () => {
    const expenses = { rent_or_mortgage: '900', medical: '0', telephone: false, homeless: true };
    expect(words().value(expenses, 'expenses')).toBe(
      'Rent or mortgage, with taxes and insurance: $900; Homeless: Yes',
    );
    expect(words().value({ medical: '0' }, 'deductible_expenses')).toBe('None');
  });

  it('names the people inside a note about income', () => {
    expect(words().value([`${ANA} wages 2500.00: counted`], 'income_explained')).toBe(
      'Ana Prueba wages 2500.00: counted',
    );
  });

  it('shows a share of the poverty guideline as one, and months as months', () => {
    expect(words().value('91.23', 'percent_fpl')).toBe('91.23%');
    expect(words().value(['2027-05-01', '2027-06-01'], 'community_engagement_months')).toBe(
      'May 2027, June 2027',
    );
  });

  it('words the same code by what it answers', () => {
    expect(words().value('change', 'community_engagement_assessment')).toBe(
      'On joining the adult group during a period',
    );
    expect(words().value('none', 'reasonable_explanation')).toBe('None given');
    expect(words().value('expansion_adult', 'coverage_group')).toBe('Medicaid for adults 19 to 64');
  });

  it('names the person in a note about the household', () => {
    const note = `${ANA}: in no household, as a resident of an institution`;
    expect(words().value([note], 'household_notes')).toBe(
      'Ana Prueba: in no household, because they live in an institution',
    );
  });

  it('tells apart two people with the same name', () => {
    const twins = PEOPLE.map((p) => ({ ...p, given_name: 'Ana' }));
    expect(words(twins).person(LUIS)).toBe('Ana Prueba (Person 2)');
  });
});

describe('names and facts', () => {
  it('falls back to the name the rules use', () => {
    expect(words().field('net_income')).toBe('Net monthly income, after deductions');
    expect(words().field('work_study')).toMatch(/work-study/); // has its words as an open fact
    expect(words().field('a_later_name')).toBe('a later name');
    expect(words().fact('a_later_fact')).toBe('a later fact');
  });

  it('words one of a numbered list by its number and kind', async () => {
    expect(words().field('income_2_wages')).toBe('Income 2: Wages or salary');
    expect(words().field('income_1_monthly')).toBe('Income 1, for a month');
    expect(words().field('spouse_income_1_pension')).toBe("Spouse's income 1: Pension");
    expect(words().field('transfer_3_uncompensated')).toBe('Value of what was given away (3)');
    expect(words().field('works_20_hours')).toBe('works 20 hours'); // not a numbered list
    await act(() => i18n.changeLanguage('es'));
    expect(words().field('income_2_social_security')).toBe(
      'Ingreso 2: Seguro Social (jubilación, sobrevivientes o discapacidad)',
    );
  });

  it('makes a key of any text', () => {
    expect(slug('Under 18, or 50 or older (7 CFR)')).toBe('under_18_or_50_or_older_7_cfr');
  });
});

describe('how far a value is verified', () => {
  const standing = (verification: string | null, verify = false) =>
    words().standing(input('income', '1', { verification, verify }));

  it('says when proof is missing, and when the rule does without it', () => {
    expect(standing('unverified', true)).toBe(' (not verified)');
    expect(standing('unverified')).toBe(' (not verified; no proof needed here)');
    expect(standing('verified')).toBe(' (verified)');
    expect(standing(null)).toBe('');
  });
});

describe('the detail of a step', () => {
  const names = [
    { name: 'ssn', person: ANA },
    { name: 'countable_resources', person: null },
  ];

  it('compares money as money and counts as counts', () => {
    const sides = { kind: 'comparison', left: '9000', sign: '>', right: '2345' } as const;
    expect(words().detail({ ...sides, as: 'money' })).toBe('$9,000 > $2,345');
    expect(words().detail({ ...sides, as: 'number' })).toBe('9000 > 2345');
    const days = { ...sides, left: '2027-08-01', right: '2027-07-05', as: 'date' } as const;
    expect(words().detail(days)).toBe('August 1, 2027 > July 5, 2027');
  });

  it('lists what is missing in the words of the open questions', () => {
    expect(words().detail({ kind: 'missing', names })).toBe(
      'missing: A Social Security number, or an application for one (Ana Prueba); Resources that count',
    );
  });

  it('puts remarks in words, and passes on new ones', () => {
    const note = (text: string) => words().detail({ kind: 'note', text });
    expect(note('rests on facts still missing')).toBe('rests on answers that are missing');
    expect(note('a later remark')).toBe('a later remark');
  });
});

// Their keys are put together from what the API sends, so a typo would show up only on the page.
it.each<[string, string[]]>([
  ['result.outcome', ['pass', 'fail', 'unknown', 'pending_verification'] satisfies Outcome[]],
  ['result.roles', ['member', 'excluded_full', 'excluded_prorate', 'nonmember'] satisfies Role[]],
  ['result.roles', ['counted', 'apart']],
  ['explain.choices', ['member', 'excluded_full', 'excluded_prorate', 'nonmember']],
  ['explain.status', ['pass', 'fail', 'unknown', 'pending_verification'] satisfies Status[]],
  ['explain.status', ['established', 'beside', 'left_out', 'counted'] satisfies Status[]],
  ['explain.verification', ['unverified', 'pending', 'verified']],
  ['explain.verification', ['reasonably_compatible', 'discrepant', 'not_required']],
])('%s has words for %j', (group, names) => {
  for (const name of names) expect(i18n.exists(`${group}.${name}`), name).toBe(true);
});

it('speaks Spanish', async () => {
  await i18n.changeLanguage('es');
  const { value, fact, person } = words();
  expect(value('lpr', 'immigration_status')).toBe('Residencia permanente legal');
  expect(value('2026-11-01 to 2027-10-31', 'period')).toBe(
    'Del 1 de noviembre de 2026 al 31 de octubre de 2027',
  );
  expect(fact('birth_date')).toBe('Fecha de nacimiento');
  expect(person(ANA)).toBe('Ana Prueba');
});
