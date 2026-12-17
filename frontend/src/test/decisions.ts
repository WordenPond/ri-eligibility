/** SNAP decisions as the API returns them: small synthetic traces with the shape of real ones. */
import type {
  Determination,
  Notice,
  OpenFact,
  Outcome,
  TraceFigure,
  TraceInput,
  TraceStep,
  Value,
} from '../lib/determinations';
import type { AnswerWith, RecordAction } from '../lib/snapAnswers';
import type { SnapApplication, SnapClock } from '../lib/snapApplications';
import { APPLICATION_ID } from './intake';

export const uuid = (n: number) => `00000000-0000-4000-8000-${String(n).padStart(12, '0')}`;
export const ANA = uuid(1);
export const LUIS = uuid(2);
export const DECISION_ID = uuid(116);
export const CHILD_SUPPORT = uuid(3); // the evidence of a bill
export const MATCH = uuid(4); // and of a disqualification

export const input = (name: string, value: Value, more: Partial<TraceInput> = {}): TraceInput => ({
  ...{ name, value, source: 'derived', verification: null, verify: false, fact_id: null },
  ...more,
});

type Content = Partial<Omit<TraceStep, 'label' | 'outcome'>>;

export const step = (label: string, outcome: Outcome, content: Content = {}): TraceStep => ({
  ...{ label, outcome, reason_code: null, detail: null, rule: null },
  ...{ inputs: [], parameters: [], children: [] },
  ...content,
});

const LAW = { source: '7 CFR 273.10', url: 'https://example.org/law' };

/** A rule, which holds its result in one inner step. */
export const rule = (
  label: string,
  outcome: Outcome,
  { inputs = [], parameters = [], ...result }: Content = {},
): TraceStep =>
  step(label, outcome, {
    rule: { id: 'snap.synthetic', version: 1, on: '2026-11-01', citation: LAW },
    inputs,
    parameters,
    children: [step(`${label}, worked out`, outcome, result)],
  });

const figure = (
  parameter_id: string,
  unit: string,
  value: Value,
  provenance = 'reviewed',
): TraceFigure => ({
  ...{ parameter_id, unit, value, start: '2026-10-01', provenance },
  description: 'A figure described in English',
  citation: { source: 'A table of figures', url: 'https://example.org/figures' },
});

const person = {
  family_name: 'Prueba',
  citizenship_status: 'us_citizen',
  disabled: false,
} as const;

export const APPLICATION: SnapApplication = {
  application_id: APPLICATION_ID,
  application_date: '2026-11-04',
  applicant: 'p1',
  people: [
    { ...person, ref: 'p1', given_name: 'Ana', birth_date: '1990-01-02', person_id: ANA },
    { ...person, ref: 'p2', given_name: 'Luis', birth_date: '2015-03-04', person_id: LUIS },
  ],
  relationships: [{ kind: 'parent', a: 'p1', b: 'p2' }],
  living_together: [['p1', 'p2']],
  purchase_and_prepare_together: [['p1', 'p2']],
  income: [],
  expenses: [],
  resources: [],
};

const decision = (
  outcome: Outcome,
  steps: TraceStep[],
  more: Partial<Determination>,
): Determination => ({
  determination_id: DECISION_ID,
  application_id: APPLICATION_ID,
  program: 'snap',
  rule_id: 'snap.eligibility',
  rule_version: 1,
  dates: { application_date: '2026-11-04', benefit_month: '2026-11-01' },
  created_at: '2026-12-13T15:18:00Z',
  ...{
    outcome,
    reason_codes: [],
    values: {},
    facts_needed: [],
    facts_to_verify: [],
    facts_without_effect: [],
  },
  ...{ demo: false, draft_parameters: [] },
  trace: rule('SNAP eligibility and benefits', outcome, { children: steps }),
  ...more,
});

const members = { [ANA]: 'member', [LUIS]: 'member' } as const;
const APPROVED_VALUES = {
  member_roles: members,
  gross_income: '3100',
  net_income: '1182.50',
  monthly_allotment: '668',
  initial_month_allotment: '601',
  issued_with_next_month: false,
  certification_start: '2026-11-01',
  certification_end: '2027-10-31',
  interim_report_month: '2027-04-01',
  report_income_over: '3575',
  expedited: false,
};

const ages = step('Ages on the application date', 'pass', {
  inputs: [input(`age[${ANA}]`, 36), input(`age[${LUIS}]`, 11)],
});
const screening = step('Expedited service', 'pass', {
  detail: 'does not affect the decision',
  children: [
    rule('SNAP expedited service', 'pass', {
      parameters: [figure('snap.expedited.days', 'days', '7')],
      children: [step('Screening', 'pass', { inputs: [input('expedited', false)] })],
    }),
  ],
});

