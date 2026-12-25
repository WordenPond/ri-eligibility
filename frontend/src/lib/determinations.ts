/** Typed client for determinations and their notices: docs/architecture/snap-result-view.md. */
import { apiGet, apiPost } from './api';
import type { SsiValues } from './ssiApplications';
import type { AnswerWith, RecordAction } from './snapAnswers';

export type Outcome = 'pass' | 'fail' | 'unknown' | 'pending_verification';

/** A value as a rule read or worked it out. Amounts are decimal strings, dates are YYYY-MM-DD. */
export type Value = null | boolean | number | string | Value[] | { [field: string]: Value };

export interface Source {
  source: string;
  url: string;
}

export interface TraceInput {
  name: string;
  value: Value;
  source: string;
  /** Null when nothing has to be verified, or when the value was worked out. */
  verification: string | null;
  /** Whether the rule needs it verified before it can decide. */
  verify: boolean;
  /** The evidence it was read from. */
  fact_id: string | null;
}

/** A policy figure: the value in force on the date the rule went by. */
export interface TraceFigure {
  parameter_id: string;
  description: string;
  unit: string;
  /** The first day it was in force. */
  start: string;
  value: Value;
  citation: Source;
  /** `llm-draft` until a person has reviewed it. */
  provenance: string;
}

/** One step of the explanation. Steps of a rule carry it; the others are the tests inside. */
export interface TraceStep {
  label: string;
  outcome: Outcome;
  reason_code: string | null;
  detail: string | null;
  rule: { id: string; version: number; citation: Source; on: string } | null;
  inputs: TraceInput[];
  parameters: TraceFigure[];
  children: TraceStep[];
}

export interface OpenFact {
  fact: string;
  person: string | null;
  /** The evidence to verify or complete; null when nothing is on record. */
  fact_id: string | null;
  /** The requests that can record or correct the answer, the usual one first. */
  answer_with: AnswerWith[];
  /** What can be done with the record `fact_id` as it is. */
  record_actions: RecordAction[];
  /** True for what nothing can record yet (#148). */
  not_recordable_yet: boolean;
}

export type Role = 'member' | 'excluded_full' | 'excluded_prorate' | 'nonmember';

/** What the rule concluded. A value is left out when it isn't known or doesn't apply. */
export interface SnapValues {
  household?: string[];
  member_roles?: Record<string, Role>;
  ineligible_members?: Record<string, string[]>;
  members_until?: Record<string, string>;
  snap_household_size?: number;
  gross_income?: string;
  net_income?: string;
  monthly_allotment?: string;
  initial_month_allotment?: string;
  issued_with_next_month?: boolean;
  monthly_allotment_without_unverified?: string;
  monthly_allotment_if_verified?: string;
  certification_months?: number;
  certification_start?: string;
  certification_end?: string;
  interim_report_month?: string | null;
  report_income_over?: string | null;
  expedited?: boolean;
  benefits_due_by?: string;
  /** Only if it was approved before everything is verified: by when the rest has to be. */
  postponed_proof_due_by?: string;
  /** What each choice would bring, if the household can include a foster child or a boarder. */
  household_choices?: HouseholdChoice[];
}

export interface HouseholdChoice {
  /** Person ids. Empty: nobody else. */
  included: string[];
  outcome: Outcome;
  monthly_allotment: string | null;
}

export interface Determination {
  determination_id: string;
  application_id: string;
  /** `snap`, or `msp` for a Medicare Savings Program; the page to show it depends on it. */
  program: string;
  rule_id: string;
  rule_version: number;
  dates: { application_date: string; benefit_month: string };
  created_at: string;
  outcome: Outcome;
  reason_codes: string[];
  /** What the rule concluded: SNAP's or, for the programs counted by the SSI method, `SsiValues`. */
  values: SnapValues & SsiValues;
  facts_needed: OpenFact[];
  facts_to_verify: OpenFact[];
  /** Not verified and not counted, but with proof the decision would be the same. */
  facts_without_effect: OpenFact[];
  trace: TraceStep;
  /** Whether it was made in DEMO MODE, with a figure that nobody had reviewed. */
  demo: boolean;
  /** The ids of those figures, also of any that the trace does not show. */
  draft_parameters: string[];
}

