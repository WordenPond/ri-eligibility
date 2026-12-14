import { describe, expect, it } from 'vitest';

import type { RequestName } from '../lib/snapAnswers';
import { record } from '../test/answers';
import { ANA, LUIS, uuid } from '../test/decisions';
import { recordFor, takeBackOf } from './records';

const to = (request: RequestName, person_id: string | null, record_id: string | null = null) => ({
  request,
  person_id,
  record_id,
});

describe('the record that a request corrects', () => {
  it('is the one of the same person', () => {
    const luis = record('work-status', { unfit: true }, { person_id: LUIS });
    expect(recordFor(to('work-status', LUIS), {}, [luis])).toBe(luis);
    expect(recordFor(to('work-status', ANA), {}, [luis])).toBeUndefined();
  });

  it('is the only one of its kind for the household', () => {
    const household = record('household', { farmworker: true }, { person_id: null });
    expect(recordFor(to('household', null), {}, [household])).toBe(household);
  });

  it.each(['income', 'expenses', 'resources'] as const)(
    'is never another one than was meant, for %s',
    (kind) => {
      const [first, second] = [record(kind, {}), record(kind, {})];
      expect(recordFor(to(kind, ANA, second.record_id), {}, [first, second])).toBe(second);
      expect(recordFor(to(kind, ANA, uuid(8997)), {}, [first, second])).toBeUndefined();
    },
  );
});

describe('taking back an answer that waits for proof', () => {
  const answers = { unfit: true, weekly_hours: '25' };
  const hours = { request: 'work-status', name: 'weekly_hours', facts: ['weekly_work_hours'] };
  const fact = (name: string, fact_id: string) => ({
    fact: name,
    person: ANA,
    fact_id,
    answer_with: [],
    record_actions: [],
    not_recordable_yet: false,
  });
  const of = (name: string, now: ReturnType<typeof record>) =>
    takeBackOf(fact(name, now.record_id), [now]);

  it('is offered for the answer that waits, if others are proved', () => {
    const now = record('work-status', answers, { proved: ['unfit'] });
    expect(of('weekly_work_hours', now)).toEqual(hours);
  });

  it('is offered too where the decision waits for what is proved beside it', () => {
    expect(of('unfit', record('work-status', answers, { proved: ['unfit'] }))).toEqual(hours);
  });

  it('is first offered for the answer that the decision waits for', () => {
    const both = { ...answers, countable_months: ['2026-09-01'] };
    const now = record('work-status', both, { proved: ['countable_months'] });
    expect(of('unfit', now)?.name).toBe('unfit');
    expect(of('weekly_work_hours', now)).toEqual(hours);
  });

  it('is not offered for a "no", which waits for nothing', () => {
    const now = record('work-status', { unfit: true, pregnant: false }, { proved: ['unfit'] });
    expect(of('unfit', now)).toBeNull();
  });

  it.each([
    ['nothing is proved', {}],
    ['it is verified', { verification: 'verified' }],
    ['another source contradicts it', { verification: 'discrepant', proved: ['unfit'] }],
  ])('is not offered when %s', (_, more) => {
    expect(of('weekly_work_hours', record('work-status', answers, more))).toBeNull();
  });

  it('is not offered for what can only be corrected, or has no request', () => {
    const pay = record('income', { type: 'wages', amount: '5' }, { proved: ['type'] });
    expect(of('monthly_amount', pay)).toBeNull();
    const share = record('resource-ownership', { share: '1' }, { proved: ['share'] });
    expect(of('resource_ownership', share)).toBeNull();
    expect(takeBackOf(fact('unfit', uuid(8996)), [])).toBeNull();
  });
});
