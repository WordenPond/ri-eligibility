/**
 * The questions of every request, as a table, so that one form can ask them all. Names match the
 * contract (docs/architecture/snap-answers.md), so an error's location names the question.
 */
import type { Value } from '../lib/determinations';
import type { Answers, RequestName } from '../lib/snapAnswers';
import {
  CITIZENSHIP_STATUSES,
  ETHNICITIES,
  EXPENSE_TYPES,
  FREQUENCIES,
  INCOME_TYPES,
  RACES,
  RELATIONSHIP_KINDS,
  ALL_RESOURCE_USES,
  RESOURCE_TYPES,
  RESOURCE_USES,
} from '../lib/snapApplications';

export type QuestionKind =
  | { kind: 'yesNo' | 'onlyYes' | 'date' | 'money' | 'hours' | 'count' | 'months' }
  /**
   * One of a list. `words` is where the locale files have the choices. `offered`: the ones that
   * fit the answers as they would be after recording, if not all of them.
   */
  | {
      kind: 'choice';
      values: readonly string[];
      words: string;
      offered?: (answers: Answers) => readonly string[];
    }
  /** Any number of a list, or none of them. */
  | { kind: 'several'; values: readonly string[]; words: string }
  /** One or more of a list, all shown at once. Those that stand `alone` go with no other. */
  | { kind: 'checks'; values: readonly string[]; words: string; alone: readonly string[] }
  | { kind: 'dateOrNone' | 'person' | 'address' | 'owners' | 'ssn' };

export type Question = QuestionKind & {
  name: string;
  /** The facts of a decision that it answers, by the names in `facts_needed`. */
  facts: string[];
  /** Whether "nobody knows" can take back an answer on record. Otherwise it can only be corrected. */
  clears?: boolean;
  /** The words for having no answer, if not "nobody knows". */
  open?: string;
  /** Whether the request can't do without it, unless it is on record. */
  needed?: 'always' | 'withProof';
  /** Whether it applies, going by the answers as they would be after recording. */
  when?: (answers: Answers) => boolean;
};

/** The statuses someone can have had before becoming a permanent resident. */
const EARLIER = CITIZENSHIP_STATUSES.filter(
  (s) => !['us_citizen', 'us_national', 'lawful_permanent_resident'].includes(s),
);

const yesNo = (name: string, ...facts: string[]): Question => ({
  kind: 'yesNo',
  name,
  facts,
  clears: true,
});
const choice = (
  name: string,
  values: readonly string[],
  words: string,
  facts: string[],
  more: Partial<Pick<Question, 'clears' | 'needed' | 'open' | 'when'>> = {},
): Question => ({ kind: 'choice', name, values, words, facts, ...more });

/** Someone who is in the household's SNAP only if the household asks for it: 7 CFR 273.1(b)(3), (4). */
export const mayBeIncluded = ({ arrangement }: { arrangement?: Value }) =>
  arrangement === 'boarder' || arrangement === 'foster';

const isHourly = ({ frequency }: Answers) => frequency === 'hourly';
const usesOf = ({ type }: Answers): readonly string[] =>
  RESOURCE_USES[type as keyof typeof RESOURCE_USES] ?? [];