/** Decides the application from the evidence on record, and records the result. `month` is the
 * first day of a later month of the certification period; null is the month of application. */
export const decideSnapApplication = (
  applicationId: string,
  leaveOutUnverified: boolean,
  month: string | null,
  token: string,
): Promise<Determination> =>
  apiPost(
    `/v1/snap/applications/${encodeURIComponent(applicationId)}/determine`,
    { leave_out_unverified: leaveOutUnverified, ...(month && { month }) },
    token,
  );

/** A worker confirms that the household caused the delay (#159). Denied for what it did not give,
 * or approved on the rest if that is enough. */
export const denyForMissingProof = (applicationId: string, token: string): Promise<Determination> =>
  apiPost(
    `/v1/snap/applications/${encodeURIComponent(applicationId)}/deny-for-missing-proof`,
    {},
    token,
  );

/** A worker confirms that the household missed its interview and did not get in touch after (#45;
 * 7 CFR 273.2(g)(3)). Denied for it. */
export const denyForMissedInterview = (
  applicationId: string,
  token: string,
): Promise<Determination> =>
  apiPost(
    `/v1/snap/applications/${encodeURIComponent(applicationId)}/deny-for-missed-interview`,
    {},
    token,
  );

export const getDetermination = (id: string, token: string): Promise<Determination> =>
  apiGet(`/v1/determinations/${encodeURIComponent(id)}`, undefined, token);

/** As little as a worker needs to pick the right decision: date and outcome, newest first. */
export interface SnapDeterminationSummary {
  determination_id: string;
  created_at: string;
  outcome: Outcome;
  demo: boolean;
}

export const listDeterminations = (
  applicationId: string,
  token: string,
): Promise<SnapDeterminationSummary[]> =>
  apiGet(
    `/v1/snap/applications/${encodeURIComponent(applicationId)}/determinations`,
    undefined,
    token,
  );

/** An approval or a denial, or what a later decision on the application changes. */
export type NoticeKind =
  | 'approval'
  | 'denial'
  | 'reduction'
  | 'termination'
  | 'change'
  | 'pending'
  | 'renewal'
  | 'expiration'
  | 'missed_interview'
  | 'migrant_reminder'
  /** About a fair hearing (#47): the day it is set for, or how it ended. */
  | 'hearing';

export interface Notice {
  kind: NoticeKind;
  /** From when benefits change (YYYY-MM-DD), if the notice is about that. */
  effective_on: string | null;
  /** Whether nothing changes until the household was given this notice. */
  waits: boolean;
  language: string;
  dated: string;
  addressee: string;
  title: string;
  /** Whether the decision or the notice uses a figure that nobody had reviewed. */
  demo: boolean;
  /** Always shown with the notice. */
  disclaimers: string[];
  sections: {
    id: string;
    heading: string;
    passages: {
      text: string;
      items: string[];
      lines: { label: string; value: string }[];
      sources: Source[];
    }[];
  }[];
  contacts: { label: string; name: string | null; phone: string }[];
  /** The authorized representatives who get a copy (#42; 42 CFR 435.923(b)(3)). */
  copies?: NoticeCopy[];
}

/** An authorized representative who gets a copy of a notice, by their designation. */
export interface NoticeCopy {
  representative: string;
  name: string;
  organization: string | null;
}

/** The notice of a decision, or with `representative` the copy for that representative. */
export const getNotice = (
  id: string,
  language: string,
  token: string,
  representative?: string,
): Promise<Notice> =>
  apiGet(
    `/v1/determinations/${encodeURIComponent(id)}/notice?language=${language}${
      representative ? `&representative=${encodeURIComponent(representative)}` : ''
    }`,
    undefined,
    token,
  );

/** How a household was given a notice. Sending (#44) will add more ways. */
export type DeliveryMethod = 'in_person' | 'by_mail';

