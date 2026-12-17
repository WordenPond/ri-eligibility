/**
 * Typed client for the applications decided by the SSI method, each a program of its own (`kind`):
 * Medicare Savings Programs (docs/architecture/msp-application.md) and Medicaid for elders and
 * adults with disabilities (ead-application.md). They share their contract, their reads and their
 * pages; what each adds is here.
 */
import { apiGet, apiPost } from './api';
import type { Determination, Outcome } from './determinations';
import { INCOME_FREQUENCIES, INCOME_TYPES, type SnapApplicationCreated } from './snapApplications';

export type SsiKind = 'msp' | 'ead';

/** Where each kind is, in the API and on screen, and the rules that decide it. */
export const PROGRAMS: Record<SsiKind, { api: string; path: string; apply: string; rule: string }> =
  {
    msp: {
      api: '/v1/msp/applications',
      path: '/msp/applications',
      apply: '/msp/apply',
      rule: 'msp.application',
    },
    ead: {
      api: '/v1/ead/applications',
      path: '/ead/applications',
      apply: '/ead/apply',
      rule: 'abd.ead_application',
    },
  };
export const SSI_KINDS = Object.keys(PROGRAMS) as SsiKind[];

/** The kind a determination is of, by the rule that made it; null for another program. */
export const kindOfRule = (rule: string): SsiKind | null =>
  SSI_KINDS.find((kind) => PROGRAMS[kind].rule === rule) ?? null;

/** The groups an MSP decision can place a month in, best first. */
export const MSP_GROUPS = ['qmb', 'slmb', 'qi', 'qdwi'] as const;
export type MspGroup = (typeof MSP_GROUPS)[number];
/** What a decision that passes makes someone eligible for. */
export type EligibilityGroup = MspGroup | 'ead';

/** Every reason code a decision of each kind can give, with the resource test both apply. Each
 * has words under `explain.reasons` in both languages. */
export const REASONS: Record<SsiKind, readonly string[]> = {
  msp: [
    'MSP-NO-MEDICARE',
    'MSP-INCOME-OVER',
    'MSP-OTHER-MEDICAID',
    'MSP-QI-CLOSED',
    'MSP-NOT-THIS-MONTH',
    'ABD-RES-OVER',
  ],
  ead: [
    'EAD-NOT-AGED-BLIND-DISABLED',
    'EAD-RECEIVES-SSI',
    'EAD-INCOME-OVER',
    'EAD-NOT-THIS-MONTH',
    'ABD-RES-OVER',
  ],
};

/** What `msp.application` and `abd.ead_application` concluded. A value is left out when it isn't
 * known or doesn't apply. */
export interface SsiValues {
  msp_group?: MspGroup | null;
  eligible_groups?: MspGroup[];
  undecided_groups?: MspGroup[];
  countable_income?: string;
  ead_income_limit?: string;
  /** For a month before the application: how many months before. */
  months_before_application?: number;
  /** The first day after the period a decision that passes grants. */
  period_end?: string | null;
}

/** As little as a worker needs to pick the right application out of a list. */
export interface SsiApplicationSummary {
  application_id: string;
  application_date: string;
  submitted_at: string;
  status: 'submitted';
  applicant_given_name: string;
  applicant_family_name: string;
  /** Every person applying has a latest decision that passed or failed. */
  decided: boolean;
}

export interface SsiApplicationPage {
  applications: SsiApplicationSummary[];
  page: number;
  page_size: number;
  total: number;
}

export interface SsiListFilter {
  page?: number;
  pageSize?: number;
  filedFrom?: string;
  filedTo?: string;
  decided?: boolean;
}

export const listApplications = (
  kind: SsiKind,
  filter: SsiListFilter,
  token: string,
): Promise<SsiApplicationPage> => {
  const params = new URLSearchParams();
  if (filter.page !== undefined) params.set('page', String(filter.page));
  if (filter.pageSize !== undefined) params.set('page_size', String(filter.pageSize));
  if (filter.filedFrom) params.set('filed_from', filter.filedFrom);
  if (filter.filedTo) params.set('filed_to', filter.filedTo);
  if (filter.decided !== undefined) params.set('decided', String(filter.decided));
  const query = params.toString();
  return apiGet(`${PROGRAMS[kind].api}${query ? `?${query}` : ''}`, undefined, token);
};

/** Someone on the application, in the order listed. A spouse who isn't applying is decided by
 * nobody. */
export interface SsiPerson {
  person_id: string;
  ref: string;
  given_name: string;
  family_name: string;
  applying: boolean;
}

export interface SsiApplication {
  application_id: string;
  application_date: string;
  submitted_at: string;
  status: 'submitted';
  /** The applicant's person id. */
  applicant: string;
  people: SsiPerson[];
}

