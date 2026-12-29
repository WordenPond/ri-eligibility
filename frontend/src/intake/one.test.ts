/** The application for several programs (#42): what it asks whom, checks and sends. */
import { describe, expect, it } from 'vitest';

import { AGES, twoPeople } from '../test/intake';
import { careQuestions } from './care';
import { removeRow, stepsOf, type Draft, type Rows } from './draft';
import { fromIssue, validateAll, validateStep } from './errors';
import { voluntaryQuestions } from './medicaid';
import { personQuestions } from './questions';
import { toCare, toOneRequest } from './request';

const income = (more: Partial<Rows['income']>): Rows['income'] => ({
  id: 'r1',
  person: 'p1',
  type: 'wages',
  amount: '100',
  frequency: 'monthly',
  hours_per_week: '',
  for_person: '',
  business_expenses: '',
  ...more,
});
const resource = (more: Partial<Rows['resources']>): Rows['resources'] => ({
  id: 'r1',
  type: 'savings',
  value: '100',
  owner: 'p1',
  use: '',
  licensed: '',
  owner2: '',
  owed: '',
  ...more,
});
type Asked = Draft['programs']['people'];
/** Ana, 36, and Luis, 11, on 2026-11-04. */
const one = (people: Asked, more: Partial<Draft> = {}, snap: 'yes' | 'no' = 'no'): Draft => ({
  ...twoPeople(),
  form: 'one',
  application_date: '2026-11-04',
  programs: { snap, people, pregnant: [] },
  about: {},
  ...more,
});
const married: Partial<Draft> = {
  relationships: [{ id: 'r1', kind: 'spouse', a: 'p1', b: 'p2' }],
};
const child: Partial<Draft> = {
  relationships: [{ id: 'r1', kind: 'parent', a: 'p1', b: 'p2' }],
};
/** What is asked to decide: the voluntary questions everyone gets are tested on their own. */
const asked = (draft: Draft, ref = 'p1', ages: typeof AGES | null = AGES) => {
  const voluntary = voluntaryQuestions(draft, ref).map((q) => q.name);
  return personQuestions(draft, ref, ages)
    .map((q) => q.name)
    .filter((name) => !voluntary.includes(name));
};
const errors = (draft: Draft, step: Parameters<typeof validateStep>[1]) =>
  validateStep(draft, step, AGES).map((e) => [e.step, e.id, e.code]);

describe('the steps', () => {
  it('are only those some program asks for', () => {
    const base = ['people', 'programs', 'relationships', 'living', 'income'];
    expect(stepsOf(one({ p1: ['magi'] }))).toEqual([...base, 'about', 'representatives', 'review']);
    expect(stepsOf(one({ p1: ['msp'] }))).toEqual([
      ...base,
      'resources',
      'about',
      'representatives',
      'review',
    ]);
    expect(stepsOf(one({}, {}, 'yes'))).toEqual([
      ...base,
      ...['expenses', 'resources', 'household', 'about', 'representatives', 'review'],
    ]);
    expect(stepsOf(twoPeople())).not.toContain('programs');
  });
});

