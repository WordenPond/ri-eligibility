/** Medicaid applications and decisions, as the API returns them. Synthetic. */
import type { Determination, Outcome, TraceStep } from '../lib/determinations';
import type {
  SsiApplication,
  SsiApplicationSummary,
  SsiDeterminationSummary,
  SsiValues,
  LtssAnswers,
} from '../lib/ssiApplications';
import { input, step, uuid } from './decisions';

export const MSP_APPLICATION_ID = uuid(301);
export const ROSA = uuid(311);
export const TOMAS = uuid(312);
export const MSP_DECISION = uuid(321);
export const TOMAS_DECISION = uuid(322);

/** Rosa applies; Tomás, her husband at home, doesn't. */
export const MSP_APPLICATION: SsiApplication = {
  application_id: MSP_APPLICATION_ID,
  application_date: '2026-11-04',
  submitted_at: '2026-11-04T15:00:00Z',
  status: 'submitted',
  applicant: ROSA,
  people: [
    { person_id: ROSA, ref: 'rosa', given_name: 'Rosa', family_name: 'Prueba', applying: true },
    { person_id: TOMAS, ref: 'tomas', given_name: 'Tomás', family_name: 'Prueba', applying: false },
  ],
};

/** Both apply. */
export const COUPLE: SsiApplication = {
  ...MSP_APPLICATION,
  people: MSP_APPLICATION.people.map((p) => ({ ...p, applying: true })),
};

export const MSP_SUMMARY: SsiApplicationSummary = {
  application_id: MSP_APPLICATION_ID,
  application_date: '2026-11-04',
  submitted_at: '2026-11-04T15:00:00Z',
  status: 'submitted',
  applicant_given_name: 'Rosa',
  applicant_family_name: 'Prueba',
  decided: false,
};

const LAW = { source: '42 U.S.C. 1396d(p)', url: 'https://example.org/law' };

const trace = (outcome: Outcome, children: TraceStep[]): TraceStep =>
  step('Medicare Savings Program application', outcome, {
    rule: { id: 'msp.application', version: 1, on: '2026-12-01', citation: LAW },
    children,
  });

export const mspDecision = (
  outcome: Outcome,
  more: Partial<Determination> = {},
  values: SsiValues = {},
): Determination => ({
  determination_id: MSP_DECISION,
  application_id: MSP_APPLICATION_ID,
  program: 'msp',
  rule_id: 'msp.application',
  rule_version: 1,
  dates: { application_date: '2026-11-04', benefit_month: '2026-12-01' },
  created_at: '2026-12-13T15:18:00Z',
  outcome,
  reason_codes: [],
  values,
  facts_needed: [],
  facts_to_verify: [],
  facts_without_effect: [],
  trace: trace(outcome, [
    step('Entitled to Medicare Part A', outcome === 'unknown' ? 'unknown' : 'pass', {
      inputs: [input('part_a', outcome === 'unknown' ? null : true, { source: 'self_attested' })],
    }),
  ]),
  demo: false,
  draft_parameters: [],
  ...more,
});

export const MSP_APPROVED = mspDecision(
  'pass',
  {},
  {
    msp_group: 'qmb',
    eligible_groups: ['qmb', 'slmb'],
    undecided_groups: [],
    period_end: '2027-12-01',
  },
);

export const MSP_DENIED = mspDecision(
  'fail',
  {
    reason_codes: ['MSP-INCOME-OVER'],
    trace: trace('fail', [
      step('Countable income is within a limit', 'fail', {
        reason_code: 'MSP-INCOME-OVER',
        detail: '2100.00 > 1695.00',
        inputs: [input('countable_income', '2100.00')],
      }),
    ]),
  },
  { msp_group: null, eligible_groups: [], undecided_groups: [] },
);

export const MSP_UNKNOWN = mspDecision('unknown', {
  facts_needed: [
    {
      fact: 'part_a',
      person: ROSA,
      fact_id: null,
      answer_with: [],
      record_actions: [],
      not_recordable_yet: true,
    },
  ],
});

export const MSP_DEMO = mspDecision(
  'pass',
  { demo: true, draft_parameters: ['msp.income_limit_percent'] },
  { msp_group: 'slmb', period_end: '2027-12-01' },
);

export const decisionSummary = (
  d: Determination,
  person = ROSA,
  month = '2026-12-01',
): SsiDeterminationSummary => ({
  determination_id: d.determination_id,
  person_id: person,
  month,
  created_at: d.created_at,
  outcome: d.outcome,
  demo: d.demo,
});

// -- Medicaid for elders and adults with disabilities ------------------------------------------

export const EAD_APPLICATION_ID = uuid(401);
export const EAD_DECISION = uuid(421);

export const EAD_APPLICATION: SsiApplication = {
  ...MSP_APPLICATION,
  application_id: EAD_APPLICATION_ID,
};

const EAD_LAW = { source: '210-RICR-40-05-1', url: 'https://example.org/ricr' };

export const eadDecision = (
  outcome: Outcome,
  more: Partial<Determination> = {},
  values: SsiValues = {},
): Determination => ({
  ...mspDecision(outcome),
  determination_id: EAD_DECISION,
  application_id: EAD_APPLICATION_ID,
  program: 'non_magi_medicaid',
  rule_id: 'abd.ead_application',
  values,
  trace: step('Medicaid for elders and adults with disabilities', outcome, {
    rule: { id: 'abd.ead_application', version: 1, on: '2026-12-01', citation: EAD_LAW },
    children: [
      step('Countable income is within the limit', outcome === 'fail' ? 'fail' : 'pass', {
        reason_code: outcome === 'fail' ? 'EAD-INCOME-OVER' : null,
        detail: outcome === 'fail' ? '1450.00 > 1305.00' : null,
        inputs: [input('countable_income', outcome === 'fail' ? '1450.00' : '980.00')],
      }),
    ],
  }),
  ...more,
});

