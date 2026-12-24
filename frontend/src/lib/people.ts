/** A person's case view (#48): docs/architecture/case-view.md. */
import { apiGet } from './api';
import type { Outcome } from './determinations';
import type { Answers, RecordKind } from './snapAnswers';
import type { MedicaidKind } from './ssiApplications';

/** Which worker's pages show an application: SNAP's or one of Medicaid's. */
export type ApplicationKind = 'snap' | MedicaidKind;

export interface CaseApplication {
  application_id: string;
  program: string;
  /** null: no page shows it. */
  kind: ApplicationKind | null;
  application_date: string;
  status: 'submitted';
  /** They applied, rather than being on someone else's application. */
  applicant: boolean;
}

/** A period a decision made them eligible for, from `start` until the day before `end`. */
export interface Coverage {
  program: string;
  eligibility_group: string | null;
  start: string;
  end: string | null;
  determination_id: string;
  /** A later decision that cut it short. */
  ended_by_determination_id: string | null;
  /** Medicaid whose period is over goes on while its renewal is not decided (42 CFR 435.930(b)). */
  goes_on: boolean;
}

export interface CaseDetermination {
  determination_id: string;
  application_id: string | null;
  program: string;
  rule_id: string;
  month: string | null;
  created_at: string;
  outcome: Outcome;
  demo: boolean;
  /** false: about someone else, with facts about them in it. */
  about_them: boolean;
}

export interface Case {
  person_id: string;
  given_name: string | null;
  family_name: string | null;
  applications: CaseApplication[];
  coverage: Coverage[];
  determinations: CaseDetermination[];
}

/** A record as it was on file from `recorded_at` until `superseded_at`. */
export interface RecordVersion {
  version: string;
  answers: Answers;
  source: string;
  reported_on: string | null;
  verification: string;
  without_proof: string[];
  proved: { answer: string; source: string; seen_on: string | null }[];
  contradicted_by: string | null;
  contradicted_on: string | null;
  valid_from: string;
  valid_to: string | null;
  recorded_at: string;
  /** Who recorded it: an id, never a name. */
  recorded_by: string | null;
  superseded_at: string | null;
  /** This version says what shows that the record was not so. */
  ruled_out: boolean;
}

export interface RecordHistory {
  record_id: string;
  series_id: string;
  kind: RecordKind;
  person_id: string | null;
  /** false: ruled out or taken back. */
  on_record: boolean;
  /** Oldest first. */
  versions: RecordVersion[];
}

const base = (personId: string) => `/v1/people/${encodeURIComponent(personId)}`;

export const getCase = (personId: string, token: string): Promise<Case> =>
  apiGet(base(personId), undefined, token);

export const getCaseHistory = (
  personId: string,
  token: string,
): Promise<{ records: RecordHistory[] }> => apiGet(`${base(personId)}/history`, undefined, token);
