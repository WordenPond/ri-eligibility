/** Typed client for the SNAP application API, contract v1 (issue #112). */
import { apiGet, apiPost } from './api';

// These lists mirror the API's enums: ImmigrationStatus (app/models/status.py), IncomeType,
// ExpenseType, ResourceType and Frequency (app/models/financial.py), and the kinds of
// SnapRelationship (app/rules/programs/snap/household.py).
export const CITIZENSHIP_STATUSES = [
  'us_citizen',
  'us_national',
  'lawful_permanent_resident',
  'refugee',
  'asylee',
  'withholding_of_removal',
  'cuban_haitian_entrant',
  'cofa_migrant',
  'parolee',
  'conditional_entrant',
  'battered_noncitizen',
  'trafficking_victim',
  'amerasian',
  'special_immigrant_visa',
  'american_indian_born_abroad',
  'temporary_protected_status',
  'deferred_action',
  'nonimmigrant',
  'other_lawfully_present',
  'undocumented',
] as const;
/** What the intake form can answer: a status, or that the household chose not to give one, which
 * it does not have to (7 CFR 273.4(b)(2)). The others can still get SNAP then (#126). */
export const INTAKE_CITIZENSHIP = [...CITIZENSHIP_STATUSES, 'declined'] as const;

export const RELATIONSHIP_KINDS = ['spouse', 'parent', 'parental_control'] as const;

export const INCOME_TYPES = [
  'wages',
  'tips',
  'self_employment',
  'social_security',
  'ssi',
  'unemployment',
  'workers_compensation',
  'pension',
  'retirement_distribution',
  'veterans_benefits',
  'child_support_received',
  'alimony_received',
  'interest',
  'dividends',
  'capital_gains',
  'rental',
  'tanf',
  'in_kind',
  'lump_sum',
  'foster_care',
  'other',
] as const;

export const EXPENSE_TYPES = [
  'rent',
  'mortgage',
  'property_tax',
  'homeowners_insurance',
  'condo_fees',
  'heating_cooling',
  'electric',
  'water_sewer',
  'telephone',
  'other_utility',
  'dependent_care',
  'child_support_paid',
  'medical',
  'health_insurance_premium',
  'alimony_paid',
  'student_loan_interest',
  'other',
] as const;

export const RESOURCE_TYPES = [
  'cash',
  'checking',
  'savings',
  'certificate_of_deposit',
  'stocks_bonds',
  'retirement_account',
  'home',
  'other_real_property',
  'vehicle',
  'life_insurance',
  'burial_fund',
  'burial_space',
  'annuity',
  'trust',
  'other',
] as const;

// Without `hourly`, which only income can be, and then with the hours paid in a week.
export const FREQUENCIES = [
  'daily',
  'weekly',
  'biweekly',
  'semimonthly',
  'monthly',
  'quarterly',
  'semiannually',
  'annually',
  'one_time',
] as const;
export const INCOME_FREQUENCIES = ['hourly', ...FREQUENCIES] as const;

export type CitizenshipStatus = (typeof CITIZENSHIP_STATUSES)[number];
export type IntakeCitizenship = (typeof INTAKE_CITIZENSHIP)[number];
export type RelationshipKind = (typeof RELATIONSHIP_KINDS)[number];
export type IncomeType = (typeof INCOME_TYPES)[number];
export type ExpenseType = (typeof EXPENSE_TYPES)[number];
export type ResourceType = (typeof RESOURCE_TYPES)[number];

/**
 * What each kind of resource can be used for, where that decides whether it counts (#183). The
 * parameter snap.resource_use says how each counts, and the API refuses a use that doesn't fit.
 * "none": none of the others.
 */
export const RESOURCE_USES: Partial<Record<ResourceType, readonly string[]>> = {
  other_real_property: [
    'produces_income',
    'essential_to_work',
    'for_sale',
    'in_probate',
    'lot_for_home',
    'installment_sale',
    'vehicle_upkeep',
    'vacation_home',
    'none',
  ],
  vehicle: [
    'produces_income',
    'farm_vehicle_recent',
    'work_travel',
    'home',
    'transports_disabled',
    'carries_fuel_or_water',
    'minor_commutes',
    'none',
  ],
  trust: ['inaccessible_trust', 'none'],
  annuity: ['retirement_plan', 'cannot_be_cashed', 'none'],
  burial_fund: ['funeral_agreement', 'irrevocable', 'none'],
  other: [
    'personal_effects',
    'work_equipment',
    'produces_income',
    'not_accessible',
    'business_lien',
    'none',
  ],
};
export const ALL_RESOURCE_USES = [...new Set(Object.values(RESOURCE_USES).flat())];
export const usesFor = (type: string): readonly string[] =>
  RESOURCE_USES[type as ResourceType] ?? [];
