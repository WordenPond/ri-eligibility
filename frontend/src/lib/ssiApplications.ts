/**
 * Typed client for the Medicaid applications, each a program of its own (`kind`): those decided by
 * the SSI method, which are Medicare Savings Programs (docs/architecture/msp-application.md),
 * Medicaid for elders and adults with disabilities (ead-application.md) and long-term services and
 * supports (ltss-application.md), and MAGI Medicaid (magi-application.md). They share their reads,
 * how they are decided and their pages; what each adds is here.
 */
import type { Signed } from './signedForms';
import { apiGet, apiPost } from './api';
import type { Determination, Outcome } from './determinations';
import { INCOME_FREQUENCIES, INCOME_TYPES, type SnapApplicationCreated } from './snapApplications';

/** Those with an application form of their own, for the applicant and their spouse. */
export type SsiKind = 'msp' | 'ead' | 'ltss';
export type MedicaidKind = SsiKind | 'magi';

/** Where each kind is, in the API and on screen, and the rules that decide it. */
export const PROGRAMS: Record<
  MedicaidKind,
  { api: string; path: string; apply: string; rule: string }
> = {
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
  ltss: {
    api: '/v1/ltss/applications',
    path: '/ltss/applications',
    apply: '/ltss/apply',
    rule: 'ltss.application',
  },
  magi: {
    api: '/v1/magi/applications',
    path: '/magi/applications',
    apply: '/apply', // the one application, for several programs (one-application.md)
    rule: 'magi.application',
  },
};
export const MEDICAID_KINDS = Object.keys(PROGRAMS) as MedicaidKind[];
export const SSI_KINDS: SsiKind[] = ['msp', 'ead', 'ltss'];

/** The kind a determination is of, by the rule that made it; null for another program. */
export const kindOfRule = (rule: string): MedicaidKind | null =>
  MEDICAID_KINDS.find((kind) => PROGRAMS[kind].rule === rule) ?? null;

/** The groups an MSP decision can place a month in, best first. */
export const MSP_GROUPS = ['qmb', 'slmb', 'qi', 'qdwi'] as const;
export type MspGroup = (typeof MSP_GROUPS)[number];
/** The MAGI coverage groups, in the order someone is placed in them (`GROUPS`,
 * app/rules/programs/magi/coverage.py). */
export const MAGI_GROUPS = [
  'child',
  'pregnant',
  'parent_caretaker_1931',
  'other_parent_caretaker',
  'expansion_adult',
] as const;
export type MagiGroup = (typeof MAGI_GROUPS)[number];
/** What a decision that passes makes someone eligible for. */
export type EligibilityGroup = MspGroup | 'ead' | 'ltss' | MagiGroup;

/** Every reason code a decision of each kind can give, with the resource test they all apply and
 * the renewal form they all ask for (#45). Each has words under `explain.reasons` in both
 * languages. */
export const REASONS: Record<MedicaidKind, readonly string[]> = {
  msp: [
    'MSP-NO-MEDICARE',
    'MSP-INCOME-OVER',
    'MSP-OTHER-MEDICAID',
    'MSP-QI-CLOSED',
    'MSP-NOT-THIS-MONTH',
    'ABD-RES-OVER',
    'MEDICAID-RENEWAL-NOT-ANSWERED',
  ],
  ead: [
    'EAD-NOT-AGED-BLIND-DISABLED',
    'EAD-RECEIVES-SSI',
    'EAD-INCOME-OVER',
    'EAD-NOT-THIS-MONTH',
    'ABD-RES-OVER',
    'MEDICAID-RENEWAL-NOT-ANSWERED',
  ],
  ltss: [
    'LTSS-NO-LEVEL-OF-CARE',
    'LTSS-INCOME-OVER',
    'MN-SPENDDOWN-NOT-MET',
    'LTSS-TRANSFER-PENALTY',
    'LTSS-IN-PENALTY',
    'LTSS-NOT-THIS-MONTH',
    'ABD-RES-OVER',
    'MEDICAID-RENEWAL-NOT-ANSWERED',
  ],
  magi: [
    'MAGI-NO-GROUP',
    'MAGI-INCOME-OVER',
    'MAGI-INCOME-NOT-COMPATIBLE',
    'MAGI-INCOME-NOT-VERIFIED',
    'MAGI-IMMIGRATION-STATUS',
    'MAGI-FIVE-YEAR-WAIT',
    'MAGI-STATUS-NOT-VERIFIED',
    'MAGI-CE-NOT-MET',
    'MAGI-CE-NOT-ANSWERED',
    'MAGI-CE-NOT-SHOWN',
    'MEDICAID-RENEWAL-NOT-ANSWERED',
  ],
};

