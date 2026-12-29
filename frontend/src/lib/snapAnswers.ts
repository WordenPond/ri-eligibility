/** Typed client for recording answers and proof: docs/architecture/snap-answers.md. */
import { apiGet, apiPost } from './api';
import type { Value } from './determinations';
import type { Checked } from './medicaidChecks';

export type SnapCheck = 'income' | 'status';

/** Requests about one person. */
export const PERSON_REQUESTS = [
  'identity',
  'birth-date',
  'home',
  'living-situation',
  'lives-together',
  'eats-together',
  'ssn',
  'immigration-status',
  'immigration-history',
  'status-declined',
  'disability-benefits',
  'disqualifications',
  'student-status',
  'work-status',
  'ri-works-coverage',
] as const;
/** Requests about the household, or about two of its people. */
export const HOUSEHOLD_REQUESTS = [
  'household',
  'energy-assistance',
  'heating-or-cooling',
  'relationships',
  'interview',
] as const;
/** Requests about one income, bill or resource. Without a record, they add one (#182). */
export const RECORD_REQUESTS = ['income', 'expenses', 'resources'] as const;

export type RequestName =
  | (typeof PERSON_REQUESTS)[number]
  | (typeof HOUSEHOLD_REQUESTS)[number]
  | (typeof RECORD_REQUESTS)[number];

/** Kinds of record that no request of their own corrects. */
export const OTHER_KINDS = [
  'stay',
  'disability-finding',
  'pregnancy',
  'job',
  'resource-ownership',
  // Shown only in a person's case view.
  'medicare',
  'level-of-care',
  'asset-transfer',
  'community-engagement',
  'community-engagement-exclusion',
  'death',
] as const;
export type RecordKind = RequestName | (typeof OTHER_KINDS)[number];

/** Who or what can prove or contradict something. Never the IRS: that is federal tax information. */
export const PROOFS = [
  'document',
  'caseworker',
  'collateral_contact',
  'fdsh_ssa',
  'fdsh_vlp',
  'work_number',
  'swica',
  'ssa_sves',
  'ui_agency',
  'tanf_agency',
] as const;

/** What can be done with a record as it is. */
export const PROOF_ACTIONS = ['verify', 'contradict', 'rule-out', 'uscis-check'] as const;
export type ProofAction = (typeof PROOF_ACTIONS)[number];
export type RecordAction = 'answer' | ProofAction;

export interface AnswerWith {
  request: RequestName;
  /** Null for a request about the household. */
  person_id: string | null;
  /** Null when there is no record to correct yet. */
  record_id: string | null;
}

/** The fields of a request. Null means that nobody knows. */
export type Answers = Record<string, Value>;

export interface SnapRecord {
  /** The `fact_id` of a determination. It stays the same when the record is corrected. */
  record_id: string;
  version: string;
  kind: RecordKind;
  person_id: string | null;
  answers: Answers;
  source: string;
  reported_on: string | null;
  verification: string;
  /** Answers on a verified record that a decision takes on the household's word. */
  without_proof: string[];
  /** Answers that are proved already on a record that is not verified as a whole. */
  proved: string[];
  contradicted_by: string | null;
  contradicted_on: string | null;
  valid_from: string;
  valid_to: string | null;
  /** Whether a decision on this application reads it. */
  counts: boolean;
  actions: RecordAction[];
}

export interface SnapRecords {
  records: SnapRecord[];
  latest_determination_id: string | null;
}

export interface AnswerBody {
  answers: Answers;
  source: string;
  reported_on: string;
  verified: boolean;
  version: string | null;
  changed_on?: string;
  /** Only when the worker chose to have decisions wait for the proof of this answer too. */
  wait_for_proof?: true;
}

const base = (applicationId: string) =>
  `/v1/snap/applications/${encodeURIComponent(applicationId)}`;

/** What a decision would read: true on the application date, or on `on`, a later day. */
export const getRecords = (
  applicationId: string,
  token: string,
  on?: string,
): Promise<SnapRecords> =>
  apiGet(
    `${base(applicationId)}/records${on ? `?on=${encodeURIComponent(on)}` : ''}`,
    undefined,
    token,
  );

const isOneOf = <T extends string>(list: readonly T[], name: string): name is T =>
  (list as readonly string[]).includes(name);

export const isAboutPerson = (name: string) => isOneOf(PERSON_REQUESTS, name);

/** Where an answer goes: a person, the household, or one income, bill or resource. */
function pathOf({ request, person_id, record_id }: AnswerWith): string {
  if (isOneOf(PERSON_REQUESTS, request)) return `people/${person_id}/${request}`;
  // Without a record, it adds one.
  return isOneOf(RECORD_REQUESTS, request) && record_id ? `${request}/${record_id}` : request;
}

/** Records an answer, and gives back the records it touched. */
export const recordAnswer = (
  applicationId: string,
  to: AnswerWith,
  body: AnswerBody,
  token: string,
): Promise<{ records: SnapRecord[] }> =>
  apiPost(`${base(applicationId)}/${pathOf(to)}`, body, token);

/** Asks the electronic sources about everyone on the application (#43). Counts only: what was
 * found is in the records, which have to be read again. */
export const runSnapCheck = (
  applicationId: string,
  check: SnapCheck,
  token: string,
): Promise<Checked> => apiPost(`${base(applicationId)}/${check}-check`, {}, token);

/** Records proof of a record, or what speaks against it. */
export const recordProof = (
  applicationId: string,
  recordId: string,
  action: ProofAction,
  body: Record<string, string>,
  token: string,
): Promise<{ records: SnapRecord[] }> =>
  apiPost(`${base(applicationId)}/records/${encodeURIComponent(recordId)}/${action}`, body, token);

/** Ends an income, a bill or a resource from `ended_on`, the first day it was no longer so. */
export const endRecord = (
  applicationId: string,
  request: (typeof RECORD_REQUESTS)[number],
  recordId: string,
  body: { version: string; ended_on: string; reported_on: string },
  token: string,
): Promise<{ records: SnapRecord[] }> =>
  apiPost(`${base(applicationId)}/${request}/${encodeURIComponent(recordId)}/end`, body, token);

/** Someone who joined the household after it applied (#182). */
export interface Joined {
  person_id: string;
  given_name: string | null;
  family_name: string | null;
  birth_date: string | null;
  since: string;
  reported_on: string;
}

export interface JoinedBody {
  given_name: string;
  family_name: string;
  birth_date: string;
  citizenship_status: string;
  disabled: boolean;
  eats_together: boolean;
  since: string;
  reported_on: string;
}

export const getJoined = (applicationId: string, token: string): Promise<{ joined: Joined[] }> =>
  apiGet(`${base(applicationId)}/joined`, undefined, token);

export const recordJoined = (
  applicationId: string,
  body: JoinedBody,
  token: string,
): Promise<{ person_id: string }> => apiPost(`${base(applicationId)}/joined`, body, token);
