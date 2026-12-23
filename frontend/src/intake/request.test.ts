import { describe, expect, it } from 'vitest';

import { AGES, twoPeople } from '../test/intake';
import type { Draft } from './draft';
import { toRequest } from './request';

it('toRequest sends the weekly hours only with hourly pay', () => {
  const pay = { id: 'r1', person: 'p1', type: 'wages', amount: '18.50' } as const;
  const sent = (frequency: 'hourly' | 'weekly') =>
    toRequest(
      {
        ...twoPeople(),
        income: [
          { ...pay, frequency, hours_per_week: ' 22.5 ', for_person: '', business_expenses: '' },
        ],
      },
      AGES,
    ).income;
  const { id, ...rest } = pay;
  expect(id).toBe('r1');
  expect(sent('hourly')).toEqual([{ ...rest, frequency: 'hourly', hours_per_week: '22.5' }]);
  expect(sent('weekly')).toEqual([{ ...rest, frequency: 'weekly' }]);
});

it('toRequest says whom a foster care payment is for, and of no other income', () => {
  const pay = { id: 'r1', person: 'p1', amount: '900', frequency: 'monthly' } as const;
  const sent = (type: 'foster_care' | 'wages') =>
    toRequest(
      {
        ...twoPeople(),
        income: [{ ...pay, type, hours_per_week: '', for_person: 'p2', business_expenses: '' }],
      },
      AGES,
    ).income;
  const { id, ...rest } = pay;
  expect(id).toBe('r1');
  expect(sent('foster_care')).toEqual([{ ...rest, type: 'foster_care', for_person: 'p2' }]);
  expect(sent('wages')).toEqual([{ ...rest, type: 'wages' }]);
});

it('toRequest sends what a resource is used for only when it fits its kind (#183)', () => {
  const row = { id: 'r1', owner: 'p1', value: '9000' } as const;
  const sent = (
    type: 'vehicle' | 'other_real_property',
    use: string,
    licensed: '' | 'yes' | 'no',
  ) => {
    const resource = { ...row, type, use, licensed, owner2: '', owed: '' };
    return toRequest({ ...twoPeople(), resources: [resource] }, AGES).resources;
  };
  expect(sent('vehicle', 'work_travel', 'yes')).toEqual([
    {
      owner: 'p1',
      value: '9000',
      type: 'vehicle',
      use: 'work_travel',
      licensed: true,
    },
  ]);
  expect(sent('vehicle', '', 'no')).toEqual([
    { owner: 'p1', value: '9000', type: 'vehicle', licensed: false },
  ]);
  // The kind changed after the use was chosen: land is never used for work travel, nor licensed.
  expect(sent('other_real_property', 'work_travel', 'yes')).toEqual([
    { owner: 'p1', value: '9000', type: 'other_real_property' },
  ]);
});

it('toRequest trims names and sends yes/no as a boolean', () => {
  const draft = twoPeople();
  const [ana, luis] = draft.people as [Draft['people'][0], Draft['people'][0]];
  draft.people = [{ ...ana, given_name: '  Ana ', disabled: 'yes' }, luis];
  expect(toRequest(draft, AGES).people[0]).toEqual({
    ref: 'p1',
    given_name: 'Ana',
    family_name: 'Prueba',
    birth_date: '1990-01-02',
    citizenship_status: 'us_citizen',
    disabled: true,
  });
});

it('toRequest sends that the household chose not to give a status, never a status', () => {
  const draft = twoPeople();
  const [ana, luis] = draft.people as [Draft['people'][0], Draft['people'][0]];
  draft.people = [{ ...ana, citizenship_status: 'declined' }, luis];
  expect(toRequest(draft, AGES).people.map((p) => p.citizenship_status)).toEqual([
    'declined',
    'us_citizen',
  ]);
});

describe('the answers of version 2', () => {
  const sent = (draft: Partial<Draft>) => toRequest({ ...twoPeople(), ...draft }, AGES);

  it('leaves out what nobody knows, so that it is never a no', () => {
    const request = sent({});
    expect(request.household).toEqual({});
    for (const person of request.people) {
      expect(Object.keys(person).sort()).toEqual([
        'birth_date',
        'citizenship_status',
        'disabled',
        'family_name',
        'given_name',
        'ref',
      ]);
    }
  });

  it('sends the home with its address, and no address for someone without a home', () => {
    const address = {
      line1: ' 100 Synthetic St ',
      line2: '',
      city: 'Providence',
      state: 'ri',
      zip5: '02903',
    };
    const home = (living_arrangement: string) =>
      sent({ household: { living_arrangement, ...address } }).household?.home;
    expect(home('private_residence')).toEqual({
      living_arrangement: 'private_residence',
      address: { line1: '100 Synthetic St', city: 'Providence', state: 'RI', zip5: '02903' },
    });
    expect(home('homeless')).toEqual({ living_arrangement: 'homeless' });
    expect(home('unknown')).toBeUndefined();
  });

  it('sends the race and ethnicity the applicant gave, and nothing when they were not asked', () => {
    const said = (household: Record<string, string>) => sent({ household }).household;
    expect(said({ ethnicity: 'hispanic_or_latino', race: 'asian,white' })).toEqual({
      ethnicity: 'hispanic_or_latino',
      race: ['asian', 'white'],
    });
    expect(said({ ethnicity: 'declined', race: 'declined' })).toEqual({
      ethnicity: 'declined',
      race: ['declined'],
    });
    expect(said({ ethnicity: '', race: '' })).toEqual({});
  });

  it('says for everyone that no RI Works grant covers them when there is none', () => {
    const covered = (ri_works: string, p1 = {}) =>
      sent({ household: { ri_works }, about: { p1 } }).people.map((p) => p.receives_ri_works);
    expect(covered('no')).toEqual([false, false]);
    expect(covered('unknown')).toEqual([undefined, undefined]);
    expect(covered('yes', { receives_ri_works: 'yes' })).toEqual([true, undefined]);
  });

  it('sends that someone has no number, but cannot send that they have one', () => {
    const ssn = (ssn_status: string) => sent({ about: { p1: { ssn_status } } }).people[0];
    expect(ssn('applied')).toMatchObject({ ssn_status: 'applied' });
    expect(ssn('has_number')).not.toHaveProperty('ssn_status');
  });

  it('does not send an answer to a question that is no longer asked', () => {
    const about = {
      p1: { enrollment: 'not_enrolled', level: 'post_secondary', work_study: 'yes', unfit: 'yes' },
    };
    expect(sent({ about }).people[0]?.student).toEqual({ enrollment: 'not_enrolled' });
    expect(sent({ about }).people[0]).not.toHaveProperty('work');
  });
});