const one = (kind: SsiKind, id: string) => `${PROGRAMS[kind].api}/${encodeURIComponent(id)}`;

export const getApplication = (kind: SsiKind, id: string, token: string): Promise<SsiApplication> =>
  apiGet(one(kind, id), undefined, token);

/** One decision about one person and one month, newest first. */
export interface SsiDeterminationSummary {
  determination_id: string;
  person_id: string;
  /** The first day of the month decided. */
  month: string | null;
  created_at: string;
  outcome: Outcome;
  demo: boolean;
}

export const listApplicationDeterminations = (
  kind: SsiKind,
  id: string,
  token: string,
): Promise<SsiDeterminationSummary[]> =>
  apiGet(`${one(kind, id)}/determinations`, undefined, token);

/** A period a decision made someone eligible for, from `start` until the day before `end`. */
export interface SsiGranted {
  person_id: string;
  determination_id: string;
  eligibility_group: EligibilityGroup;
  start: string;
  end: string;
}

export interface SsiDecided {
  /** One for each person applying, the applicant first. */
  determinations: Determination[];
  granted: SsiGranted[];
}

/** Decides a month (the first day of it; null is the month of application) for each person
 * applying, and records the result. */
export const decideApplication = (
  kind: SsiKind,
  id: string,
  month: string | null,
  token: string,
): Promise<SsiDecided> => apiPost(`${one(kind, id)}/determine`, month ? { month } : {}, token);

/** How many months either side of the application can be picked. The rules say which of them a
 * group can cover (MSP-NOT-THIS-MONTH, EAD-NOT-THIS-MONTH), so this only keeps the list short. */
const MONTHS_AROUND = 12;

/** The first days of the months around the application's, as YYYY-MM-DD, without its own. */
export function monthsAround(applied: string): string[] {
  const [year, month] = applied.split('-').map(Number) as [number, number];
  return Array.from({ length: 2 * MONTHS_AROUND + 1 }, (_, n) =>
    new Date(Date.UTC(year, month - 1 - MONTHS_AROUND + n, 1)).toISOString().slice(0, 10),
  ).filter((first) => first.slice(0, 7) !== applied.slice(0, 7));
}

/** The people on the application, as the pages name them. */
export const namedPeople = (application: SsiApplication) =>
  application.people.map((p) => ({
    id: p.person_id,
    ref: p.ref,
    given_name: p.given_name,
    family_name: p.family_name,
  }));

// -- filing an application ------------------------------------------------------------------

/** The income the forms take: not yet rent received, lump sums or foster care payments
 * (`NOT_TAKEN`, app/rules/programs/abd/reported.py). */
export const SSI_INCOME_TYPES = INCOME_TYPES.filter(
  (type) => !['rental', 'lump_sum', 'foster_care'].includes(type),
);
/** Pay by the day or once can't be made a month's income yet. */
export const SSI_FREQUENCIES = INCOME_FREQUENCIES.filter(
  (frequency) => !['daily', 'one_time'].includes(frequency),
);

/** Who can find someone blind or disabled, other than the person: `DisabilitySource` without
 * `self_reported` (app/models/status.py). SSA and the State's review team count first. */
export const FINDING_SOURCES = [
  'ssa',
  'state_review_team',
  'railroad_retirement_board',
  'veterans_affairs',
  'physician_statement',
] as const;
export const FINDING_TYPES = ['disabled', 'blind'] as const;
export type FindingSource = (typeof FINDING_SOURCES)[number];
export type FindingType = (typeof FINDING_TYPES)[number];

/** Null: nobody said. The decision asks for it then. */
export interface MedicareRequest {
  part_a: 'premium_free' | 'bought' | 'none' | null;
  part_b: boolean | null;
  part_b_immunosuppressive_only: boolean | null;
  may_buy_part_a_after_work: boolean | null;
}

export interface SsiPersonRequest {
  ref: string;
  given_name: string;
  family_name: string;
  birth_date: string;
  citizenship_status: string;
  disabled: boolean;
  applying: boolean;
  /** MSP only. */
  medicare?: MedicareRequest;
  /** EAD only: up to one of each type. */
  findings?: { type: FindingType; found_by: FindingSource }[];
}

export interface SsiApplicationRequest {
  application_date: string;
  applicant: string;
  /** The applicant, and their spouse if they live together. */
  people: SsiPersonRequest[];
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
  /** MSP only. */
  extra_help_filed_on?: string | null;
  objected_to_msp_application?: boolean | null;
  submission_key: string;
}

/** Records the application. A retry with the same key returns the one already recorded. */
export const createApplication = (
  kind: SsiKind,
  body: SsiApplicationRequest,
  token: string,
): Promise<SnapApplicationCreated> => apiPost(PROGRAMS[kind].api, body, token);
