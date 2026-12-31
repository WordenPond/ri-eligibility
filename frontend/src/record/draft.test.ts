import { describe, expect, it } from 'vitest';

import type { RequestName, SnapRecord } from '../lib/snapAnswers';
import { parseHours, today } from '../intake/draft';
import { ANA, LUIS } from '../test/decisions';
import { record } from '../test/answers';
import { build, matchesOf, toProve, parseShare, UNKNOWN, type Draft } from './draft';

const make = (
  request: RequestName,
  draft: Draft,
  onRecord?: SnapRecord,
  more: { ssn?: string } = {},
) =>
  build({
    request,
    draft: { reported_on: '2026-11-20', proof: 'no', ...draft },
    record: onRecord,
    people: [ANA, LUIS],
    applied: '2026-11-04',
    ...more,
  });
const bodyOf = (made: ReturnType<typeof make>) => {
  if ('problems' in made) throw new Error(JSON.stringify(made.problems));
  return made.body;
};
const problemsOf = (made: ReturnType<typeof make>) =>
  'problems' in made ? made.problems.map((p) => `${p.id} ${p.code}`) : [];
const verified = { verification: 'verified' };

describe('what is sent', () => {
  it('leaves out what nobody answered, and never turns "nobody knows" into a "no"', () => {
    const body = bodyOf(
      make('work-status', {
        unfit: 'no',
        pregnant: UNKNOWN,
        weekly_hours: '25',
        unpaid_hours: UNKNOWN,
        workfare: '',
        countable_months: UNKNOWN,
      }),
    );
    expect(body).toEqual({
      answers: { unfit: false, weekly_hours: '25' },
      source: 'self_attested',
      reported_on: '2026-11-20',
      verified: false,
      version: null,
    });
  });

  it('clears an answer on record when nobody knows after all, with its version', () => {
    const now = record('work-status', { unfit: true, pregnant: null });
    const body = bodyOf(make('work-status', { unfit: UNKNOWN, pregnant: UNKNOWN }, now));
    expect(body.answers).toEqual({ unfit: null });
    expect(body.version).toBe(now.version);
  });

  it.each<[RequestName, Draft, SnapRecord]>([
    ['energy-assistance', { received: UNKNOWN }, record('energy-assistance', { received: true })],
    ['birth-date', { birth_date: UNKNOWN }, record('birth-date', { birth_date: '1990-01-02' })],
  ])('says that %s can be corrected but not cleared', (request, draft, now) => {
    expect(problemsOf(make(request, draft, now))).toEqual([`${Object.keys(draft)[0]} cannotClear`]);
  });

  it.each<[string, RequestName, Draft, SnapRecord | undefined]>([
    ['nothing was touched', 'work-status', {}, undefined],
    ['nobody knows any of it', 'household', { farmworker: UNKNOWN }, undefined],
    [
      'it is on record already',
      'household',
      { farmworker: 'yes' },
      record('household', { farmworker: true }),
    ],
    ['nobody knows if there is a number', 'ssn', { number: UNKNOWN }, undefined],
    [
      'nobody has checked the records',
      'disqualifications',
      { disqualifications: UNKNOWN },
      undefined,
    ],
  ])('sends nothing when %s', (_, request, draft, now) => {
    expect(problemsOf(make(request, draft, now))).toEqual(['null nothing']);
  });

  it('asks whether there is proof, and when', () => {
    expect(
      problemsOf(make('birth-date', { birth_date: '1990-01-02', proof: '', reported_on: '' })),
    ).toEqual(['proof required', 'reported_on date']);
    expect(problemsOf(make('birth-date', { birth_date: '1990-01-02', proof: 'yes' }))).toEqual([
      'source required',
    ]);
  });

  it('sends only what was entered as proved, or everything if there is proof of everything', () => {
    const now = record('work-status', { unfit: true, weekly_hours: '10', pregnant: null });
    const entered = { weekly_hours: '25', source: 'document' };
    expect(bodyOf(make('work-status', { ...entered, proof: 'yes' }, now))).toMatchObject({
      answers: { weekly_hours: '25' },
      source: 'document',
      verified: true,
    });
    expect(bodyOf(make('work-status', { ...entered, proof: 'all' }, now)).answers).toEqual({
      weekly_hours: '25',
      unfit: true,
    });
  });

  it('accepts a change only for a day after the application, and only where there can be one', () => {
    const hours = { weekly_hours: '25' };
    expect(bodyOf(make('work-status', { ...hours, changed_on: '2026-11-05' })).changed_on).toBe(
      '2026-11-05',
    );
    expect(problemsOf(make('work-status', { ...hours, changed_on: '2026-11-04' }))).toEqual([
      'changed_on notAChange',
    ]);
    const born = { birth_date: '1990-01-02', changed_on: '2026-11-05' };
    expect(bodyOf(make('birth-date', born))).not.toHaveProperty('changed_on');
  });
});