describe('whom it asks what', () => {
  it('asks MAGI questions of an adult, and few of a child', () => {
    const draft = one({ p1: ['magi'], p2: ['magi'] }, child);
    expect(asked(draft)).toEqual([
      ...['ssn', 'taxes', 'claimed_by', 'caretaker_relative', 'indian_health_eligible'],
      ...['part_a', 'part_b'],
    ]);
    expect(asked(draft, 'p2')).toEqual(['ssn', 'claimed_by', 'indian_health_eligible']);
  });

  it('asks about taxes of a child with income, and whether they have to file', () => {
    const draft = one({ p1: ['magi'] }, { ...child, income: [income({ person: 'p2' })] });
    expect(asked(draft, 'p2')).toEqual(['ssn', 'taxes', 'claimed_by', 'required_to_file']);
  });

  it('asks whom a joint return is filed with, among the spouses', () => {
    const draft = one(
      { p1: ['magi'] },
      { ...married, about: { p1: { taxes: 'married_filing_jointly' } } },
    );
    const joint = (ref: string, d = draft) =>
      personQuestions(d, ref, AGES).find((q) => q.name === 'files_jointly_with')?.values;
    expect(joint('p1')).toEqual(['p2']);
    const other = { ...draft, about: { p2: { taxes: 'married_filing_jointly' } } };
    expect(joint('p2', { ...other, income: [income({ person: 'p2' })] })).toEqual(['p1']);
  });

  it('asks about a status, and what a permanent resident held before', () => {
    const [ana, luis] = twoPeople().people as [Rows['people'], Rows['people']];
    const of = (citizenship_status: Rows['people']['citizenship_status'], people: Asked) =>
      asked(one(people, { people: [{ ...ana, citizenship_status }, luis] }));
    const status = ['status_since', 'prior_status', 'military_connection'];
    expect(of('lawful_permanent_resident', { p1: ['magi'] })).toEqual(
      expect.arrayContaining(status),
    );
    expect(of('refugee', { p1: ['magi'] })).not.toContain('prior_status');
    expect(of('refugee', { p2: ['magi'] })).not.toContain('status_since');
  });

  it('asks about Medicare, Extra Help and findings for the programs that use them', () => {
    const about = { p1: { part_a: 'none', part_b: 'yes', extra_help: 'yes' } };
    const draft = one({ p1: ['ead', 'msp'] }, { ...married, about });
    expect(asked(draft)).toEqual([
      ...['ssn', 'part_a', 'may_buy_part_a_after_work', 'part_b'],
      ...['part_b_immunosuppressive_only', 'disabled_by', 'blind_by'],
      ...['extra_help', 'extra_help_filed_on', 'objected_to_msp_application'],
    ]);
    // The spouse at home is on the Medicare Savings Program application too.
    expect(asked(draft, 'p2')).toEqual(['ssn', 'part_a', 'part_b']);
  });

  it('asks about a pregnancy once, for every program', () => {
    const draft = one({ p1: ['magi'] }, {}, 'yes');
    const [ana] = draft.people as [Rows['people']];
    const alone = { ...draft, people: [ana] };
    expect(asked(alone)).toContain('pregnant');
    const expecting = { ...alone, programs: { ...alone.programs, pregnant: ['p1'] } };
    expect(asked(expecting)).not.toContain('pregnant');
    expect(asked(expecting)).toEqual(expect.arrayContaining(['due_date', 'expected']));
  });

  it('asks about the number only of someone who may have one', () => {
    const says = (ssn_status: string) => asked(one({}, { about: { p1: { ssn_status } } }, 'yes'));
    expect(says('has_number')).toContain('ssn');
    expect(says('applied')).not.toContain('ssn');
  });

  it('asks MAGI schooling of a child of 18, and everyone everything without the ages', () => {
    const [ana, luis] = twoPeople().people as [Rows['people'], Rows['people']];
    const people = [ana, { ...luis, birth_date: '2008-05-05' }];
    const draft = one({ p2: ['magi'] }, { ...child, people });
    expect(asked(draft, 'p2')).toContain('enrollment');
    expect(asked(draft, 'p1')).not.toContain('enrollment');
    expect(asked(one({ p2: ['magi'] }, child), 'p2', null)).toEqual(
      expect.arrayContaining(['enrollment', 'taxes', 'caretaker_relative', 'part_a']),
    );
  });
});

