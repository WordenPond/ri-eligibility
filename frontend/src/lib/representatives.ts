/** Authorized representatives (#42): docs/architecture/authorized-representatives.md. */
import { apiGet, apiPost } from './api';

export type RepresentativeProgram = 'medicaid' | 'snap';
export const REPRESENTATIVE_BASES = [
  'designation',
  'guardianship',
  'power_of_attorney',
  'other_legal_authority',
] as const;
export type RepresentativeBasis = (typeof REPRESENTATIVE_BASES)[number];

/** What a Medicaid representative may do (42 CFR 435.923(b)), and for what a SNAP one acts
 * (7 CFR 273.2(n)(1), (2)). */
export const POWERS = {
  medicaid: ['sign_application', 'renewals', 'notices', 'all_matters'],
  snap: ['for_application', 'for_benefits'],
} as const;
export type Power = (typeof POWERS)[RepresentativeProgram][number];

export interface RepresentativeAddress {
  line1: string;
  line2?: string | null;
  city: string;
  state: string;
  zip5: string;
}

export interface Designation {
  program: RepresentativeProgram;
  name: string;
  organization?: string | null;
  address?: RepresentativeAddress | null;
  basis: RepresentativeBasis;
  signed_on: string;
  sign_application?: boolean;
  renewals?: boolean;
  notices?: boolean;
  all_matters?: boolean;
  provider_or_staff?: boolean;
  confidentiality_affirmed?: boolean;
  for_application?: boolean;
  for_benefits?: boolean;
  agency_employee_or_retailer?: boolean;
  written_approval?: boolean;
}

export interface Representative extends Designation {
  lineage_id: string;
  valid_from: string;
  /** The first day it no longer holds; null while it does. */
  valid_to: string | null;
}

export type RepresentativeIn = Designation & {
  source: 'document' | 'self_attested' | 'caseworker';
  disqualified_for_fraud?: boolean;
};

const url = (personId: string) => `/v1/people/${encodeURIComponent(personId)}/representatives`;

export const listRepresentatives = (
  personId: string,
  token: string,
): Promise<{ representatives: Representative[] }> => apiGet(url(personId), undefined, token);

export const recordRepresentative = (
  personId: string,
  body: RepresentativeIn,
  token: string,
): Promise<Representative> => apiPost(url(personId), body, token);

export const endRepresentative = (
  personId: string,
  lineageId: string,
  endedOn: string,
  token: string,
): Promise<void> =>
  apiPost(`${url(personId)}/${encodeURIComponent(lineageId)}/end`, { ended_on: endedOn }, token);

/** What they may do, in the order the law lists it. */
export const powersOf = (d: Designation): Power[] =>
  POWERS[d.program].filter((power) => d[power as keyof Designation] === true);
