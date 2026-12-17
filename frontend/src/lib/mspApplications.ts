/** Typed client for Medicare Savings Program applications: docs/architecture/msp-application.md. */
import { apiGet, apiPost } from './api';
import type { Determination, Outcome } from './determinations';
import { INCOME_FREQUENCIES, INCOME_TYPES, type SnapApplicationCreated } from './snapApplications';

/** The groups a decision can place a month in, best first. */
export const MSP_GROUPS = ['qmb', 'slmb', 'qi', 'qdwi'] as const;
export type MspGroup = (typeof MSP_GROUPS)[number];

/** Every reason code an MSP decision can give (msp.coverage_group, msp.coverage_month and the
 * resource test it applies). Each has words under `explain.reasons` in both languages. */
export const MSP_REASONS = [
  'MSP-NO-MEDICARE',
  'MSP-INCOME-OVER',
  'MSP-OTHER-MEDICAID',
  'MSP-QI-CLOSED',
  'MSP-NOT-THIS-MONTH',
  'ABD-RES-OVER',
] as const;

/** What `msp.application` concluded. A value is left out when it isn't known or doesn't apply. */
export interface MspValues {
  msp_group?: MspGroup | null;
  eligible_groups?: MspGroup[];
  undecided_groups?: MspGroup[];
  /** The first day after the period a decision that passes grants. */
  period_end?: string | null;
}

/** As little as a worker needs to pick the right application out of a list. */
export interface MspApplicationSummary {
  application_id: string;
  application_date: string;
  submitted_at: string;
  status: 'submitted';
  applicant_given_name: string;
  applicant_family_name: string;
  /** Every person applying has a latest decision that passed or failed. */
  decided: boolean;
}

export interface MspApplicationPage {
  applications: MspApplicationSummary[];
  page: number;
  page_size: number;
  total: number;
}

export interface MspListFilter {
  page?: number;
  pageSize?: number;
  filedFrom?: string;
  filedTo?: string;
  decided?: boolean;
}

export const listMspApplications = (
  filter: MspListFilter,
  token: string,
): Promise<MspApplicationPage> => {
  const params = new URLSearchParams();
  if (filter.page !== undefined) params.set('page', String(filter.page));
  if (filter.pageSize !== undefined) params.set('page_size', String(filter.pageSize));
  if (filter.filedFrom) params.set('filed_from', filter.filedFrom);
  if (filter.filedTo) params.set('filed_to', filter.filedTo);
  if (filter.decided !== undefined) params.set('decided', String(filter.decided));
  const query = params.toString();
  return apiGet(`/v1/msp/applications${query ? `?${query}` : ''}`, undefined, token);
};

/** Someone on the application, in the order listed. A spouse who isn't applying is decided by
 * nobody. */
export interface MspPerson {
  person_id: string;
  ref: string;
  given_name: string;
  family_name: string;
  applying: boolean;
}

export interface MspApplication {
  application_id: string;
  application_date: string;
  submitted_at: string;
  status: 'submitted';
  /** The applicant's person id. */
  applicant: string;
  people: MspPerson[];
}

export const getMspApplication = (id: string, token: string): Promise<MspApplication> =>
  apiGet(`/v1/msp/applications/${encodeURIComponent(id)}`, undefined, token);

/** One decision about one person and one month, newest first. */
export interface MspDeterminationSummary {
  determination_id: string;
  person_id: string;
  /** The first day of the month decided. */
  month: string | null;
  created_at: string;
  outcome: Outcome;
  demo: boolean;
}

export const listMspDeterminations = (
  id: string,
  token: string,
): Promise<MspDeterminationSummary[]> =>
  apiGet(`/v1/msp/applications/${encodeURIComponent(id)}/determinations`, undefined, token);

/** A period a decision made someone eligible for, from `start` until the day before `end`. */
export interface MspGranted {
  person_id: string;
  determination_id: string;
  eligibility_group: MspGroup;
  start: string;
  end: string;
}

export interface MspDecided {
  /** One for each person applying, the applicant first. */
  determinations: Determination[];
  granted: MspGranted[];
}

/** Decides a month (the first day of it; null is the month of application) for each person
 * applying, and records the result. */
export const decideMspApplication = (
  id: string,
  month: string | null,
  token: string,
): Promise<MspDecided> =>
  apiPost(
    `/v1/msp/applications/${encodeURIComponent(id)}/determine`,
    month ? { month } : {},
    token,
  );

/** How many months either side of the application can be picked. The rules say which of them a
 * group can cover (MSP-NOT-THIS-MONTH), so this only keeps the list short. */
const MONTHS_AROUND = 12;

/** The first days of the months around the application's, as YYYY-MM-DD, without its own. */
export function monthsAround(applied: string): string[] {
  const [year, month] = applied.split('-').map(Number) as [number, number];
  return Array.from({ length: 2 * MONTHS_AROUND + 1 }, (_, n) =>
    new Date(Date.UTC(year, month - 1 - MONTHS_AROUND + n, 1)).toISOString().slice(0, 10),
  ).filter((first) => first.slice(0, 7) !== applied.slice(0, 7));
}

/** The people on the application, as the pages name them. */
export const namedPeople = (application: MspApplication) =>
  application.people.map((p) => ({
    id: p.person_id,
    ref: p.ref,
    given_name: p.given_name,
    family_name: p.family_name,
  }));

// -- filing an application ------------------------------------------------------------------

/** The income the form takes: not yet rent received, lump sums or foster care payments
 * (`NOT_TAKEN`, app/rules/programs/abd/reported.py). */
export const MSP_INCOME_TYPES = INCOME_TYPES.filter(
  (type) => !['rental', 'lump_sum', 'foster_care'].includes(type),
);
/** Pay by the day or once can't be made a month's income yet. */
export const MSP_FREQUENCIES = INCOME_FREQUENCIES.filter(
  (frequency) => !['daily', 'one_time'].includes(frequency),
);

/** Null: nobody said. The decision asks for it then. */
export interface MedicareRequest {
  part_a: 'premium_free' | 'bought' | 'none' | null;
  part_b: boolean | null;
  part_b_immunosuppressive_only: boolean | null;
  may_buy_part_a_after_work: boolean | null;
}

export interface MspPersonRequest {
  ref: string;
  given_name: string;
  family_name: string;
  birth_date: string;
  citizenship_status: string;
  disabled: boolean;
  applying: boolean;
  medicare: MedicareRequest;
}

export interface MspApplicationRequest {
  application_date: string;
  applicant: string;
  /** The applicant, and their spouse if they live together. */
  people: MspPersonRequest[];
  spouse: string | null;
  income: {
    person: string;
    type: string;
    amount: string;
    frequency: string;
    hours_per_week?: string;
    business_expenses?: string;
  }[];
  resources: { owners: string[]; type: string; value: string }[];
  extra_help_filed_on: string | null;
  objected_to_msp_application: boolean | null;
  submission_key: string;
}

/** Records the application. A retry with the same key returns the one already recorded. */
export const createMspApplication = (
  body: MspApplicationRequest,
  token: string,
): Promise<SnapApplicationCreated> => apiPost('/v1/msp/applications', body, token);