describe('what it checks', () => {
  it('needs something to be applied for', () => {
    const nothing = one({});
    const unsaid = { ...nothing, programs: { ...nothing.programs, snap: '' as const } };
    expect(errors(unsaid, 'programs')).toEqual([['programs', 'programs-snap', 'required']]);
    expect(errors(nothing, 'programs')).toEqual([['programs', 'programs-snap', 'noProgram']]);
    expect(errors(one({}, {}, 'yes'), 'programs')).toEqual([]);
  });

  it('asks a status only of someone asking for Medicaid', () => {
    const people = twoPeople().people.map((p) => ({
      ...p,
      citizenship_status: 'declined' as const,
    }));
    expect(errors(one({ p1: ['magi'] }, { people }), 'programs')).toEqual([
      ['people', 'people-p1-citizenship_status', 'statusNeeded'],
    ]);
  });

  it('says whom no program asks about, once it is known who lives with whom', () => {
    const needless = [['programs', 'programs-p2-magi', 'notAsked']];
    expect(errors(one({ p1: ['ead'] }), 'living')).toEqual(needless);
    expect(errors(one({ p1: ['ead'] }, married), 'living')).toEqual([]);
    expect(errors(one({ p1: ['magi'] }), 'living')).toEqual([]);
    const unsaid = one({ p1: ['ead'] }, { living_together: { everyone: '', groups: {} } });
    expect(errors(unsaid, 'living')).toEqual([['living', 'living_together', 'required']]);
  });

  it('checks a number, dates, costs, debts and a second owner', () => {
    const about = (answers: Record<string, string>, pregnant: string[] = []) => {
      const draft = one({ p1: ['magi', 'msp'] }, { about: { p1: answers } });
      const all = { ...draft, programs: { ...draft.programs, pregnant } };
      return validateStep(all, 'about', AGES).flatMap((e) =>
        e.code === 'required' ? [] : [[e.id, e.code]],
      );
    };
    expect(about({ ssn: '900-12' })).toEqual([['about-p1-ssn', 'ssn']]);
    expect(about({ ssn: '900-12-3456' })).toEqual([]);
    // Shown masked from a saved application: kept as it is; masked in full, it must be retyped.
    expect(about({ ssn: '\u2022\u2022\u2022-\u2022\u2022-3456' })).toEqual([]);
    expect(about({ ssn: '\u2022\u2022\u2022-\u2022\u2022-\u2022\u2022\u2022\u2022' })).toEqual([
      ['about-p1-ssn', 'ssn'],
    ]);
    expect(about({ ssn: '\u2022\u2022\u2022-\u2022\u2022-34567' })).toEqual([
      ['about-p1-ssn', 'ssn'],
    ]);
    expect(about({ due_date: '2026-11-03' }, ['p1'])).toEqual([['about-p1-due_date', 'pastDate']]);
    expect(about({ due_date: '2026-11-04' }, ['p1'])).toEqual([]);
    expect(about({ extra_help: 'yes', extra_help_filed_on: '2999-01-01' })).toEqual([
      ['about-p1-extra_help_filed_on', 'futureDate'],
    ]);
    const rows = one(
      { p1: ['msp'] },
      {
        income: [income({ type: 'self_employment', business_expenses: 'x' })],
        resources: [resource({ owner2: 'p1', owed: 'x' })],
      },
    );
    expect(errors(rows, 'income')).toEqual([['income', 'income-r1-business_expenses', 'amount']]);
    expect(errors(rows, 'resources')).toEqual([
      ['resources', 'resources-r1-owner2', 'samePerson'],
      ['resources', 'resources-r1-owed', 'amount'],
    ]);
  });

  it.each([
    [['people', 0, 'applying_for'], 'programs', 'programs-p1-magi'],
    [['people', 0, 'findings', 0, 'type'], 'about', 'about-p1-disabled_by'],
    [['people', 0, 'ssn'], 'about', 'about-p1-ssn'],
    [['resources', 0, 'owners', 1], 'resources', 'resources-r1-owner2'],
    [['resources', 0, 'owners', 0], 'resources', 'resources-r1-owner'],
    [['snap', 'expenses', 0, 'amount'], 'expenses', 'expenses-r1-amount'],
    [['snap', 'household', 'farmworker'], 'household', 'household-farmworker'],
    [['snap', 'purchase_and_prepare_together'], 'living', 'purchase_and_prepare_together'],
  ])('finds the field of an error at %j', (loc, step, id) => {
    const expense = { id: 'r1', type: 'rent', amount: '1', frequency: 'monthly', paid_by: 'p1' };
    const draft = one(
      { p1: ['ead'] },
      {
        resources: [resource({})],
        expenses: [expense as Rows['expenses']],
        about: { p1: { ssn_status: 'has_number' } },
      },
      'yes',
    );
    const issue = { type: 'x', loc: ['body', ...loc], msg: 'No' };
    expect(fromIssue(draft, issue, AGES)).toMatchObject({ code: 'server', step, id });
  });
});

const given = (more: Partial<Rows['transfers']> = {}): Rows['transfers'] => ({
  id: 'g1',
  by: 'p1',
  transferred_on: '2025-03-10',
  equity_value: '30,000',
  received: '',
  returned: '',
  exemption: '',
  ...more,
});
const cost = (more: Partial<Rows['costs']> = {}): Rows['costs'] => ({
  ...{ id: 'c1', person: 'p1', type: 'rent', amount: '850' },
  ...more,
});

