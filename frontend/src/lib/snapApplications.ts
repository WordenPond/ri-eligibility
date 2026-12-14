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
export type RelationshipKind = (typeof RELATIONSHIP_KINDS)[number];
export type IncomeType = (typeof INCOME_TYPES)[number];
export type ExpenseType = (typeof EXPENSE_TYPES)[number];
export type ResourceType = (typeof RESOURCE_TYPES)[number];
export type Frequency = (typeof FREQUENCIES)[number];
export type IncomeFrequency = (typeof INCOME_FREQUENCIES)[number];

/** A person in the request, named by the client (`p1`, `p2`); the server assigns the real id. */
export type PersonRef = string;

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
    citizenship_status: CitizenshipStatus;
    disabled: boolean;
  }[];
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
  }[];
  expenses: { type: ExpenseType; amount: string; frequency: Frequency; paid_by: PersonRef }[];
  resources: { owner: PersonRef; type: ResourceType; value: string }[];
}

export interface SnapApplicationCreated {
  application_id: string;
  people: { ref: PersonRef; person_id: string }[];
}

export const createSnapApplication = (
  request: SnapApplicationRequest,
  token: string,
): Promise<SnapApplicationCreated> => apiPost('/v1/snap/applications', request, token);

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
  const query = params.toString();
  return apiGet(`/v1/snap/applications${query ? `?${query}` : ''}`, undefined, token);
};