describe('answers that go together', () => {
  it('needs hours with pay by the hour, and drops them without it', () => {
    const hourly = { amount: '17', frequency: 'hourly' };
    const monthly = record('income', { type: 'wages', amount: '900', frequency: 'monthly' });
    expect(problemsOf(make('income', hourly, monthly))).toEqual(['hours_per_week neededTogether']);
    expect(bodyOf(make('income', { ...hourly, hours_per_week: '20' }, monthly)).answers).toEqual({
      ...hourly,
      hours_per_week: '20',
    });
    const now = record('income', { type: 'wages', ...hourly, hours_per_week: '20' });
    expect(bodyOf(make('income', { frequency: 'weekly' }, now)).answers).toEqual({
      frequency: 'weekly',
      hours_per_week: null,
    });
  });

  it('drops the level of someone who is not in school after all', () => {
    const now = record('student-status', { enrollment: 'half_time', level: 'secondary' });
    expect(bodyOf(make('student-status', { enrollment: 'not_enrolled' }, now)).answers).toEqual({
      enrollment: 'not_enrolled',
      level: null,
    });
    expect(problemsOf(make('student-status', { enrollment: 'half_time' }))).toEqual([
      'level neededTogether',
    ]);
  });

  it('needs an address for a home, and none without one', () => {
    const home = { living_arrangement: 'private_residence' };
    expect(problemsOf(make('home', home))).toEqual(['address.line1 neededTogether']);
    expect(
      problemsOf(make('home', { ...home, 'address.state': 'R', 'address.zip5': '1' })),
    ).toEqual([
      'address.line1 required',
      'address.city required',
      'address.state state',
      'address.zip5 zip',
    ]);
    const address = { line1: '1 Example St', city: 'Testville', state: 'RI', zip5: '00000' };
    const typed = Object.fromEntries(
      Object.entries({ ...address, state: 'ri' }).map(([k, v]) => [`address.${k}`, ` ${v} `]),
    );
    expect(bodyOf(make('home', { ...home, ...typed })).answers).toEqual({ ...home, address });
    const withUnit = bodyOf(make('home', { ...home, ...typed, 'address.line2': 'Apt 2' }));
    expect(withUnit.answers.address).toEqual({ ...address, line2: 'Apt 2' });
    const now = record('home', { ...home, address });
    expect(bodyOf(make('home', { living_arrangement: 'homeless' }, now)).answers).toEqual({
      living_arrangement: 'homeless',
    });
  });

  it('needs all five answers about immigration history', () => {
    const four = {
      earlier_statuses: 'some',
      'earlier_statuses.items': 'refugee,asylee',
      qualified_since: 'none',
      groups: 'none',
      military_connection: 'no',
    };
    const last = 'lawfully_residing_on_august_22_1996';
    expect(problemsOf(make('immigration-history', { ...four, [last]: UNKNOWN }))).toEqual([
      `${last} neededTogether`,
    ]);
    expect(bodyOf(make('immigration-history', { ...four, [last]: 'yes' })).answers).toEqual({
      earlier_statuses: ['refugee', 'asylee'],
      qualified_since: 'none',
      groups: [],
      military_connection: false,
      [last]: true,
    });
  });

  it('takes two different people who are related, and sends all three answers', () => {
    const pair = { a: ANA, b: LUIS };
    expect(problemsOf(make('relationships', { ...pair, b: ANA, kind: 'spouse' }))).toEqual([
      'b samePerson',
    ]);
    expect(problemsOf(make('relationships', pair))).toEqual(['kind neededTogether']);
    const now = record('relationships', { ...pair, kind: 'parent' });
    expect(bodyOf(make('relationships', { a: LUIS, b: ANA }, now)).answers).toEqual({
      a: LUIS,
      b: ANA,
      kind: 'parent',
    });
  });
});