describe('long-term care (#42)', () => {
  const care = (draft: Draft, ref = 'p1') => careQuestions(draft, ref).map((q) => q.name);
  const of = (answers: Record<string, string>, more: Partial<Draft> = {}, people: Asked = {}) =>
    one({ p1: ['ltss'], ...people }, { care: { p1: answers }, ...more });
  const always = ['medical_expenses', 'gave_away', 'retroactive_from'];
  const share = ['dependent_family', 'ssi_1619b'];

  it('has steps of its own, and what was given away only when something was', () => {
    const steps = (draft: Draft) => stepsOf(draft).filter((s) => /care|transfers|costs/.test(s));
    expect(steps(one({ p1: ['ead'] }))).toEqual([]);
    expect(steps(of({}))).toEqual(['care', 'costs']);
    expect(steps(of({ gave_away: 'yes' }))).toEqual(['care', 'transfers', 'costs']);
    expect(stepsOf(of({}))).toContain('resources');
    expect(asked(of({}))).toEqual(['ssn', 'part_a', 'part_b']);
  });

  it('asks what fits where care is given, and whether they are married', () => {
    expect(care(one({ p1: ['ead'] }))).toEqual([]);
    expect(care(of({}))).toEqual(['married', 'setting', ...always, ...share]);
    expect(care(of({ setting: 'home_and_community', living: 'assisted_living' }))).toEqual([
      ...['married', 'setting', 'living', 'double_room'],
      ...always,
      ...share,
    ]);
    const facility = { setting: 'nursing_facility', facility_name: 'Synthetic Manor' };
    expect(care(of({ ...facility, return_certified: 'yes' }))).toEqual([
      ...['married', 'setting', 'facility_name', 'admitted_on', 'return_certified'],
      'someone_at_home',
      ...always,
      ...share,
    ]);
    // With a spouse at home the home is theirs, and an allowance for them can be ordered.
    expect(care(of(facility, married))).toEqual([
      ...['setting', 'facility_name', 'admitted_on'],
      ...always,
      ...share,
      'spousal_allowance_ordered',
    ]);
  });

  it('asks only one of a couple in a facility about keeping their home', () => {
    const both = (first: string): Draft => ({
      ...of({ setting: 'nursing_facility', return_certified: first }, married, { p2: ['ltss'] }),
      care: {
        p1: { setting: 'nursing_facility', return_certified: first },
        p2: { setting: 'nursing_facility' },
      },
    });
    expect(care(both('yes'), 'p2')).not.toContain('return_certified');
    expect(care(both('unknown'), 'p2')).not.toContain('return_certified');
    expect(care(both('no'), 'p2')).toContain('return_certified');
    expect(care(both('no'), 'p2')).not.toContain('spousal_allowance_ordered');
  });

  it('needs the spouse on the form, wherever they live', () => {
    const answers = { married: 'yes', setting: 'nursing_facility', gave_away: 'unknown' };
    const known = { ...answers, ssi_1619b: 'no', dependent_family: 'no', return_certified: 'no' };
    expect(errors(of(known), 'care')).toEqual([['care', 'care-p1-married', 'spouseMissing']]);
    expect(errors(of({ ...known, married: 'no' }), 'care')).toEqual([]);
    const apart = { everyone: 'no' as const, groups: { p1: '1', p2: '2' } };
    const elsewhere = of(known, { ...married, living_together: apart });
    expect(errors(elsewhere, 'living')).toEqual([]);
    expect(errors(elsewhere, 'care')).toEqual([]);
    expect(errors(of({ medical_expenses: 'x' }), 'care')).toContainEqual([
      ...['care', 'care-p1-medical_expenses', 'amount'],
    ]);
  });

  it('never takes "something was given away" with nothing listed for none', () => {
    const said = of({ gave_away: 'yes' });
    expect(errors(said, 'transfers')).toEqual([['transfers', 'transfers-add', 'nobodyGave']]);
    expect(errors({ ...said, transfers: [given()] }, 'transfers')).toEqual([]);
    const wrong = [given({ by: 'p2', transferred_on: '2026-12-01', received: 'x' })];
    expect(errors({ ...said, transfers: wrong }, 'transfers').map(([, id]) => id)).toEqual([
      ...['transfers-g1-by', 'transfers-g1-transferred_on', 'transfers-g1-received'],
      'transfers-add',
    ]);
  });

  it('takes only the home costs of a spouse at home', () => {
    const rows = (...costs: Rows['costs'][]) => errors(of({}, { ...married, costs }), 'costs');
    expect(rows(cost(), cost({ person: 'p2' }))).toEqual([]);
    expect(rows(cost({ person: 'p2', type: 'guardianship' }))).toEqual([
      ['costs', 'costs-c1-type', 'required'],
    ]);
    expect(errors(of({}, { costs: [cost({ person: 'p2', amount: '' })] }), 'costs')).toEqual([
      ['costs', 'costs-c1-person', 'required'],
      ['costs', 'costs-c1-amount', 'amount'],
    ]);
  });

  it('sends what was said, and leaves open what nobody knows', () => {
    expect(toCare(of({ setting: 'nursing_facility', gave_away: 'unknown' }), 'p1')).toEqual({
      setting: 'nursing_facility',
      share: { ssi_1619b: null, dependent_family: null, expenses: [] },
    });
    const full = of(
      {
        ...{ setting: 'nursing_facility', facility_name: 'Synthetic Manor' },
        ...{ admitted_on: '2026-10-05', gave_away: 'yes', medical_expenses: '$1,200' },
        ...{ dependent_family: 'no', ssi_1619b: 'unknown', retroactive_from: '2026-10-01' },
        ...{ return_certified: 'unknown', someone_at_home: 'no', living: 'own' },
      },
      {
        transfers: [given({ received: '5', exemption: 'to_spouse' }), given({ returned: '7' })],
        costs: [
          cost(),
          cost({ id: 'c2', type: 'guardianship', amount: '40.10' }),
          cost({ id: 'c3', type: 'guardianship', amount: '0.20' }),
        ],
      },
    );
    const gift = { by: 'p1', transferred_on: '2025-03-10', equity_value: '30000' };
    expect(toOneRequest(full, AGES).people[0]).toMatchObject({ applying_for: ['ltss'] });
    expect(toOneRequest(full, AGES).people[0]?.ltss).toEqual({
      setting: 'nursing_facility',
      medical_expenses: '1200',
      retroactive_from: '2026-10-01',
      transfers: [
        { ...gift, received: '5', exemption: 'to_spouse' },
        { ...gift, returned: '7' },
      ],
      share: {
        ssi_1619b: null,
        dependent_family: false,
        facility: { name: 'Synthetic Manor', admitted_on: '2026-10-05' },
        expenses: [{ person: 'p1', type: 'rent', amount: '850' }],
        special: { guardianship: '40.30' },
        home: { return_certified: null, someone_at_home: false },
      },
    });
    expect(toCare(of({ gave_away: 'no' }), 'p1')).toMatchObject({ transfers: [] });
  });

  it('puts each spouse’s own things on their own answers', () => {
    const both: Draft = {
      ...of({}, married, { p2: ['ltss'] }),
      care: { p1: { gave_away: 'yes' }, p2: { gave_away: 'yes' } },
      transfers: [given(), given({ id: 'g2', by: 'p2' })],
      costs: [cost({ person: 'p2' })],
    };
    expect(toCare(both, 'p1')).toMatchObject({
      transfers: [{ by: 'p1' }],
      share: { expenses: [] },
    });
    expect(toCare(both, 'p2')).toMatchObject({
      transfers: [{ by: 'p2' }],
      share: { expenses: [{ person: 'p2' }] },
    });
    const left = removeRow(both, 'people', 'p2');
    expect([left.transfers.length, left.costs.length, left.care]).toEqual([
      ...[1, 0],
      { p1: { gave_away: 'yes' } },
    ]);
  });

  it.each([
    [[], 'care', 'care-p1-married'],
    [['setting'], 'care', 'care-p1-setting'],
    [['share', 'facility', 'admitted_on'], 'care', 'care-p1-admitted_on'],
    [['share', 'home'], 'care', 'care-p1-return_certified'],
    [['transfers', 0, 'returned'], 'transfers', 'transfers-g2-returned'],
    [['transfers', 0], 'transfers', 'transfers-g2-by'],
    [['share', 'expenses', 0, 'type'], 'costs', 'costs-c2-type'],
    [['share', 'special', 'ordered'], 'costs', 'costs-c1-amount'],
    [['share', 'expenses', 9, 'type'], 'care', 'care-p1-married'],
  ])('finds the field of an error about care at %j', (at, step, id) => {
    const draft = of(
      { setting: 'nursing_facility', facility_name: 'Synthetic Manor', gave_away: 'yes' },
      {
        transfers: [given({ by: 'p2' }), given({ id: 'g2' })],
        costs: [cost({ type: 'ordered' }), cost({ id: 'c2' })],
      },
    );
    const issue = { type: 'x', loc: ['body', 'people', 0, 'ltss', ...at], msg: 'No' };
    expect(fromIssue(draft, issue, AGES)).toMatchObject({ code: 'server', step, id });
  });
});