export const EAD_APPROVED = eadDecision(
  'pass',
  {},
  { countable_income: '980.00', ead_income_limit: '1305.00', period_end: '2027-12-01' },
);

/** A retroactive month, two before the application. */
export const EAD_DENIED = eadDecision(
  'fail',
  {
    reason_codes: ['EAD-INCOME-OVER'],
    dates: { application_date: '2026-11-04', benefit_month: '2026-09-01' },
  },
  { countable_income: '1450.00', ead_income_limit: '1305.00', months_before_application: 2 },
);

// -- long-term services and supports ------------------------------------------------------------

export const LTSS_APPLICATION_ID = uuid(501);
export const LTSS_DECISION = uuid(521);

/** Rosa applies for care; Tomás, her husband, is the community spouse. */
export const LTSS_APPLICATION: SsiApplication = {
  ...MSP_APPLICATION,
  application_id: LTSS_APPLICATION_ID,
};

/** Filed online with everything a person might not know left open. */
export const LTSS_OPEN: LtssAnswers = {
  application_id: LTSS_APPLICATION_ID,
  applicant: ROSA,
  spouse: 'at_home',
  people: [
    { person_id: ROSA, ref: 'p1' },
    { person_id: TOMAS, ref: 'p2' },
  ],
  setting: 'nursing_facility',
  level_of_care: null,
  level_verified: false,
  part_a: null,
  part_b: null,
  medical_expenses: null,
  transfers: null,
  share_answered: false,
};
const LTSS_LAW = { source: '210-RICR-50-00-1', url: 'https://example.org/ricr' };

export const ltssDecision = (
  outcome: Outcome,
  more: Partial<Determination> = {},
  values: SsiValues = {},
): Determination => ({
  ...mspDecision(outcome),
  determination_id: LTSS_DECISION,
  application_id: LTSS_APPLICATION_ID,
  program: 'non_magi_medicaid',
  rule_id: 'ltss.application',
  values,
  trace: step('Application for long-term services and supports', outcome, {
    rule: { id: 'ltss.application', version: 1, on: '2026-12-01', citation: LTSS_LAW },
    children: [
      step('The month is not in a penalty period', outcome === 'fail' ? 'fail' : 'pass', {
        reason_code: outcome === 'fail' ? 'LTSS-IN-PENALTY' : null,
        inputs: [input('penalty_end', '2027-03-11')],
      }),
    ],
  }),
  ...more,
});

export const LTSS_APPROVED = ltssDecision(
  'pass',
  {},
  {
    countable_income: '1500.00',
    patient_share: '1384.20',
    medical_expenses_carried_forward: '0.00',
    period_end: '2027-12-01',
  },
);

export const LTSS_DENIED = ltssDecision(
  'fail',
  { reason_codes: ['LTSS-IN-PENALTY'] },
  { countable_income: '1500.00', penalty_end: '2027-03-11' },
);

// -- MAGI Medicaid -------------------------------------------------------------------------------

export const MAGI_APPLICATION_ID = uuid(601);
export const MAGI_DECISION = uuid(621);
export const NICO = uuid(613);

/** Rosa applies for herself and her son Nico; Tomás doesn't apply. */
export const MAGI_APPLICATION: SsiApplication = {
  ...MSP_APPLICATION,
  application_id: MAGI_APPLICATION_ID,
  people: [
    ...MSP_APPLICATION.people,
    { person_id: NICO, ref: 'nico', given_name: 'Nico', family_name: 'Prueba', applying: true },
  ],
};

const MAGI_LAW = { source: '42 CFR 435.603', url: 'https://example.org/cfr' };

export const magiDecision = (
  outcome: Outcome,
  more: Partial<Determination> = {},
  values: SsiValues = {},
  children: TraceStep[] = [],
): Determination => ({
  ...mspDecision(outcome),
  determination_id: MAGI_DECISION,
  application_id: MAGI_APPLICATION_ID,
  program: 'magi_medicaid',
  rule_id: 'magi.application',
  values,
  trace: step('MAGI application', outcome, {
    rule: { id: 'magi.application', version: 2, on: '2027-07-01', citation: MAGI_LAW },
    children,
  }),
  ...more,
});

export const MAGI_APPROVED = magiDecision(
  'pass',
  {},
  {
    coverage_group: 'expansion_adult',
    eligible_groups: ['expansion_adult'],
    reasonable_opportunity_ends: '2027-02-06',
    period_end: '2027-11-01',
  },
);

/** Denied after the days to answer the notice, with one month assessed: 20 hours of work. */
export const MAGI_NOT_ENGAGED = magiDecision(
  'fail',
  {
    reason_codes: ['MAGI-CE-NOT-MET'],
    dates: { application_date: '2027-07-06', benefit_month: '2027-07-01' },
  },
  {
    coverage_group: 'expansion_adult',
    community_engagement: 'not_shown',
    community_engagement_months: ['2027-06-01'],
    community_engagement_due: '2027-08-15',
  },
  [
    step('Month 2027-06', 'fail', {
      children: [
        step('hours_of_engagement', 'fail', {
          detail: '20 >= 80',
          inputs: [input('hours[2027-06]', '20'), input('hours_needed[2027-06]', '80')],
        }),
      ],
    }),
    step('within_days_to_answer', 'fail', {
      reason_code: 'MAGI-CE-NOT-MET',
      detail: '2027-08-20 <= 2027-08-15',
      inputs: [
        input('decision_date', '2027-08-20'),
        input('community_engagement_due', '2027-08-15'),
      ],
    }),
  ],
);