export const APPROVED = decision('pass', [ages, screening], { values: APPROVED_VALUES });

/** Made in DEMO MODE with three drafts, one of which the trace does not show. */
export const DEMO = decision(
  'pass',
  [
    rule('SNAP household, income and benefit', 'pass', {
      parameters: [
        figure('snap.allotment.minimum', 'usd_per_month', '24', 'llm-draft'),
        figure('snap.expedited.days', 'days', '7'),
      ],
      children: [ages],
    }),
    screening,
  ],
  {
    values: APPROVED_VALUES,
    demo: true,
    draft_parameters: [
      'snap.allotment.minimum',
      'snap.work.registration',
      'snap.not_in_the_locale_files',
    ],
  },
);

const overTheLimit = rule('SNAP income and resource tests', 'fail', {
  parameters: [
    figure('snap.income_limit.gross_130', 'usd_per_month', { '2': '2345' }),
    figure('snap.allotment.minimum', 'usd_per_month', '24'),
    figure('snap.not_in_the_locale_files', 'usd_per_month', '1'),
  ],
  children: [
    step('Gross income at or below 130% of poverty', 'fail', {
      detail: '9000 <= 2345',
      reason_code: 'SNAP-GROSS-OVER',
      inputs: [input('gross_income', '9000'), input('gross_limit', '2345')],
    }),
    step('Resources within the limit', 'pass', {
      detail: '812.40 <= 3000',
      inputs: [input('countable_resources', '812.40')],
    }),
  ],
});

export const DENIED = decision(
  'fail',
  [rule('SNAP household, income and benefit', 'fail', { children: [ages, overTheLimit] })],
  {
    reason_codes: ['SNAP-GROSS-OVER'],
    values: {
      member_roles: { [ANA]: 'member', [LUIS]: 'excluded_full' },
      ineligible_members: { [LUIS]: ['SNAP-DISQ-IPV'] },
      gross_income: '9000',
      net_income: '6671',
    },
  },
);

/** An open fact, with where it is recorded. */
const open = (
  fact: string,
  person: string | null,
  request: AnswerWith['request'] | null,
  fact_id: string | null = null,
  record_actions: RecordAction[] = [],
): OpenFact => ({
  ...{ fact, person, fact_id, record_actions, not_recordable_yet: !request },
  answer_with: request
    ? [{ request, person_id: request === 'home' ? (person ?? ANA) : person, record_id: fact_id }]
    : [],
});

/** Answers are missing: some about Ana, and one about the household. */
export const UNKNOWN = decision(
  'unknown',
  [
    step(`${ANA}: disability, which changes nothing while they do not take part`, 'unknown', {
      detail: 'does not affect the decision',
    }),
    rule('SNAP household member', 'unknown', {
      inputs: [input('person', ANA), input('disqualifications', null)],
      children: [
        step('Not: disqualified for an intentional program violation', 'unknown', {
          detail: 'missing input',
          inputs: [input('not_intentional_program_violation', null)],
        }),
        rule('SNAP student rule', 'pass', {
          inputs: [input('person', ANA), input(`age[${ANA}]`, 36)],
        }),
      ],
    }),
    step('Migrant or seasonal farm work', 'unknown', {
      detail: 'missing migrant_or_seasonal_farmworker',
      inputs: [input('migrant_or_seasonal_farmworker', null)],
    }),
    step('A step the locale files do not know', 'pass'),
  ],
  {
    facts_needed: [
      open('disqualifications', ANA, 'disqualifications'),
      open('ssn', ANA, 'ssn'),
      open('migrant_or_seasonal_farmworker', null, 'household'),
    ],
  },
);

/** Nobody asked the household whether it wants to include Luis, who is in foster care. */
export const CHOICE = decision('unknown', [ages], {
  values: {
    household_choices: [
      { included: [], outcome: 'fail', monthly_allotment: null },
      { included: [LUIS], outcome: 'pass', monthly_allotment: '195' },
      { included: [ANA], outcome: 'unknown', monthly_allotment: null },
      { included: [ANA, LUIS], outcome: 'pending_verification', monthly_allotment: '387' },
      { included: [LUIS, ANA], outcome: 'pending_verification', monthly_allotment: null },
    ],
  },
  facts_needed: [open('joins_household', LUIS, 'living-situation')],
});

const bill = step('Monthly expense', 'pending_verification', {
  inputs: [
    input(
      'expense',
      { frequency: 'monthly', amount: '150', type: 'child_support_paid' },
      { source: 'self_attested', verification: 'unverified', verify: true, fact_id: CHILD_SUPPORT },
    ),
  ],
});
const unproved = [open('expense', ANA, 'expenses', CHILD_SUPPORT, ['verify', 'contradict'])];