/** A record that a household was given a notice (#130). Append-only; the same each time. */
export interface NoticeDelivery {
  id: string;
  determination_id: string;
  language: string;
  /** Which words went out, so what was given stays reproducible. */
  wording_version: number;
  kind: NoticeKind;
  method: DeliveryMethod;
  /** The day the household was given it (YYYY-MM-DD). */
  given_on: string;
  recorded_at: string;
  /** The id of whoever recorded it, never a name. */
  recorded_by: string;
  /** Given as the copy for this authorized representative (#42); null for the household's. */
  representative?: string | null;
}

/** Records that the household was given this notice, in this language, today, and how. */
export const recordNoticeGiven = (
  id: string,
  body: { language: string; method: DeliveryMethod; given_on?: string; representative?: string },
  token: string,
): Promise<NoticeDelivery> =>
  apiPost(`/v1/determinations/${encodeURIComponent(id)}/notice/given`, body, token);

export const getNoticeDeliveries = (id: string, token: string): Promise<NoticeDelivery[]> =>
  apiGet(`/v1/determinations/${encodeURIComponent(id)}/notice/given`, undefined, token);

/** The notice that a SNAP household's certification period ends (#45), dated today. */
export const getExpirationNotice = (
  applicationId: string,
  language: string,
  token: string,
): Promise<Notice> =>
  apiGet(
    `/v1/snap/applications/${encodeURIComponent(applicationId)}/expiration-notice?language=${language}`,
    undefined,
    token,
  );

/** Records that the household was given that notice: only within its window (273.14(b)(1)(i)). */
export const recordExpirationGiven = (
  applicationId: string,
  body: { language: string; method: DeliveryMethod; given_on?: string },
  token: string,
): Promise<NoticeDelivery> =>
  apiPost(
    `/v1/snap/applications/${encodeURIComponent(applicationId)}/expiration-notice/given`,
    body,
    token,
  );

export const getExpirationDeliveries = (
  applicationId: string,
  token: string,
): Promise<NoticeDelivery[]> =>
  apiGet(
    `/v1/snap/applications/${encodeURIComponent(applicationId)}/expiration-notice/given`,
    undefined,
    token,
  );

/** The notice of missed interview (#45; 7 CFR 273.2(e)(3)), dated today. */
export const getMissedInterviewNotice = (
  applicationId: string,
  language: string,
  token: string,
): Promise<Notice> =>
  apiGet(
    `/v1/snap/applications/${encodeURIComponent(applicationId)}/missed-interview-notice?language=${language}`,
    undefined,
    token,
  );

/** Records that the household was given that notice: on or after the interview it missed. */
export const recordMissedInterviewGiven = (
  applicationId: string,
  body: { language: string; method: DeliveryMethod; given_on?: string },
  token: string,
): Promise<NoticeDelivery> =>
  apiPost(
    `/v1/snap/applications/${encodeURIComponent(applicationId)}/missed-interview-notice/given`,
    body,
    token,
  );

export const getMissedInterviewDeliveries = (
  applicationId: string,
  token: string,
): Promise<NoticeDelivery[]> =>
  apiGet(
    `/v1/snap/applications/${encodeURIComponent(applicationId)}/missed-interview-notice/given`,
    undefined,
    token,
  );

/** The mid-certification reminder letter of a household certified as migrant or seasonal
 * farmworkers (#45; 218-RICR-20-00-1 section 1.13.1(A)(1)(e)), dated today. */
export const getMigrantReminder = (
  applicationId: string,
  language: string,
  token: string,
): Promise<Notice> =>
  apiGet(
    `/v1/snap/applications/${encodeURIComponent(applicationId)}/migrant-reminder?language=${language}`,
    undefined,
    token,
  );

/** Records that the household was given that letter: only in the 12th month of its period. */
export const recordMigrantReminderGiven = (
  applicationId: string,
  body: { language: string; method: DeliveryMethod; given_on?: string },
  token: string,
): Promise<NoticeDelivery> =>
  apiPost(
    `/v1/snap/applications/${encodeURIComponent(applicationId)}/migrant-reminder/given`,
    body,
    token,
  );

export const getMigrantReminderDeliveries = (
  applicationId: string,
  token: string,
): Promise<NoticeDelivery[]> =>
  apiGet(
    `/v1/snap/applications/${encodeURIComponent(applicationId)}/migrant-reminder/given`,
    undefined,
    token,
  );
