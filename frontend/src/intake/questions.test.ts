import { describe, expect, it } from 'vitest';

import { AGES, twoPeople } from '../test/intake';
import type { Answers, Draft, Rows } from './draft';
import { ageOn, householdQuestions, personQuestions } from './questions';

const ON = '2026-11-04';
const born = (age: number) => `${2026 - age}-01-01`;

/** One person of this age, living alone. */
function alone(age: number, more: Partial<Draft> = {}, answers: Answers = {}): Draft {
  const [first] = twoPeople().people as [Rows['people']];
  return {
    ...twoPeople(),
    application_date: ON,
    people: [{ ...first, birth_date: born(age) }],
    about: { p1: answers },
    ...more,
  };
}
/** What the rules need. The voluntary questions are in one.test.ts. */
const about = (draft: Draft, ages: typeof AGES | null = AGES) =>
  personQuestions(draft, 'p1', ages)
    .filter((q) => !q.voluntary)
    .map((q) => q.name);
const ofHousehold = (draft: Draft, ages: typeof AGES | null = AGES) =>
  householdQuestions(draft, ages).map((q) => q.name);
const paid = (
  type: Rows['income']['type'],
  frequency: Rows['income']['frequency'] = 'weekly',
): Rows['income'] => ({
  id: 'r1',
  person: 'p1',
  type,
  amount: '100',
  frequency,
  hours_per_week: '',
  for_person: '',
  business_expenses: '',
});
const TIME_LIMIT = [
  'unpaid_hours',
  'program_hours',
  'workfare',
  'unfit',
  'pregnant',
  'cares_for_incapacitated',
  'unemployment_claim',
  'other_exemption',
  'indian',
];
const STUDENT = ['level', 'work_study', 'on_the_job_training', 'training_program_placement'];
const COLLEGE = { enrollment: 'half_time', level: 'post_secondary' };

it('counts a birthday from the day itself', () => {
  expect(ageOn('2000-11-04', ON)).toBe(26);
  expect(ageOn('2000-11-05', ON)).toBe(25);
});