export const fitsUse = (type: string, use: string): boolean => usesFor(type).includes(use);
export type Frequency = (typeof FREQUENCIES)[number];
export type IncomeFrequency = (typeof INCOME_FREQUENCIES)[number];

/** A person in the request, named by the client (`p1`, `p2`); the server assigns the real id. */
export type PersonRef = string;

/** Whether someone studies, for the student rule and the work rules. */
export interface StudentAnswers {
  enrollment: 'not_enrolled' | 'less_than_half_time' | 'half_time' | 'full_time';
  level?: 'secondary' | 'post_secondary';
  work_study?: boolean;
  on_the_job_training?: boolean;
  training_program_placement?: boolean;
  adequate_child_care?: boolean;
}

/** Hours are decimal strings, a week. */
export interface WorkAnswers {
  weekly_hours?: string;
  unpaid_hours?: string;
  program_hours?: string;
  workfare?: boolean;
  unfit?: boolean;
  pregnant?: boolean;
  cares_for_incapacitated?: boolean;
  complying_with_ri_works?: boolean;
  unemployment_claim?: boolean;
  other_exemption?: boolean;
  indian?: boolean;
}

/** Version 2 of the contract. Where an answer can be left out, that says nobody knows. */
/** The races and ethnicities of FNS-101, and that someone chose not to say. */
export const RACES = [
  'american_indian_or_alaska_native',
  'asian',
  'black_or_african_american',
  'native_hawaiian_or_other_pacific_islander',
  'white',
  'declined',
] as const;
export const ETHNICITIES = ['hispanic_or_latino', 'not_hispanic_or_latino', 'declined'] as const;

export interface SnapApplicationRequest {
  /** A random key, the same on every attempt at one draft, so a retry is safe (#127). */
  submission_key: string;
  application_date: string;
  applicant: PersonRef;
  people: {
    ref: PersonRef;
    given_name: string;
    family_name: string;
    birth_date: string;
    citizenship_status: IntakeCitizenship;
    disabled: boolean;
    ssn_status?: 'applied' | 'good_cause' | 'refused';
    receives_ri_works?: boolean;
    student?: StudentAnswers;
    work?: WorkAnswers;
  }[];
  household?: {
    /** The applicant's own, if they want to say (7 CFR 272.6(g)). */
    ethnicity?: (typeof ETHNICITIES)[number];
    race?: (typeof RACES)[number][];
    home?: {
      living_arrangement: 'private_residence' | 'homeless';
      address?: { line1: string; line2?: string; city: string; state: string; zip5: string };
    };
    heating_or_cooling_billed?: boolean;
    energy_assistance_received?: boolean;
    tanf_funded_service?: boolean;
    farmworker?: boolean;
  };
  /** `parent`: a is the parent of b. `parental_control`: a has parental control of b. */
  relationships: { kind: RelationshipKind; a: PersonRef; b: PersonRef }[];
  living_together: PersonRef[][];
  purchase_and_prepare_together: PersonRef[][];
  /** Amounts are decimal strings, never numbers. */
  income: {
    person: PersonRef;
    type: IncomeType;
    /** For one hour when the frequency is `hourly`. */
    amount: string;
    frequency: IncomeFrequency;
    /** Exactly when the frequency is `hourly`. */
    hours_per_week?: string;
    /** Exactly for `foster_care`: whom the payment is for. `person` is who gets it. */
    for_person?: PersonRef;
  }[];
  expenses: { type: ExpenseType; amount: string; frequency: Frequency; paid_by: PersonRef }[];
  resources: {
    owner: PersonRef;
    type: ResourceType;
    value: string;
    use?: string;
    licensed?: boolean;
  }[];
}

export interface SnapApplicationCreated {
  application_id: string;
  people: { ref: PersonRef; person_id: string }[];
}