describe('what it sends', () => {
  it('sends only what some program asks for', () => {
    const draft = one(
      { p1: ['magi'] },
      {
        ...child,
        resources: [resource({})],
        about: { p1: { taxes: 'single', part_a: 'unknown', ssn: '900-12-3456' } },
      },
    );
    const body = toOneRequest(draft, AGES);
    expect(body).not.toHaveProperty('snap');
    expect(body).not.toHaveProperty('resources');
    expect(body.people[0]).toEqual({
      ...{ ref: 'p1', given_name: 'Ana', family_name: 'Prueba', birth_date: '1990-01-02' },
      ...{ citizenship_status: 'us_citizen', disabled: false, applying_for: ['magi'] },
      ...{ taxes: 'single', ssn: '900123456' },
    });
    expect(body.people[1]?.applying_for).toEqual([]);
    // A masked number goes back as it was shown; the server files the one in the saved draft.
    const kept = one(
      { p1: ['magi'] },
      { ...child, about: { p1: { ssn: '\u2022\u2022\u2022-\u2022\u2022-3456' } } },
    );
    expect(toOneRequest(kept, AGES).people[0]?.ssn).toBe('\u2022\u2022\u2022\u2022\u20223456');
  });

  it('sends findings, Extra Help, costs, debts and both owners', () => {
    const answers = { disabled_by: 'ssa', extra_help: 'yes', extra_help_filed_on: '2026-11-01' };
    const body = toOneRequest(
      one(
        { p1: ['ead', 'msp'] },
        {
          ...married,
          about: { p1: answers },
          income: [
            income({ type: 'self_employment', business_expenses: '$20' }),
            // Costs typed before the kind changed are not sent.
            income({ id: 'r2', business_expenses: '20' }),
          ],
          resources: [
            resource({ owner2: 'p2', owed: '30', use: 'none', licensed: 'yes', type: 'vehicle' }),
            resource({ id: 'r2' }),
          ],
        },
      ),
      AGES,
    );
    expect(body.people[0]).toMatchObject({
      findings: [{ type: 'disabled', found_by: 'ssa' }],
      extra_help_filed_on: '2026-11-01',
    });
    expect(body.people[0]).not.toHaveProperty('extra_help');
    const pay = { person: 'p1', amount: '100', frequency: 'monthly' };
    expect(body.income).toEqual([
      { ...pay, type: 'self_employment', business_expenses: '20' },
      { ...pay, type: 'wages' },
    ]);
    expect(body.resources).toEqual([
      { type: 'vehicle', value: '100', owners: ['p1', 'p2'], owed: '30' },
      { type: 'savings', value: '100', owners: ['p1'] },
    ]);
  });

  it('sends what only SNAP asks under snap, and a pregnancy', () => {
    const draft = one(
      { p1: ['magi'] },
      {
        household: { farmworker: 'no', ri_works: 'no' },
        about: { p1: { enrollment: 'not_enrolled', due_date: '2027-01-02', expected: '2' } },
      },
      'yes',
    );
    const body = toOneRequest(
      { ...draft, programs: { ...draft.programs, pregnant: ['p1'] } },
      AGES,
    );
    expect(body.snap).toEqual({
      purchase_and_prepare_together: [['p1', 'p2']],
      expenses: [],
      household: { farmworker: false },
    });
    expect(body.people[0]).toMatchObject({
      school: { enrollment: 'not_enrolled' },
      pregnancy: { due_date: '2027-01-02', expected: 2 },
      receives_ri_works: false,
    });
  });
});