describe('each person', () => {
  it.each([
    [7, ['ssn_status']],
    [17, ['ssn_status']],
    [18, ['ssn_status', 'enrollment', ...TIME_LIMIT]],
    [64, ['ssn_status', 'enrollment', ...TIME_LIMIT]],
    [65, ['ssn_status']],
  ])('at %i is asked only what can matter', (age, expected) => {
    expect(about(alone(age))).toEqual(expected);
  });

  it('is asked about school when young and earning', () => {
    expect(about(alone(16, { income: [paid('wages')] }))).toEqual(['ssn_status', 'enrollment']);
    expect(about(alone(16, { income: [paid('social_security')] }))).toEqual(['ssn_status']);
  });

  it('is asked what can let a student take part only in higher education, at that age', () => {
    expect(about(alone(30, {}, COLLEGE))).toEqual(expect.arrayContaining(STUDENT));
    for (const answers of [
      { enrollment: 'less_than_half_time', level: 'post_secondary' },
      { enrollment: 'full_time', level: 'secondary' },
    ]) {
      expect(about(alone(30, {}, answers))).toContain('level');
      expect(about(alone(30, {}, answers))).not.toContain('work_study');
    }
    for (const enrollment of ['not_enrolled', 'unknown']) {
      expect(about(alone(30, {}, { enrollment }))).not.toContain('level');
    }
    expect(about(alone(50, {}, COLLEGE))).not.toContain('work_study');
  });

  it('is asked for the hours of paid work unless the pay shows them', () => {
    const asked = (income: Rows['income'][]) => about(alone(30, { income }));
    expect(asked([paid('wages')])).toContain('weekly_hours');
    expect(asked([paid('wages', 'hourly'), paid('self_employment')])).toContain('weekly_hours');
    expect(asked([paid('wages', 'hourly')])).not.toContain('weekly_hours');
    expect(asked([paid('pension')])).not.toContain('weekly_hours');
  });

  it('is not asked about unemployment benefits that are among the income', () => {
    expect(about(alone(30, { income: [paid('unemployment')] }))).not.toContain(
      'unemployment_claim',
    );
  });

  it('is asked about RI Works and its work rules only with a grant', () => {
    const grant = { income: [paid('tanf')] };
    expect(about(alone(30, grant))).toContain('receives_ri_works');
    expect(about(alone(30, { household: { ri_works: 'yes' } }))).toContain('receives_ri_works');
    expect(about(alone(30, grant))).not.toContain('complying_with_ri_works');
    expect(about(alone(30, grant, { receives_ri_works: 'yes' }))).toContain(
      'complying_with_ri_works',
    );
  });

  it('has no time limit while sharing a home and meals with a child under 14', () => {
    const asked = (age: number, meals = 'yes') => {
      const draft = { ...twoPeople(), application_date: ON };
      const [adult, child] = draft.people as [Rows['people'], Rows['people']];
      draft.people = [
        { ...adult, birth_date: born(55) },
        { ...child, birth_date: born(age) },
      ];
      draft.purchase_and_prepare_together = {
        everyone: meals as 'yes' | 'no',
        groups: { p1: '1', p2: '2' },
      };
      return about(draft);
    };
    expect(asked(13)).toEqual(['ssn_status']);
    expect(asked(14)).toContain('pregnant');
    expect(asked(13, 'no')).toContain('pregnant');
  });

  it('is asked about child care only with a child of their own whose care can matter', () => {
    const asked = (age: number, kind: Rows['relationships']['kind'] = 'parent') => {
      const draft = { ...twoPeople(), application_date: ON, about: { p1: COLLEGE } };
      const [adult, child] = draft.people as [Rows['people'], Rows['people']];
      draft.people = [adult, { ...child, birth_date: born(age) }];
      draft.relationships = [{ id: 'r1', kind, a: 'p1', b: 'p2' }];
      return about(draft).includes('adequate_child_care');
    };
    expect([5, 6, 11, 12].map((age) => asked(age))).toEqual([false, true, true, false]);
    expect(asked(8, 'parental_control')).toBe(true);
    expect(asked(8, 'spouse')).toBe(false);
  });

  it('is asked everything while the ages are unknown', () => {
    expect(about(alone(7), null)).toEqual(['ssn_status', 'enrollment', ...TIME_LIMIT]);
  });
});

describe('the household', () => {
  const ALWAYS = ['living_arrangement', 'ri_works', 'farmworker'];
  const bill = (type: Rows['expenses']['type']) => ({
    id: `r-${type}`,
    type,
    amount: '50',
    frequency: 'monthly' as const,
    paid_by: 'p1',
  });

  it('is asked for an address only in a home of its own', () => {
    const household = (living_arrangement: string) => ({ household: { living_arrangement } });
    expect(ofHousehold(alone(30))).toEqual(ALWAYS);
    expect(ofHousehold(alone(30, household('homeless')))).not.toContain('line1');
    expect(ofHousehold(alone(30, household('private_residence')))).toContain('line1');
  });

  it('is asked about heat only with an electric bill and no heating bill', () => {
    const asked = (...types: Rows['expenses']['type'][]) =>
      ofHousehold(alone(30, { expenses: types.map(bill) })).includes('heating_or_cooling_billed');
    expect(asked('electric')).toBe(true);
    expect(asked('electric', 'heating_cooling')).toBe(false);
    expect(asked('rent')).toBe(false);
  });

  it('is asked about energy assistance when someone is disabled or turns 60 that month', () => {
    const asked = (draft: Draft, ages: typeof AGES | null = AGES) =>
      ofHousehold(draft, ages).includes('energy_assistance_received');
    const person = (patch: Partial<Rows['people']>) => {
      const draft = alone(30);
      draft.people = draft.people.map((p) => ({ ...p, ...patch }));
      return draft;
    };
    expect(asked(person({}))).toBe(false);
    expect(asked(person({ disabled: 'yes' }))).toBe(true);
    expect(asked(person({ birth_date: '1966-11-30' }))).toBe(true);
    expect(asked(person({ birth_date: '1966-12-01' }))).toBe(false);
    expect(asked(person({}), null)).toBe(true);
  });

  it('is not asked whether there is a grant that is among the income', () => {
    expect(ofHousehold(alone(30, { income: [paid('tanf')] }))).not.toContain('ri_works');
  });
});