export const createSnapApplication = (
  request: SnapApplicationRequest,
  token: string,
): Promise<SnapApplicationCreated> => apiPost('/v2/snap/applications', request, token);

interface AgeRange {
  start: number;
  under: number;
}

/** The ages at which an answer can make a difference, from the policy figures in force. */
export interface SnapIntakeAges {
  student: AgeRange;
  time_limit: AgeRange;
  no_time_limit_with_child_under: number;
  child_care: AgeRange;
  student_earnings_under: number;
  elderly_from: number;
}

export const getIntakeAges = (
  on: string,
  token: string,
): Promise<{ ages: SnapIntakeAges | null }> =>
  apiGet(`/v2/snap/intake-ages?on=${encodeURIComponent(on)}`, undefined, token);

/** An application as recorded: what was submitted, with the ids the server assigned. The
 * submission key is never read back. */
export interface SnapApplication extends Omit<SnapApplicationRequest, 'people' | 'submission_key'> {
  application_id: string;
  people: (SnapApplicationRequest['people'][number] & { person_id: string })[];
}

export const getSnapApplication = (id: string, token: string): Promise<SnapApplication> =>
  apiGet(`/v1/snap/applications/${encodeURIComponent(id)}`, undefined, token);

/** As little as a worker needs to pick the right application out of a list. */
export interface SnapApplicationSummary {
  application_id: string;
  application_date: string;
  submitted_at: string;
  status: 'submitted';
  applicant_given_name: string;
  applicant_family_name: string;
  decided: boolean;
  /** Day 30 and day 60 (#159). None when the figures for them can't be used. */
  decide_by: string | null;
  deny_after: string | null;
}

export interface SnapApplicationPage {
  applications: SnapApplicationSummary[];
  page: number;
  page_size: number;
  total: number;
}

export interface SnapApplicationListFilter {
  page?: number;
  pageSize?: number;
  filedFrom?: string;
  filedTo?: string;
  decided?: boolean;
  /** The oldest first: for those not decided, the nearest day 30 first (#159). */
  oldestFirst?: boolean;
}

export const listSnapApplications = (
  filter: SnapApplicationListFilter,
  token: string,
): Promise<SnapApplicationPage> => {
  const params = new URLSearchParams();
  if (filter.page !== undefined) params.set('page', String(filter.page));
  if (filter.pageSize !== undefined) params.set('page_size', String(filter.pageSize));
  if (filter.filedFrom) params.set('filed_from', filter.filedFrom);
  if (filter.filedTo) params.set('filed_to', filter.filedTo);
  if (filter.decided !== undefined) params.set('decided', String(filter.decided));
  if (filter.oldestFirst) params.set('oldest_first', 'true');
  const query = params.toString();
  return apiGet(`/v1/snap/applications${query ? `?${query}` : ''}`, undefined, token);
};

/** Something the household owes, about a person (by id) or the whole household. */
export interface ClockFact {
  fact: string;
  person: string | null;
  fact_id: string | null;
}

/** How long an application has waited, and on whom (#159, docs/architecture/snap-clock.md). */
export interface SnapClock {
  application_id: string;
  filed_on: string;
  today: string;
  days_since_filing: number;
  decide_by: string;
  deny_after: string;
  decided: boolean;
  latest_determination_id: string | null;
  latest_outcome: 'pass' | 'fail' | 'unknown' | 'pending_verification' | null;
  /** The notices of what is missing that the household was given. */
  asked: { determination_id: string; given_on: string; due_on: string; facts: ClockFact[] }[];
  waiting_on: 'household' | 'agency' | null;
  /** What it was asked for in writing and has not given by the day it was due. */
  still_missing: ClockFact[];
  may_deny_from: string | null;
  /** The interview the household missed while one is still needed (#45). */
  missed_interview?: MissedInterview | null;
}

/** An interview the household missed: whether it was told, whether it got in touch since, and from
 * when the application may be denied for it (only when that is the household's delay). */
export interface MissedInterview {
  missed_on: string;
  notice_given_on: string | null;
  contacted_on: string | null;
  /** The last of the days it was given to get in touch. */
  due_on: string | null;
  may_deny_from: string | null;
}

export const getSnapClock = (id: string, token: string): Promise<SnapClock> =>
  apiGet(`/v1/snap/applications/${encodeURIComponent(id)}/clock`, undefined, token);