export const QUESTIONS: Record<RequestName, Question[]> = {
  identity: [{ kind: 'onlyYes', name: 'confirmed', facts: ['identity'] }],
  // The household may choose not to give it (7 CFR 273.4(b)(2)). A status given later ends it.
  'status-declined': [{ kind: 'onlyYes', name: 'declined', facts: ['immigration_status'] }],
  'birth-date': [{ kind: 'date', name: 'birth_date', facts: ['birth_date'] }],
  home: [
    choice('living_arrangement', ['private_residence', 'homeless'], 'record.homes', [
      'homeless',
      'living_arrangement',
    ]),
    {
      kind: 'address',
      name: 'address',
      facts: [],
      needed: 'always',
      when: (a) => a.living_arrangement === 'private_residence',
    },
  ],
  'living-situation': [
    choice(
      'arrangement',
      ['none', 'boarder', 'roomer', 'live_in_attendant', 'foster', 'commercial_boarding_house'],
      'explain.arrangements',
      ['arrangement'],
    ),
    {
      ...yesNo('pays_reasonable_board', 'pays_reasonable_board'),
      when: (a) => a.arrangement === 'boarder', // a foster child is one whatever is paid
    },
    { ...yesNo('joins_household', 'joins_household'), when: mayBeIncluded },
    choice(
      'place',
      ['home', 'institution', 'exempt_facility'],
      'record.places',
      ['living_arrangement'],
      { clears: true },
    ),
  ],
  'lives-together': [{ kind: 'yesNo', name: 'together', facts: ['lives_together'] }],
  'eats-together': [{ kind: 'yesNo', name: 'together', facts: ['eats_together'] }],
  ssn: [{ kind: 'ssn', name: 'number', facts: ['ssn'] }],
  'immigration-status': [
    choice('status', CITIZENSHIP_STATUSES, 'intake.citizenship', ['immigration_status']),
    { kind: 'date', name: 'granted_on', facts: ['qualified_since'], clears: true },
    choice('prior_status', EARLIER, 'intake.citizenship', ['earlier_statuses'], { clears: true }),
    { kind: 'count', name: 'qualifying_quarters', facts: ['work_quarters'], clears: true },
    { kind: 'onlyYes', name: 'military_connection', facts: ['military_connection'], clears: true },
  ],
  'immigration-history': [
    {
      kind: 'several',
      name: 'earlier_statuses',
      needed: 'always',
      values: EARLIER,
      words: 'intake.citizenship',
      facts: ['earlier_statuses'],
    },
    {
      kind: 'dateOrNone',
      name: 'qualified_since',
      needed: 'always',
      facts: ['qualified_since'],
    },
    {
      kind: 'several',
      name: 'groups',
      needed: 'always',
      values: ['american_indian_born_abroad', 'hmong_or_highland_lao'],
      words: 'explain.choices',
      facts: ['exempt_groups'],
    },
    {
      kind: 'yesNo',
      name: 'military_connection',
      needed: 'always',
      facts: ['military_connection'],
    },
    {
      kind: 'yesNo',
      name: 'lawfully_residing_on_august_22_1996',
      needed: 'always',
      facts: ['lawfully_residing_on_august_22_1996'],
    },
  ],
  'disability-benefits': [
    choice(
      'benefit',
      [
        'none',
        'ssi',
        'social_security_disability',
        'state_supplement',
        'disability_medicaid',
        'disability_gpa',
        'government_disability_retirement',
        'va_total_disability',
        'va_aid_and_attendance',
        'va_survivor_with_disability',
        'railroad_disability',
      ],
      'record.benefits',
      ['disability_benefit', 'reported_disabled', 'disability_finding'],
    ),
  ],
  disqualifications: [
    {
      kind: 'several',
      name: 'disqualifications',
      facts: ['disqualifications'],
      values: [
        'intentional_program_violation',
        'work_requirement',
        'fleeing_felon',
        'felony_not_in_compliance',
      ],
      words: 'explain.choices',
    },
  ],
  'student-status': [
    choice(
      'enrollment',
      ['not_enrolled', 'less_than_half_time', 'half_time', 'full_time'],
      'record.enrollments',
      ['enrolled_half_time', 'in_elementary_or_high_school', 'in_school_or_training_half_time'],
    ),
    choice(
      'level',
      ['secondary', 'post_secondary'],
      'record.levels',
      ['enrolled_half_time', 'in_elementary_or_high_school'],
      { needed: 'always', when: (a) => !!a.enrollment && a.enrollment !== 'not_enrolled' },
    ),
    yesNo('work_study', 'work_study'),
    yesNo('on_the_job_training', 'on_the_job_training'),
    yesNo('training_program_placement', 'training_program_placement'),
    yesNo('adequate_child_care', 'adequate_child_care'),
  ],
  'work-status': [
    { kind: 'hours', name: 'weekly_hours', facts: ['weekly_work_hours'], clears: true },
    { kind: 'hours', name: 'unpaid_hours', facts: ['unpaid_work_hours'], clears: true },
    { kind: 'hours', name: 'program_hours', facts: ['work_program_hours'], clears: true },
    yesNo('unfit', 'unfit'),
    yesNo('pregnant', 'pregnant'),
    yesNo('cares_for_incapacitated', 'cares_for_incapacitated'),
    yesNo('complying_with_ri_works', 'complying_with_tanf_work'),
    yesNo('unemployment_claim', 'unemployment_compensation'),
    yesNo('other_exemption', 'treatment_program'),
    yesNo('workfare', 'workfare'),
    yesNo('indian', 'indian'),
    yesNo('waived_area', 'waived_area'),
    { kind: 'months', name: 'countable_months', facts: ['countable_months_used'], clears: true },
    yesNo('worked_80_hours_in_30_days', 'worked_80_hours_in_30_days'),
    yesNo('lost_regaining_work', 'lost_regaining_work'),
    {
      kind: 'months',
      name: 'extension_months',
      facts: [],
      needed: 'always',
      when: (a) => a.lost_regaining_work === true,
    },
  ],
  'ri-works-coverage': [{ kind: 'yesNo', name: 'covered', facts: ['receives_tanf'] }],
  household: [
    yesNo('farmworker', 'migrant_or_seasonal_farmworker'),
    yesNo('destitute', 'destitute_migrant'),
    yesNo('average_expenses', 'average_expenses'),
  ],
  'energy-assistance': [{ kind: 'yesNo', name: 'received', facts: ['energy_assistance_received'] }],
  'heating-or-cooling': [{ kind: 'yesNo', name: 'billed', facts: ['heating_or_cooling_billed'] }],
  // Each interview of the application, held or missed, or the household getting in touch after
  // missing one, which says nothing of how (#45; 7 CFR 273.2(e)(3), (g)(3)).
  interview: [
    choice('outcome', ['held', 'missed', 'contacted'], 'record.interviewOutcomes', ['interview'], {
      needed: 'always',
    }),
    { kind: 'date', name: 'on', facts: ['interview'], needed: 'always' },
    choice('method', ['telephone', 'in_person', 'home'], 'record.interviewMethods', ['interview'], {
      needed: 'always',
      when: (a) => a.outcome !== 'contacted',
    }),
  ],
  // The applicant's own, if they want to say (7 CFR 272.6(g)). No decision asks for it.
  'race-ethnicity': [
    choice('ethnicity', ETHNICITIES, 'intake.ethnicities', [], {
      clears: true,
      open: 'record.leftOpen',
    }),
    {
      kind: 'checks',
      name: 'race',
      values: RACES,
      words: 'intake.races',
      alone: ['declined'],
      facts: [],
      clears: true,
      open: 'record.leftOpen',
    },
  ],
  relationships: [
    { kind: 'person', name: 'a', facts: ['relationship'], needed: 'always' },
    { kind: 'person', name: 'b', facts: ['relationship'], needed: 'always' },
    choice('kind', [...RELATIONSHIP_KINDS, 'none'], 'record.relationshipKinds', ['relationship'], {
      needed: 'always',
    }),
  ],
  income: [
    choice('type', INCOME_TYPES, 'intake.incomeTypes', ['receives_ssi', 'income']),
    {
      kind: 'money',
      name: 'amount',
      facts: ['income', 'monthly_amount', 'weekly_earnings', 'receives_ssi'],
    },
    choice('frequency', ['hourly', ...FREQUENCIES], 'record.frequencies', [
      'income',
      'monthly_amount',
      'weekly_earnings',
      'weekly_work_hours',
      'hours_per_week',
    ]),
    {
      kind: 'hours',
      name: 'hours_per_week',
      needed: 'always',
      when: isHourly,
      facts: ['weekly_work_hours', 'hours_per_week', 'weekly_earnings'],
    },
    {
      kind: 'money',
      name: 'business_expenses',
      facts: ['business_expenses'],
      clears: true,
      when: (a) => a.type === 'self_employment',
    },
    {
      kind: 'person',
      name: 'for_person_id',
      needed: 'always',
      clears: true,
      when: (a) => a.type === 'foster_care',
      facts: ['income'],
    },
  ],
  expenses: [
    choice('type', EXPENSE_TYPES, 'intake.expenseTypes', ['expense', 'utility_kind']),
    { kind: 'money', name: 'amount', facts: ['expense', 'monthly_amount'] },
    choice('frequency', FREQUENCIES, 'record.frequencies', ['expense', 'monthly_amount']),
    {
      kind: 'person',
      name: 'for_person_id',
      clears: true,
      facts: ['medical_expense_is_for'],
    },
  ],
  resources: [
    choice('type', RESOURCE_TYPES, 'intake.resourceTypes', ['resource']),
    { kind: 'money', name: 'value', facts: ['resource'], needed: 'withProof' },
    { kind: 'money', name: 'owed', facts: ['resource'], needed: 'withProof' },
    { kind: 'owners', name: 'owners', facts: ['resource_ownership'], needed: 'withProof' },
    // What it is used for, where that decides whether it counts (#183). It can't be cleared.
    {
      kind: 'choice',
      name: 'use',
      values: ALL_RESOURCE_USES,
      words: 'record.uses',
      offered: usesOf,
      facts: ['resource_use'],
      when: (a) => usesOf(a).length > 0,
    },
    { kind: 'yesNo', name: 'licensed', facts: ['resource_use'], when: (a) => a.type === 'vehicle' },
  ],
};

export interface Owner {
  person_id: string;
  /** A part of 1, such as "0.5". */
  share: string;
  /** Null when nobody has been asked. */
  can_access: boolean | null;
}
export const ownersOf = (value: Value | undefined): Owner[] =>
  Array.isArray(value) ? (value as unknown as Owner[]) : [];

export const ADDRESS_LINES = ['line1', 'line2', 'city', 'state', 'zip5'] as const;

/** The questions that a form asks first: those that the decision waits for. The rest can wait. */
export const asksAbout = (question: Question, facts: string[]): boolean =>
  question.facts.some((f) => facts.includes(f));
