/** Typed client for one application for several programs (docs/architecture/one-application.md). */
import type { Signed } from './signedForms';
import { apiPost } from './api';
import type { SnapApplicationRequest } from './snapApplications';

// These lists mirror the API's: MedicaidKind and OneRelationship (app/schemas/one_application.py)
// and FilingStatus (app/models/household.py).
export const MEDICAID_KINDS = ['magi', 'ead', 'ltss', 'msp'] as const;
export type MedicaidKind = (typeof MEDICAID_KINDS)[number];
export const ONE_RELATIONSHIP_KINDS = ['spouse', 'parent', 'sibling', 'parental_control'] as const;
export type OneRelationshipKind = (typeof ONE_RELATIONSHIP_KINDS)[number];
export const TAX_ANSWERS = [
  'single',
  'married_filing_jointly',
  'married_filing_separately',
  'head_of_household',
  'qualifying_surviving_spouse',
  'not_filing',
] as const;

type Snap = SnapApplicationRequest;

/** The household once, and who asks for what. An answer left out stays open. */
export interface OneApplicationRequest extends Pick<
  Snap,
  'submission_key' | 'application_date' | 'applicant' | 'living_together'
> {
  people: (Omit<Snap['people'][number], 'student'> & {
    applying_for: MedicaidKind[];
    school?: Snap['people'][number]['student'];
    findings?: { type: 'disabled' | 'blind'; found_by: string }[];
    [answer: string]: unknown;
  })[];
  relationships: { kind: OneRelationshipKind; a: string; b: string }[];
  income: (Snap['income'][number] & { business_expenses?: string })[];
  /** Left out when only MAGI Medicaid, which has no resource test, is asked for. */
  resources?: (Omit<Snap['resources'][number], 'owner'> & { owners: string[]; owed?: string })[];
  signed?: Signed;
  snap?: Pick<Snap, 'purchase_and_prepare_together' | 'expenses' | 'household'>;
}

export interface FiledApplication {
  kind: 'snap' | MedicaidKind;
  application_id: string;
  applicant: string;
  people: string[];
  /** What this program can't count yet, by its place in the request. The application is on file
   * with its date, and waits. */
  waiting: { type: string; loc: (string | number)[]; msg: string }[];
}

export interface FilingCreated {
  filing_id: string;
  people: { ref: string; person_id: string }[];
  applications: FiledApplication[];
}

export const createOneApplication = (
  request: OneApplicationRequest,
  token: string,
): Promise<FilingCreated> => apiPost('/v1/applications', request, token);