/** What `msp.application`, `abd.ead_application`, `ltss.application` and `magi.application`
 * concluded. A value is left out when it isn't known or doesn't apply. */
export interface SsiValues {
  msp_group?: MspGroup | null;
  eligible_groups?: (MspGroup | MagiGroup)[];
  undecided_groups?: MspGroup[];
  countable_income?: string;
  ead_income_limit?: string;
  /** LTSS: the last day of a penalty for transferred assets, if there is one. */
  penalty_end?: string | null;
  /** LTSS: what the applicant pays toward their care in the month, beside the decision. */
  patient_share?: string | null;
  medical_expenses_carried_forward?: string | null;
  /** For a month before the application: how many months before. */
  months_before_application?: number;
  coverage_group?: MagiGroup | null;
  /** Its notice is a renewal form (#45), and the last day to send it back, once one was given. */
  renewal_form_asked?: boolean;
  renewal_respond_by?: string | null;
  /** MAGI: the last day to send proof of income, and to prove a status covered meanwhile. */
  documents_due?: string | null;
  reasonable_opportunity_ends?: string | null;
  /** MAGI from 2027 on, for the adult group (community-engagement.md): what was found, for which
   * months, why it doesn't apply, and the last day to answer the notice. */
  community_engagement?: string | null;
  community_engagement_months?: string[];
  community_engagement_excluded_as?: string[] | null;
  community_engagement_due?: string | null;
  /** Its notice asks to show community engagement: the notice of noncompliance. */
  community_engagement_asked?: boolean;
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
  kind: MedicaidKind,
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

/** Someone on the application, in the order listed. Nobody decides about someone who isn't
 * applying. */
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

const one = (kind: MedicaidKind, id: string) => `${PROGRAMS[kind].api}/${encodeURIComponent(id)}`;

export const getApplication = (
  kind: MedicaidKind,
  id: string,
  token: string,
): Promise<SsiApplication> => apiGet(one(kind, id), undefined, token);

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
  kind: MedicaidKind,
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
 * applying, and records the result. `receivedOn`: deciding again a renewal that ended because
 * its form was not sent, the day the form came (#45). */
export const decideApplication = (
  kind: MedicaidKind,
  id: string,
  month: string | null,
  token: string,
  receivedOn: string | null = null,
): Promise<SsiDecided> =>
  apiPost(
    `${one(kind, id)}/determine`,
    { ...(month ? { month } : {}), ...(receivedOn ? { received_on: receivedOn } : {}) },
    token,
  );

/** How many months either side of the application can be picked. The rules say which of them a
 * group can cover (MSP-NOT-THIS-MONTH, EAD-NOT-THIS-MONTH), so this only keeps the list short. */
const MONTHS_AROUND = 12;

/** The first days of the months around the application's, as YYYY-MM-DD, without its own. They
 * reach as far past `today`, so a renewal can be decided however long ago the application was. A
 * MAGI application doesn't ask about the months before it (magi-application.md), so none is
 * offered. */
export function monthsAround(kind: MedicaidKind, applied: string, today: string): string[] {
  const [year, month] = applied.split('-').map(Number) as [number, number];
  const [thisYear, thisMonth] = today.split('-').map(Number) as [number, number];
  const since = Math.max(0, (thisYear - year) * 12 + thisMonth - month);
  const before = kind === 'magi' ? 0 : MONTHS_AROUND;
  return Array.from({ length: before + since + MONTHS_AROUND + 1 }, (_, n) =>
    new Date(Date.UTC(year, month - 1 - before + n, 1)).toISOString().slice(0, 10),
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

/** Long-term services and supports: where care is given, and the level the State found
 * (`CareSetting`, app/rules/programs/ltss/transfers.py; `LevelOfCare`, eligibility.py). */
export const CARE_SETTINGS = [
  'nursing_facility',
  'icf_idd',
  'long_term_hospital',
  'home_and_community',
] as const;
export type CareSetting = (typeof CARE_SETTINGS)[number];
export const LEVELS_OF_CARE = [
  'highest',
  'high',
  'preventive',
  'icf_iid',
  'long_term_hospital',
] as const;
export type LevelOfCare = (typeof LEVELS_OF_CARE)[number];
/** BHDDH assesses the ICF/IID level, and EOHHS the others (210-RICR-50-00-1 section 1.8). */
export const assessedBy = (level: LevelOfCare): 'eohhs' | 'bhddh' =>
  level === 'icf_iid' ? 'bhddh' : 'eohhs';

/** Why a transfer for less than its value causes no penalty (`TransferExemption`). */
export const TRANSFER_EXEMPTIONS = [
  'home_to_spouse',
  'home_to_child_under_21',
  'home_to_blind_or_disabled_child',
  'home_to_sibling_with_equity',
  'home_to_caregiver_child',
  'to_spouse',
  'to_blind_or_disabled_child',
  'trust_for_disabled_under_65',
  'intended_fair_value',
  'not_to_qualify',
] as const;

/** The costs of a home (`SHELTER_EXPENSE_TYPES`), and the applicant's health insurance. */
export const HOME_COSTS = [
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
] as const;
export const HEALTH_INSURANCE = 'health_insurance_premium';

/** Special needs, monthly (`SpecialIn`, 210-RICR-50-00-8 section 8.6(A)(2)). */
export const SPECIAL_NEEDS = [
  'therapeutic_earnings',
  'therapeutic_deductions',
  'guardianship',
  'guardianship_legal',
  'guardian_ad_litem',
  'settlement_legal_fee',
  'settlement',
  'ordered',
] as const;
export type SpecialNeed = (typeof SPECIAL_NEEDS)[number];

export interface ShareRequest {
  living: 'own' | 'anothers' | 'assisted_living' | null;
  double_room: boolean | null;
  ssi_1619b: boolean;
  dependent_family: boolean;
  facility: { name: string; admitted_on: string; npi?: string } | null;
  expenses: { person: string; type: string; amount: string }[];
  spousal_allowance_ordered: string | null;
  special: Partial<Record<SpecialNeed, string>> | null;
  home: { return_certified: boolean; someone_at_home: boolean } | null;
}

/** What an LTSS application adds to the others. */
export interface LtssRequest {
  setting: CareSetting;
  level_of_care: {
    level: LevelOfCare;
    assessed_by: 'eohhs' | 'bhddh';
    assessed_on: string | null;
  } | null;
  /** Null: the applicant can't say yet, and is asked later. */
  medical_expenses: string | null;
  transfers:
    | {
        by: string;
        transferred_on: string;
        equity_value: string;
        received?: string;
        returned?: string;
        exemption?: string;
      }[]
    | null;
  retroactive_from: string | null;
  share: ShareRequest | null;
}

/** Null: nobody said. The decision asks for it then. */
export interface MedicareRequest {
  part_a: 'premium_free' | 'bought' | 'none' | null;
  part_b: boolean | null;
  part_b_immunosuppressive_only: boolean | null;
  may_buy_part_a_after_work: boolean | null;
}

/** A citizenship or immigration status; the rest is asked only of someone who isn't a citizen. */
export interface StatusSaid {
  citizenship_status: string;
  status_since?: string;
  prior_status?: string;
  military_connection?: boolean;
}

/** The status is left out for someone who isn't applying (42 CFR 435.907(e)). */
export interface SsiPersonRequest extends Partial<StatusSaid> {
  ref: string;
  given_name: string;
  family_name: string;
  birth_date: string;
  disabled: boolean;
  applying: boolean;
  /** MSP only. */
  medicare?: MedicareRequest;
  /** EAD only: up to one of each type. */
  findings?: { type: FindingType; found_by: FindingSource }[];
}

export interface SsiApplicationRequest extends Partial<LtssRequest> {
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
  /** LTSS only: the applicant's Part A and Part B. */
  medicare?: { part_a: MedicareRequest['part_a']; part_b: boolean | null };
  signed?: Signed;
  submission_key: string;
}

/** Records the application. A retry with the same key returns the one already recorded. */
export const createApplication = (
  kind: MedicaidKind,
  body: SsiApplicationRequest,
  token: string,
): Promise<SnapApplicationCreated> => apiPost(PROGRAMS[kind].api, body, token);

// -- answers after filing (MSP; docs/architecture/msp-application.md#answers-after-filing) ----

/** How the worker knows: what the person said, a document seen, or CMS's Medicare data. */
export const MEDICARE_PROOFS = ['self_attested', 'document', 'cms_data'] as const;
export type MedicareProof = (typeof MEDICARE_PROOFS)[number];
export const FIGURES_PROOFS = ['self_attested', 'document'] as const;
export type FiguresProof = (typeof FIGURES_PROOFS)[number];

/** What a decision reads about one person's Medicare. Null: unanswered. */
export interface MspPersonAnswers extends MedicareRequest {
  person_id: string;
  ref: string;
  applying: boolean;
}

export interface MspAnswers {
  application_id: string;
  /** False only for an application filed without its income and resources. */
  figures_reported: boolean;
  people: MspPersonAnswers[];
}

/** Only the answers given are recorded. */
export type MedicareAnswersRequest = Partial<MedicareRequest> & { proof: MedicareProof };

export interface FiguresRequest {
  income: SsiApplicationRequest['income'];
  resources: SsiApplicationRequest['resources'];
  proof: FiguresProof;
}

const answersPath = (id: string) => `${one('msp', id)}/answers`;

export const getMspAnswers = (id: string, token: string): Promise<MspAnswers> =>
  apiGet(answersPath(id), undefined, token);

/** Records one person's Medicare answers, and returns what is on record then. */
export const answerMedicare = (
  id: string,
  person: string,
  body: MedicareAnswersRequest,
  token: string,
): Promise<MspAnswers> =>
  apiPost(`${one('msp', id)}/people/${encodeURIComponent(person)}/medicare`, body, token);

/** What a decision reads about an applicant's long-term care. Null: unanswered
 * (docs/architecture/ltss-application.md#answers-after-filing). */
export interface LtssAnswers {
  application_id: string;
  applicant: string;
  spouse: 'at_home' | 'applying' | null;
  people: { ref: string; person_id: string }[];
  setting: CareSetting;
  level_of_care: LevelOfCare | null;
  level_verified: boolean;
  part_a: MedicareRequest['part_a'];
  part_b: boolean | null;
  medical_expenses: string | null;
  transfers:
    | {
        id: string;
        by: string;
        transferred_on: string;
        equity_value: string;
        exemption: string | null;
        exemption_verified: boolean;
      }[]
    | null;
  share_answered: boolean;
}

export type LtssAnswersRequest = Partial<Omit<LtssRequest, 'retroactive_from'>> &
  Partial<Pick<MedicareRequest, 'part_a' | 'part_b'>> & {
    exemptions?: { transfer: string; exemption: string | null }[];
    proof: FiguresProof;
  };

export const getLtssAnswers = (id: string, token: string): Promise<LtssAnswers> =>
  apiGet(`${one('ltss', id)}/answers`, undefined, token);

/** Records the answers given, and returns what is on record then. */
export const answerLtss = (
  id: string,
  body: LtssAnswersRequest,
  token: string,
): Promise<LtssAnswers> => apiPost(`${one('ltss', id)}/answers`, body, token);

/** Records the income and resources of an application filed without them. */
export const answerFigures = (
  id: string,
  body: FiguresRequest,
  token: string,
): Promise<MspAnswers> => apiPost(`${one('msp', id)}/figures`, body, token);