describe('a resource', () => {
  const owner = { person_id: ANA, share: '1', can_access: null };
  const now = record('resources', { type: 'savings', value: '900', owed: null, owners: [owner] });

  it('is proved only with its value, what is owed and who owns it', () => {
    const proof = { proof: 'yes', source: 'document' };
    expect(problemsOf(make('resources', proof, now))).toEqual([
      `owners.${ANA}.can_access required`,
      'owed neededTogether',
    ]);
    const all = { ...proof, owed: '0', [`owners.${ANA}.can_access`]: 'yes' };
    expect(bodyOf(make('resources', all, now)).answers).toEqual({
      type: 'savings',
      value: '900',
      owed: '0',
      owners: [{ ...owner, can_access: true }],
    });
  });

  it('sends all its owners, with the shares that nobody changed', () => {
    const answers = { ...now.answers, owners: [{ ...owner, can_access: true }] };
    const draft = {
      [`owners.${ANA}.share`]: '66.67',
      [`owners.${LUIS}`]: 'yes',
      [`owners.${LUIS}.share`]: '33.33 %',
      [`owners.${LUIS}.can_access`]: 'no',
    };
    expect(bodyOf(make('resources', draft, { ...now, answers })).answers).toEqual({
      owners: [
        { person_id: ANA, share: '0.6667', can_access: true },
        { person_id: LUIS, share: '0.3333', can_access: false },
      ],
    });
    expect(problemsOf(make('resources', { ...draft, [`owners.${LUIS}.share`]: '' }, now))).toEqual([
      `owners.${ANA}.can_access required`,
      `owners.${LUIS}.share share`,
    ]);
    expect(problemsOf(make('resources', { [`owners.${ANA}`]: 'no' }, now))).toEqual([
      `owners.${ANA} chooseSome`,
    ]);
  });
});

describe('the Social Security number', () => {
  it('is nine digits, however they are typed, and needs no proof', () => {
    expect(bodyOf(make('ssn', { number: 'yes' }, undefined, { ssn: '000-12 3456' }))).toMatchObject(
      {
        answers: { number: '000123456' },
        verified: false,
      },
    );
    expect(problemsOf(make('ssn', { number: 'yes' }, undefined, { ssn: '000-12' }))).toEqual([
      'ssn ssn',
    ]);
  });

  it('can be missing for a reason, which may be proved', () => {
    expect(problemsOf(make('ssn', { number: 'no' }))).toEqual(['status required']);
    const applied = { number: 'no', status: 'applied', proof: 'yes', source: 'document' };
    expect(bodyOf(make('ssn', applied))).toMatchObject({
      answers: { status: 'applied' },
      source: 'document',
      verified: true,
    });
  });
});

describe('matches in the disqualification records', () => {
  const some = (items: string) => ({
    disqualifications: 'some',
    'disqualifications.items': items,
    source: 'caseworker',
  });
  const match = record('disqualifications', { disqualifications: ['work_requirement'] });

  it('are never recorded as verified at once', () => {
    expect(bodyOf(make('disqualifications', some('work_requirement')))).toMatchObject({
      answers: { disqualifications: ['work_requirement'] },
      source: 'caseworker',
      verified: false,
    });
  });

  it('count as verified on a record that is, and are only taken off with proof', () => {
    expect(matchesOf(some('work_requirement,fleeing_felon'), { ...match, ...verified })).toEqual({
      answered: true,
      added: true,
      verified: true,
    });
    const none = { disqualifications: 'none', source: 'caseworker' };
    expect(bodyOf(make('disqualifications', none, match))).toMatchObject({
      answers: { disqualifications: [] },
      verified: true,
    });
  });

  it('need a choice and where it was checked', () => {
    expect(problemsOf(make('disqualifications', { ...some(''), source: '' }))).toEqual([
      'disqualifications chooseSome',
      'source required',
    ]);
  });
});

