import { describe, expect, it } from 'vitest';

import { twoPeople } from '../test/intake';
import { addRow, groupsOf, parseMoney, removeRow, today, toRequest, type Draft } from './draft';

describe('parseMoney', () => {
  it.each([
    ['1250.50', '1250.50'],
    [' $1,250.5 ', '1250.5'],
    ['0', '0'],
    ['9999999999.99', '9999999999.99'],
  ])('reads %j as %j without going through a float', (text, expected) => {
    expect(parseMoney(text)).toBe(expected);
  });

  it.each(['', '-5', '1250,50', '1.250,50', '1,25', '12.345', 'abc', '1e3', '10000000000'])(
    'refuses %j',
    (text) => {
      expect(parseMoney(text)).toBeNull();
    },
  );
});

it('today is the local calendar date, zero-padded', () => {
  expect(today(new Date(2026, 0, 5, 23, 59))).toBe('2026-01-05');
});

describe('people', () => {
  it('never reuses the ref of a removed person', () => {
    const [added, id] = addRow(removeRow(twoPeople(), 'people', 'p2'), 'people');
    expect(id).toBe('p3');
    expect(added.people.map((p) => p.id)).toEqual(['p1', 'p3']);
  });

  it('removing a person removes every entry about them and asks the shared questions again', () => {
    const draft: Draft = {
      ...twoPeople(),
      relationships: [{ id: 'r1', kind: 'parent', a: 'p1', b: 'p2' }],
      income: [
        {
          id: 'r2',
          person: 'p1',
          type: 'wages',
          amount: '1',
          frequency: 'weekly',
          hours_per_week: '',
        },
        {
          id: 'r3',
          person: 'p2',
          type: 'ssi',
          amount: '2',
          frequency: 'monthly',
          hours_per_week: '',
        },
      ],
      expenses: [{ id: 'r4', type: 'rent', amount: '3', frequency: 'monthly', paid_by: 'p1' }],
      resources: [{ id: 'r5', type: 'cash', value: '4', owner: 'p1' }],
    };
    const left = removeRow(draft, 'people', 'p1');
    expect(left.people.map((p) => p.id)).toEqual(['p2']);
    expect(left.applicant).toBe('');
    expect(left.relationships).toEqual([]);
    expect(left.income.map((r) => r.id)).toEqual(['r3']);
    expect(left.expenses).toEqual([]);
    expect(left.resources).toEqual([]);
    expect(left.living_together.everyone).toBe('');
    expect(left.purchase_and_prepare_together.everyone).toBe('');
    expect(removeRow(draft, 'people', 'p2').applicant).toBe('p1');
  });
});

describe('groupsOf', () => {
  it('puts everyone in one group, or splits them, keeping people who are alone', () => {
    const draft = twoPeople();
    expect(groupsOf(draft, 'living_together')).toEqual([['p1', 'p2']]);
    draft.living_together = { everyone: 'no', groups: { p1: '2', p2: '1' } };
    expect(groupsOf(draft, 'living_together')).toEqual([['p2'], ['p1']]);
  });
});

it('toRequest sends the weekly hours only with hourly pay', () => {
  const pay = { id: 'r1', person: 'p1', type: 'wages', amount: '18.50' } as const;
  const sent = (frequency: 'hourly' | 'weekly') =>
    toRequest({ ...twoPeople(), income: [{ ...pay, frequency, hours_per_week: ' 22.5 ' }] }).income;
  const { id, ...rest } = pay;
  expect(id).toBe('r1');
  expect(sent('hourly')).toEqual([{ ...rest, frequency: 'hourly', hours_per_week: '22.5' }]);
  expect(sent('weekly')).toEqual([{ ...rest, frequency: 'weekly' }]);
});

it('toRequest trims names and sends yes/no as a boolean', () => {
  const draft = twoPeople();
  const [ana, luis] = draft.people as [Draft['people'][0], Draft['people'][0]];
  draft.people = [{ ...ana, given_name: '  Ana ', disabled: 'yes' }, luis];
  expect(toRequest(draft).people[0]).toEqual({
    ref: 'p1',
    given_name: 'Ana',
    family_name: 'Prueba',
    birth_date: '1990-01-02',
    citizenship_status: 'us_citizen',
    disabled: true,
  });
});