it('removing someone keeps what they owned with someone else', () => {
  const draft = one(
    { p1: ['ead'], p2: ['magi'] },
    {
      resources: [
        resource({ owner: 'p2', owner2: 'p1' }),
        resource({ id: 'r2', owner2: 'p2' }),
        resource({ id: 'r3', owner: 'p2' }),
      ],
    },
  );
  const left = removeRow(
    { ...draft, programs: { ...draft.programs, pregnant: ['p2'] } },
    'people',
    'p2',
  );
  expect(left.resources.map((r) => [r.id, r.owner, r.owner2])).toEqual([
    ['r1', 'p1', ''],
    ['r2', 'p1', ''],
  ]);
  expect(left.programs).toEqual({ snap: 'no', people: { p1: ['ead'] }, pregnant: [] });
  expect(validateAll(left, AGES).map((e) => e.code)).toEqual([]);
});

describe('the voluntary questions (#50)', () => {
  const names = (draft: Draft, ref = 'p1') => voluntaryQuestions(draft, ref).map((q) => q.name);
  const difficulties = ['hearing', 'seeing', 'cognitive', 'walking', 'self_care', 'errands'];

  it('asks everyone, whatever they apply for, and asks more only when an answer needs it', () => {
    const plain = one({ p1: ['magi'] });
    expect(names(plain, 'p2')).toEqual([
      ...['phone', 'sex_at_birth', 'ethnicity', 'race'],
      'american_indian_alaska_native_definition',
      ...difficulties,
    ]);
    expect(personQuestions(plain, 'p2', AGES).every((q) => q.name !== 'phone' || q.optional)).toBe(
      true,
    );
    const said = one(
      { p1: ['magi'] },
      { about: { p1: { phone: '4015550123', ethnicity: 'other_hispanic', race: 'white,other' } } },
    );
    expect(names(said)).toEqual([
      ...['phone', 'phone_kind', 'sex_at_birth', 'ethnicity', 'ethnicity_other', 'race'],
      'race_other',
      'american_indian_alaska_native_definition',
      ...difficulties,
    ]);
  });

  it('never holds up the filing when left empty, and checks what is given', () => {
    // Only the voluntary questions' own errors: the others are tested above.
    const mine = (draft: Draft) => {
      const ids = voluntaryQuestions(draft, 'p1').map((q) => `about-p1-${q.name}`);
      return errors(draft, 'about').filter(([, id]) => ids.includes(id as string));
    };
    expect(mine(one({ p1: ['magi'] }, { about: { p1: { taxes: 'single' } } }))).toEqual([]);
    const wrong = one(
      { p1: ['magi'] },
      {
        about: {
          p1: {
            taxes: 'single',
            phone: '123',
            phone_kind: 'cell',
            ethnicity: 'not_hispanic,cuban',
            race: 'other',
            race_other: 'x'.repeat(26),
          },
        },
      },
    );
    expect(mine(wrong)).toEqual([
      ['about', 'about-p1-phone', 'phone'],
      ['about', 'about-p1-ethnicity', 'chooseAlone'],
      ['about', 'about-p1-race_other', 'tooLong'],
    ]);
  });

  it('sends only what was answered, a no as false and nothing for no answer', () => {
    const answers = {
      taxes: 'single',
      phone: '(401) 555-0123',
      phone_kind: 'cell',
      ethnicity: 'puerto_rican',
      race: 'black,other_pacific_islander',
      race_other: 'Tongan',
      hearing: 'no',
      walking: 'yes',
    };
    const body = toOneRequest(one({ p1: ['magi'] }, { about: { p1: answers } }), AGES);
    expect(body.people[0]).toMatchObject({
      phone: { number: '4015550123', kind: 'cell' },
      race_ethnicity: {
        ethnicity: ['puerto_rican'],
        race: ['black', 'other_pacific_islander'],
        race_other: 'Tongan',
      },
      disability_questions: { hearing: false, walking: true },
    });
    const sent = body.people[0] as unknown as Record<string, Record<string, unknown>>;
    expect(Object.keys(sent.disability_questions ?? {})).toEqual(['hearing', 'walking']);
    expect(sent.race_ethnicity).not.toHaveProperty('american_indian_alaska_native_definition');
    // Someone who answered none of them sends none of them.
    const quiet = toOneRequest(one({ p1: ['magi'] }), AGES).people[1];
    for (const key of ['phone', 'race_ethnicity', 'disability_questions'])
      expect(quiet).not.toHaveProperty(key);
    // What is no longer asked is not sent: the words for another origin, once it isn't chosen.
    const changed = { ...answers, ethnicity: 'cuban', ethnicity_other: 'left over' };
    const again = toOneRequest(one({ p1: ['magi'] }, { about: { p1: changed } }), AGES);
    expect(again.people[0]).toMatchObject({ race_ethnicity: { ethnicity: ['cuban'] } });
    expect(
      (again.people[0] as unknown as Record<string, object>).race_ethnicity,
    ).not.toHaveProperty('ethnicity_other');
  });

  it('takes "chose not to say" as the only answer to a question', () => {
    const about = { p1: { ethnicity: 'declined', race: 'white,declined' } };
    const draft = one({ p1: ['magi'] }, { about });
    const codes = errors(draft, 'about').filter(([, id]) =>
      /-(race|ethnicity)$/.test(id as string),
    );
    expect(codes).toEqual([['about', 'about-p1-race', 'chooseAlone']]);
  });

  it('asks the SNAP applicant alone for race and ethnicity on its own form, and says why', () => {
    const snap = { ...one({}, {}, 'yes'), form: 'snap' as const };
    const about = (ref: string) => personQuestions(snap, ref, AGES);
    const [ethnicity, race] = about('p1').slice(-2);
    expect([ethnicity?.name, race?.name]).toEqual(['ethnicity', 'race']);
    expect(ethnicity).toMatchObject({ optional: true, hint: 'apply.voluntary.applicantHint' });
    // Another race too, in their own words, though FNS-101 has no line for it.
    expect(race?.values).toEqual(expect.arrayContaining(['other', 'declined']));
    const said = { ...snap, about: { p1: { race: 'other' } } };
    expect(personQuestions(said, 'p1', AGES).at(-1)).toMatchObject({ name: 'race_other' });
    expect(about('p2').map((q) => q.name)).not.toContain('race');
    // With Medicaid's questions, only SNAP's applicant is told SNAP's reason.
    const both = one({ p1: ['magi'] }, {}, 'yes');
    const asked = (ref: string) => voluntaryQuestions(both, ref).find((q) => q.name === 'race');
    expect(asked('p1')?.hint).toBe('apply.voluntary.applicantRaceHint');
    expect(asked('p2')?.hint).toBe('apply.voluntary.hint');
  });

  it('is not asked on the SNAP form', () => {
    const snap = { ...one({}, {}, 'yes'), form: 'snap' as const };
    const asked = personQuestions(snap, 'p1', AGES).map((q) => q.name);
    expect(asked).not.toContain('phone');
    expect(asked).not.toContain('sex_at_birth');
  });

  it('asks sex at birth of everyone, female or male only, and sends it only when answered (#51)', () => {
    const asked = voluntaryQuestions(one({ p1: ['msp'] }), 'p2').find(
      (q) => q.name === 'sex_at_birth',
    );
    expect(asked).toMatchObject({
      kind: 'choice',
      values: ['female', 'male'],
      optional: true,
      knowable: false,
      voluntary: true,
      path: ['sex_at_birth'],
    });
    const body = toOneRequest(
      one({ p1: ['magi'] }, { about: { p1: { taxes: 'single', sex_at_birth: 'female' } } }),
      AGES,
    );
    expect(body.people[0]).toMatchObject({ sex_at_birth: 'female' });
    expect(body.people[1]).not.toHaveProperty('sex_at_birth');
    const empty = one({ p1: ['magi'] }, { about: { p1: { taxes: 'single', sex_at_birth: '' } } });
    expect(toOneRequest(empty, AGES).people[0]).not.toHaveProperty('sex_at_birth');
    expect(errors(empty, 'about').filter(([, id]) => id === 'about-p1-sex_at_birth')).toEqual([]);
  });
});