describe('typed values', () => {
  it.each<[RequestName, string, string, unknown]>([
    ['work-status', 'weekly_hours', '168', '168'],
    ['work-status', 'weekly_hours', '168.5', 'hours'],
    ['work-status', 'weekly_hours', 'many', 'hours'],
    ['immigration-status', 'qualifying_quarters', '40', 40],
    ['immigration-status', 'qualifying_quarters', '201', 'count'],
    ['immigration-status', 'granted_on', '2999-01-01', 'futureDate'],
    ['immigration-status', 'granted_on', '1800-01-01', 'year'],
    ['immigration-status', 'military_connection', 'yes', true],
    ['income', 'amount', '$1,250.50', '1250.50'],
    ['income', 'amount', '1250,50', 'amount'],
  ])('%s: %s "%s" is %s', (request, name, typed, expected) => {
    // An income without a record would be a new one, which needs more (#182).
    const onRecord =
      request === 'income'
        ? record('income', { type: 'wages', amount: '1.00', frequency: 'monthly' })
        : undefined;
    const made = make(request, { [name]: typed }, onRecord);
    if ('problems' in made) expect(made.problems).toEqual([{ id: name, code: expected }]);
    else expect(made.body.answers).toEqual({ [name]: expected });
  });

  it('reads hours and shares', () => {
    expect([parseHours('12.5'), parseHours('-1'), parseHours('0')]).toEqual(['12.5', null, null]);
    expect(['50', '100', '0', '101', 'half'].map(parseShare)).toEqual([
      '0.5',
      '1',
      null,
      null,
      null,
    ]);
  });

  it('takes today, but no later day', () => {
    expect(bodyOf(make('birth-date', { birth_date: today() })).answers.birth_date).toBe(today());
  });

  it('asks for the date when there was an earlier status', () => {
    expect(problemsOf(make('immigration-history', { qualified_since: 'date' }))).toContain(
      'qualified_since.date date',
    );
  });
});

describe('what may still need proof', () => {
  const answers = { unfit: false, program_hours: '0', countable_months: [], weekly_hours: '9' };

  it('is not a "no" or a zero, which claim nothing', () => {
    expect(toProve(record('work-status', { ...answers, workfare: null }))).toEqual([
      'weekly_hours',
    ]);
    const proved = { proved: ['weekly_hours'] };
    expect(toProve(record('work-status', answers, proved))).toEqual([]);
  });

  it('is everything that another source contradicts, or that the record is about', () => {
    const doubted = record('work-status', answers, { verification: 'discrepant' });
    expect(toProve(doubted)).toEqual(Object.keys(answers));
    expect(toProve(record('income', { type: 'wages', amount: '0' }))).toEqual(['type', 'amount']);
  });

  it('is proved with the whole for a resource, which its request needs', () => {
    const owners = [{ person_id: ANA, share: '1', can_access: true }];
    const savings = { type: 'savings', value: '900', owed: '0', owners };
    const now = record('resources', savings, { proved: ['value'] });
    const body = bodyOf(make('resources', { proof: 'yes', source: 'document' }, now));
    expect(body.answers).toEqual(savings);
  });
});

describe('a new income, bill or resource (#182)', () => {
  const adds = (request: RequestName, draft: Draft, person: string | null = LUIS) =>
    build({
      request,
      draft: { reported_on: '2026-11-20', proof: 'no', ...draft },
      record: undefined,
      people: [ANA, LUIS],
      applied: '2026-11-04',
      person,
    });

  it('needs what it is, and names whose it is', () => {
    expect(adds('income', {})).toEqual({ problems: [{ id: null, code: 'nothing' }] });
    expect(adds('income', { amount: '100' })).toEqual({
      problems: [
        { id: 'type', code: 'required' },
        { id: 'frequency', code: 'required' },
      ],
    });
    const bill = { type: 'rent', amount: '700', frequency: 'monthly' };
    expect(bodyOf(adds('expenses', bill)).answers).toMatchObject({ ...bill, paid_by: LUIS });
    const pay = { type: 'wages', amount: '100', frequency: 'monthly' };
    expect(bodyOf(adds('income', pay)).answers).toMatchObject({ ...pay, person_id: LUIS });
  });

  it('takes the day it began, which has to be after the application', () => {
    const pay = { type: 'wages', amount: '100', frequency: 'monthly' };
    expect(bodyOf(adds('income', { ...pay, changed_on: '2026-12-01' })).changed_on).toBe(
      '2026-12-01',
    );
    expect(adds('income', { ...pay, changed_on: '2026-11-04' })).toEqual({
      problems: [{ id: 'changed_on', code: 'notAChange' }],
    });
  });
});
