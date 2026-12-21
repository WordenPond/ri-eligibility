import { describe, expect, it } from 'vitest';

import { AGES, twoPeople } from '../test/intake';
import { emptyDraft, today, type Draft, type Rows } from './draft';
import { fromIssue, validateAll, validateStep } from './errors';

const summary = (errors: ReturnType<typeof validateAll>) => errors.map((e) => [e.id, e.code]);
const relate = (...rows: Omit<Rows['relationships'], 'id'>[]): Draft => ({
  ...twoPeople(),
  relationships: rows.map((r, i) => ({ id: `r${i + 1}`, ...r })),
});

describe('validation', () => {
  it('accepts a complete household', () => {
    expect(validateAll(twoPeople(), AGES)).toEqual([]);
  });

  it('asks for every unanswered question about a person', () => {
    const draft = { ...emptyDraft(), application_date: '', applicant: '' };
    expect(summary(validateStep(draft, 'people', AGES))).toEqual([
      ['application_date', 'date'],
      ['people-p1-given_name', 'required'],
      ['people-p1-family_name', 'required'],
      ['people-p1-birth_date', 'date'],
      ['people-p1-citizenship_status', 'required'],
      ['people-p1-disabled', 'required'],
      ['applicant', 'required'],
    ]);
  });

  it('refuses future dates and impossible years, and accepts today', () => {
    expect(validateStep({ ...twoPeople(), application_date: today() }, 'people', AGES)).toEqual([]);
    const codes = (application_date: string) =>
      summary(validateStep({ ...twoPeople(), application_date }, 'people', AGES));
    expect(codes('2999-01-01')).toEqual([['application_date', 'futureDate']]);
    expect(codes('0199-01-01')).toEqual([['application_date', 'year']]);
  });

  it('checks the kind of relationship before the people in it', () => {
    expect(
      summary(validateStep(relate({ kind: '', a: '', b: '' }), 'relationships', AGES)),
    ).toEqual([['relationships-r1-kind', 'required']]);
    expect(
      summary(validateStep(relate({ kind: 'parent', a: '', b: '' }), 'relationships', AGES)),
    ).toEqual([
      ['relationships-r1-a', 'required'],
      ['relationships-r1-b', 'required'],
    ]);
  });

  it('refuses a relationship with oneself, and a second one for the same two people', () => {
    const errors = validateStep(
      relate(
        { kind: 'parent', a: 'p1', b: 'p1' },
        { kind: 'parent', a: 'p1', b: 'p2' },
        { kind: 'parent', a: 'p2', b: 'p1' },
      ),
      'relationships',
      AGES,
    );
    expect(summary(errors)).toEqual([
      ['relationships-r1-b', 'samePerson'],
      ['relationships-r3-b', 'duplicatePair'],
    ]);
    expect(errors[1]).toMatchObject({
      label: 'intake.roles.parent.b',
      row: { section: 'relationships', number: 3 },
    });
  });

  it('needs an answer, a group for each person, and more than one group', () => {
    const living = (everyone: '' | 'no', groups: Record<string, string>) =>
      summary(
        validateStep({ ...twoPeople(), living_together: { everyone, groups } }, 'living', AGES),
      );
    expect(living('', {})).toEqual([['living_together', 'required']]);
    expect(living('no', { p1: '1' })).toEqual([['living_together-p2', 'required']]);
    expect(living('no', { p1: '1', p2: '1' })).toEqual([['living_together', 'sameGroup']]);
    expect(living('no', { p1: '1', p2: '2' })).toEqual([]);
  });

  it('checks amounts', () => {
    const draft: Draft = {
      ...twoPeople(),
      resources: [
        {
          id: 'r1',
          type: 'cash',
          value: '12,50',
          owner: 'p1',
          use: '',
          licensed: '',
          owner2: '',
          owed: '',
        },
      ],
    };
    expect(summary(validateAll(draft, AGES))).toEqual([['resources-r1-value', 'amount']]);
  });

  it('asks for the weekly hours of hourly pay, and of no other', () => {
    const check = (frequency: 'hourly' | 'weekly', hours_per_week: string, amount = '18') =>
      validateAll(
        {
          ...twoPeople(),
          income: [
            {
              id: 'r1',
              person: 'p1',
              type: 'wages',
              amount,
              frequency,
              hours_per_week,
              for_person: '',
              business_expenses: '',
            },
          ],
        },
        AGES,
      );
    for (const wrong of ['', '169', '-1', '20,5', 'many']) {
      expect(summary(check('hourly', wrong))).toEqual([['income-r1-hours_per_week', 'hours']]);
      expect(check('weekly', wrong)).toEqual([]);
    }
    for (const right of ['0', '22.5', ' 168 ']) expect(check('hourly', right)).toEqual([]);
    expect(check('hourly', '20', '')[0]?.label).toBe('intake.fields.income.hourly_rate');
    expect(check('weekly', '', '')[0]?.label).toBe('intake.fields.income.amount');
  });

  it('asks whom a foster care payment is for, someone other than who gets it', () => {
    const check = (type: 'foster_care' | 'wages', for_person: string) =>
      summary(
        validateAll(
          {
            ...twoPeople(),
            income: [
              {
                id: 'r1',
                person: 'p1',
                type,
                amount: '900',
                frequency: 'monthly',
                hours_per_week: '',
                for_person,
                business_expenses: '',
              },
            ],
          },
          AGES,
        ),
      );
    expect(check('foster_care', '')).toEqual([['income-r1-for_person', 'required']]);
    expect(check('foster_care', 'p1')).toEqual([['income-r1-for_person', 'samePerson']]);
    expect(check('foster_care', 'p2')).toEqual([]);
    expect(check('wages', '')).toEqual([]);
  });
});

