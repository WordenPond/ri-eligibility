/** What a worker records about a person for the T-MSIS Eligible file (#50): their Medicare
 * number, addresses, and facts beyond eligibility. docs/architecture/tmsis.md */
import { apiGet, apiPost, apiPut } from './api';

export type Source = 'self_attested' | 'document' | 'caseworker';
export const SOURCES: readonly Source[] = ['document', 'self_attested', 'caseworker'];

const person = (personId: string) => `/v1/people/${encodeURIComponent(personId)}`;

// -- Medicare number ------------------------------------------------------------------------

export type MedicareSource = 'document' | 'cms_mma' | 'self_attested';
export const MEDICARE_SOURCES: readonly MedicareSource[] = ['document', 'cms_mma', 'self_attested'];

/** Recorded, never returned: what comes back is only whether it changed and is verified. */
export const recordMedicareNumber = (
  personId: string,
  body: { number: string; source: MedicareSource },
  token: string,
): Promise<{ changed: boolean; verified: boolean }> =>
  apiPut(`${person(personId)}/medicare-number`, body, token);

// -- sex at birth --------------------------------------------------------------------------

export const SEXES_AT_BIRTH = ['female', 'male', 'unknown'] as const;
export type SexAtBirth = (typeof SEXES_AT_BIRTH)[number];

/** Recorded, never returned (#51): it sets a health plan's pay level in the 834 file. */
export const recordSexAtBirth = (
  personId: string,
  body: { sex_at_birth: SexAtBirth; source: Source },
  token: string,
): Promise<void> => apiPut(`${person(personId)}/sex-at-birth`, body, token);

// -- addresses ------------------------------------------------------------------------------

export const RESIDENCE_KINDS = ['home', 'temporary', 'mailing'] as const;
export type ResidenceKind = (typeof RESIDENCE_KINDS)[number];
export const LIVING_ARRANGEMENTS = [
  'private_residence',
  'nursing_facility',
  'icf_iid',
  'assisted_living',
  'group_home',
  'hospital',
  'shelter',
  'homeless',
  'incarcerated',
  'other',
] as const;

export interface ResidenceAddress {
  line1: string;
  line2?: string | null;
  city: string;
  state: string;
  zip5: string;
  zip4?: string | null;
}

export interface Residence {
  id: string;
  kind: ResidenceKind;
  living_arrangement: string;
  address: ResidenceAddress | null;
  valid_from: string | null;
  /** The first day it no longer holds; null while it does. */
  valid_to: string | null;
}

export interface ResidenceIn {
  kind: ResidenceKind;
  living_arrangement: string;
  address: ResidenceAddress | null;
  valid_from: string;
  source: Source;
}

export const listResidences = (
  personId: string,
  token: string,
): Promise<{ residences: Residence[] }> =>
  apiGet(`${person(personId)}/residences`, undefined, token);

export const recordResidence = (
  personId: string,
  body: ResidenceIn,
  token: string,
): Promise<Residence> => apiPost(`${person(personId)}/residences`, body, token);

// -- facts ----------------------------------------------------------------------------------

export const FACT_CODES = [
  'phone',
  'race_ethnicity',
  'functional_disability',
  'rhp_category',
  'managed_care_enrollment',
  'health_home',
  'pharmacy_lock_in',
  'money_follows_the_person',
  'demonstration_1115a',
  'hcbs_condition',
] as const;
export type FactCode = (typeof FACT_CODES)[number];

export type Attributes = Record<string, string | boolean | string[]>;

export interface PersonFact {
  lineage_id: string;
  attributes: Attributes;
  valid_from: string | null;
  valid_to: string | null;
}

export interface PersonFactIn {
  attributes: Attributes;
  valid_from: string;
  valid_to?: string | null;
  source: Source;
}

const facts = (personId: string, code: FactCode) =>
  `${person(personId)}/facts/${encodeURIComponent(code)}`;

export const listFacts = (
  personId: string,
  code: FactCode,
  token: string,
): Promise<{ facts: PersonFact[] }> => apiGet(facts(personId, code), undefined, token);

export const recordFact = (
  personId: string,
  code: FactCode,
  body: PersonFactIn,
  token: string,
): Promise<PersonFact> => apiPost(facts(personId, code), body, token);

export const endFact = (
  personId: string,
  code: FactCode,
  lineageId: string,
  body: { ended_on: string; attributes?: Attributes },
  token: string,
): Promise<void> =>
  apiPost(`${facts(personId, code)}/${encodeURIComponent(lineageId)}/end`, body, token);