/** Everything is answered, but a bill has to be verified. */
export const PENDING = decision('pending_verification', [bill], {
  values: {
    ...APPROVED_VALUES,
    monthly_allotment: '713',
    monthly_allotment_without_unverified: '668',
  },
  facts_to_verify: unproved,
});

/** Decided without the bill. Luis can take part only for now. */
export const LEFT_OUT = decision(
  'pass',
  [step('Without it', 'pass', { detail: 'left out until it is verified', children: [bill] })],
  {
    values: {
      ...APPROVED_VALUES,
      monthly_allotment_if_verified: '713',
      issued_with_next_month: true,
      expedited: true,
      benefits_due_by: '2026-11-11',
      members_until: { [LUIS]: '2026-12-31' },
    },
    facts_needed: [open('homeless', null, 'home')],
    facts_to_verify: unproved,
  },
);

/** Expedited: approved for a month on what was reported, and the rest comes later. */
export const SOONER = decision(
  'pass',
  [
    step('Identity of the applicant', 'pass', { inputs: [input(`identity[${ANA}]`, true)] }),
    step('Everything else, which can be verified later', 'pass', {
      detail: 'counted before it is verified',
      children: [step('As reported', 'pending_verification', { children: [bill] })],
    }),
  ],
  {
    values: {
      ...APPROVED_VALUES,
      certification_months: 1,
      certification_end: '2026-11-30',
      interim_report_month: undefined,
      expedited: true,
      benefits_due_by: '2026-11-11',
      postponed_proof_due_by: '2026-12-04',
    },
    facts_needed: [open('ssn', ANA, 'ssn')],
    facts_to_verify: unproved,
  },
);

/** The same household while nobody has proved who Ana is. */
export const IDENTITY_OPEN = decision('pending_verification', [bill], {
  values: { ...APPROVED_VALUES, expedited: true, benefits_due_by: '2026-11-11' },
  facts_needed: [open('identity', ANA, 'identity')],
  facts_to_verify: unproved,
});

const onRecord = step('Disqualifications on record', 'pending_verification', {
  inputs: [
    input(`disqualifications[${LUIS}]`, ['intentional_program_violation'], {
      ...{ source: 'caseworker', verification: 'pending', verify: true, fact_id: MATCH },
    }),
  ],
});

/** Somebody has to verify a disqualification of Luis. It is in none of the amounts. */
export const MATCHED = decision('pending_verification', [ages, onRecord], {
  values: { ...APPROVED_VALUES, monthly_allotment_without_unverified: '668' },
  facts_to_verify: [
    open('disqualifications', LUIS, 'disqualifications', MATCH, ['verify', 'contradict']),
  ],
});

export const notice = (language: string, demo = false): Notice => ({
  kind: 'approval',
  effective_on: null,
  waits: false,
  language,
  demo,
  dated: '2026-12-13',
  addressee: 'Ana Prueba',
  title: `Title (${language})`,
  disclaimers: [`Not official (${language})`, `Not reviewed (${language})`],
  sections: [
    {
      id: 'amounts',
      heading: `Amounts (${language})`,
      passages: [
        {
          text: 'A passage with lines',
          items: [],
          lines: [{ label: 'Each month', value: '$668' }],
        },
        { text: 'A passage with items', items: ['Ana Prueba', 'Luis Prueba'], lines: [] },
      ].map((p) => ({ ...p, sources: [] })),
    },
  ],
  contacts: [
    { label: 'SNAP office', name: null, phone: '401-555-0100' },
    { label: 'Free legal help', name: 'Example Legal Aid (fictional)', phone: '401-555-0101' },
  ],
});

/** Filed November 4, not decided, and nothing asked for in writing yet (#159). */
export const CLOCK: SnapClock = {
  application_id: APPLICATION_ID,
  filed_on: '2026-11-04',
  today: '2026-11-20',
  days_since_filing: 16,
  decide_by: '2026-12-04',
  deny_after: '2027-01-03',
  decided: false,
  latest_determination_id: null,
  latest_outcome: null,
  asked: [],
  waiting_on: 'agency',
  still_missing: [],
  may_deny_from: null,
};

const ASKED = {
  determination_id: DECISION_ID,
  given_on: '2026-12-01',
  due_on: '2026-12-16',
  facts: [{ fact: 'income', person: ANA, fact_id: null }],
};

/** Asked on December 1 for proof of Ana's income, due December 16, and still missing. */
export const OVERDUE_CLOCK: SnapClock = {
  ...CLOCK,
  today: '2027-01-05',
  days_since_filing: 62,
  latest_determination_id: DECISION_ID,
  latest_outcome: 'pending_verification',
  asked: [ASKED],
  waiting_on: 'household',
  still_missing: ASKED.facts,
  may_deny_from: '2027-01-04',
};