describe('fromIssue', () => {
  const draft = relate({ kind: 'parental_control', a: 'p1', b: 'p2' });
  const at = (...loc: (string | number)[]) =>
    fromIssue(draft, { type: 'x', loc, msg: 'Nope' }, AGES);

  it('finds the field by section, row and name', () => {
    expect(at('body', 'people', 1, 'birth_date')).toEqual({
      code: 'server',
      detail: 'Nope',
      step: 'people',
      id: 'people-p2-birth_date',
      label: 'intake.fields.people.birth_date',
      row: { section: 'people', number: 2 },
    });
    expect(at('body', 'relationships', 0, 'a')).toMatchObject({
      id: 'relationships-r1-a',
      label: 'intake.roles.parental_control.a',
    });
    expect(at('body', 'applicant')).toMatchObject({ step: 'people', id: 'applicant' });
    expect(at('body', 'living_together', 0)).toMatchObject({
      step: 'living',
      id: 'living_together',
    });
  });

  it('falls back to the row, then to no field at all', () => {
    expect(at('body', 'people', 0)).toMatchObject({ id: 'people-p1-given_name' });
    expect(at('body', 'people', 0, 'ref')).toMatchObject({ id: 'people-p1-given_name' });
    for (const loc of [['body'], ['body', 'people', 9, 'ref'], ['body', 'income']]) {
      expect(at(...loc)).toMatchObject({ step: null, id: null, label: null, detail: 'Nope' });
    }
  });
});

describe('the questions of version 2', () => {
  const draft = { ...twoPeople(), household: { living_arrangement: 'private_residence' } };
  const at = (...loc: (string | number)[]) => fromIssue(draft, { type: 'x', loc, msg: 'No' }, AGES);

  it('checks the address and the hours', () => {
    const wrong = { living_arrangement: 'private_residence', state: 'R1', zip5: '2903' };
    expect(summary(validateStep({ ...draft, household: wrong }, 'household', AGES))).toEqual([
      ['household-line1', 'required'],
      ['household-city', 'required'],
      ['household-state', 'state'],
      ['household-zip5', 'zip'],
      ['household-ri_works', 'required'],
      ['household-farmworker', 'required'],
    ]);
    const alone = { ...twoPeople(), people: twoPeople().people.slice(0, 1), about: {} };
    const hours = (unpaid_hours: string) =>
      summary(validateStep({ ...alone, about: { p1: { unpaid_hours } } }, 'about', AGES));
    expect(hours('169')).toContainEqual(['about-p1-unpaid_hours', 'hours']);
    expect(hours('')).not.toContainEqual(['about-p1-unpaid_hours', 'required']);
  });

  it('ties a refusal of the API to its question', () => {
    expect(at('body', 'household', 'home', 'address')).toMatchObject({
      step: 'household',
      id: 'household-line1',
    });
    expect(at('body', 'household', 'home', 'address', 'zip5')).toMatchObject({
      id: 'household-zip5',
    });
    expect(at('body', 'people', 1, 'ssn_status')).toMatchObject({
      step: 'about',
      id: 'about-p2-ssn_status',
      row: { section: 'people', number: 2 },
    });
    expect(at('body', 'household', 'elsewhere')).toMatchObject({ step: null });
  });
});
