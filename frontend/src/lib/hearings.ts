/** Typed client for fair hearings and appeals (#47): docs/architecture/appeals.md. */
import { apiGet, apiPost } from './api';
import type { DeliveryMethod, Notice, NoticeDelivery } from './determinations';

/** How the household asked for a hearing. */
export type HearingChannel = 'in_person' | 'by_mail' | 'phone' | 'online';

/** What a hearing officer decided. */
export type HearingOutcome =
  | 'upheld'
  | 'reversed'
  | 'modified'
  | 'withdrawn'
  | 'dismissed'
  /** Dismissed because the household did not appear, without good cause. */
  | 'no_show';

export interface HearingRequest {
  id: string;
  program: string;
  person_id: string;
  application_id: string;
  determination_id: string;
  requested_on: string;
  channel: HearingChannel;
  reason: string | null;
  continued_benefits_elected: boolean;
  expedited: boolean;
  created_at: string;
  created_by: string;
}

export interface HearingSchedule {
  id: string;
  hearing_request_id: string;
  scheduled_for: string;
  adjustment_conference: boolean;
  location: string | null;
  /** The household asked for less notice than it has a right to (SNAP; 7 CFR 273.15(l)). */
  less_notice: boolean;
  created_at: string;
  created_by: string;
}

export interface HearingDecision {
  id: string;
  hearing_request_id: string;
  outcome: HearingOutcome;
  decided_on: string;
  rationale: string | null;
  redecide_application_id: string | null;
  redecide_month: string | null;
  /** For a SNAP withdrawal: whether by word of mouth, which can be taken back. */
  withdrawn_orally: boolean | null;
  created_at: string;
  created_by: string;
}

/** The parts of a decision in the hearing officer's words, in the order the notice has them. */
export const WRITTEN_PARTS = ['effect', 'facts', 'conclusions', 'evidence', 'regulations'] as const;
export type WrittenPart = (typeof WRITTEN_PARTS)[number];

/** On the merits every part is needed; a dismissal has only its reasons, `conclusions`. */
export type WrittenDecision = { language: string; conclusions: string } & {
  [part in WrittenPart]?: string | null;
};

/** What was typed so far, by part. */
export type Draft = Partial<Record<WrittenPart, string>>;

/** On the merits all of it is needed; a dismissal has only its reasons. */
export const partsOf = (merits: boolean): WrittenPart[] =>
  merits ? [...WRITTEN_PARTS] : ['conclusions'];

/** What was typed, or nothing while a part is missing. */
export function complete(
  draft: Draft,
  parts: WrittenPart[],
  language: string,
): WrittenDecision | undefined {
  const said = parts.map((part) => [part, draft[part]?.trim()]);
  if (said.some(([, words]) => !words)) return undefined;
  return { language, ...Object.fromEntries(said) } as WrittenDecision;
}

/** Whether the household, and every representative who gets a copy, was given a notice. */
export interface Told {
  given_on: string | null;
  /** The last day to give it, if there is one. */
  by: string | null;
  copies_owed: number;
  /** Null while it can still be given in time, or when there is no last day. */
  in_time: boolean | null;
}

/** Why a hearing that was over goes on. */
export type Reopening = 'reinstated' | 'good_cause';

export interface HearingView {
  request: HearingRequest;
  schedule: HearingSchedule | null;
  decision: HearingDecision | null;
  /** The last day to decide it; null when its limit isn't on record, or while it is on hold. */
  decide_by: string | null;
  /** A delay the law excuses goes on, so the last day isn't known yet. */
  on_hold: boolean;
  /** What the hearing officer wrote about the decision that stands, the latest in each language. */
  written: WrittenDecision[];
  reopenings: { reason: Reopening; asked_on: string; created_at: string; created_by: string }[];
  /** Whether the household was told of the day set, and of how it ended. */
  day_notice: Told | null;
  decision_notice: Told | null;
  /** The last day a SNAP household can take its withdrawal back, once its letter was given. */
  reinstate_until: string | null;
}

/** Whether today's system reproduces a stored determination exactly (#23). */
export interface Replay {
  determination_id: string;
  identical: boolean;
  outcome: string;
  original_outcome: string;
  code_changed: boolean;
  differences: string[];
}

export interface HearingOfficerView {
  view: HearingView;
  replay: Replay;
}

/** Records that a household asked for a fair hearing on a determination. Recorded even when
 * late: lateness decides whether benefits continue, never whether the request is kept. */
export const requestHearing = (
  body: {
    determination_id: string;
    requested_on: string;
    channel: HearingChannel;
    reason?: string;
    continued_benefits_elected?: boolean;
    expedited?: boolean;
    /** Who asked, when not whom the decision is about: another member of a SNAP household. */
    person_id?: string;
  },
  token: string,
): Promise<HearingRequest> => apiPost('/v1/hearings', body, token);

/** Sets when the hearing, or an adjustment conference before it, takes place; again to change it.
 * A time without its zone is the time in Rhode Island. */
export const scheduleHearing = (
  id: string,
  body: {
    scheduled_for: string;
    adjustment_conference: boolean;
    location?: string;
    less_notice?: boolean;
  },
  token: string,
): Promise<HearingSchedule> =>
  apiPost(`/v1/hearings/${encodeURIComponent(id)}/schedule`, body, token);

/** Records the hearing officer's decision. A reversal or modification needs the month to
 * redecide; it never rewrites the determination under appeal. */
export const decideHearing = (
  id: string,
  body: {
    outcome: HearingOutcome;
    decided_on: string;
    redecide_month?: string;
    written?: WrittenDecision;
    withdrawn_orally?: boolean;
  },
  token: string,
): Promise<HearingDecision> =>
  apiPost(`/v1/hearings/${encodeURIComponent(id)}/decide`, body, token);

/** A hearing request with its latest schedule and its decision, if any. */
export const getHearing = (id: string, token: string): Promise<HearingView> =>
  apiGet(`/v1/hearings/${encodeURIComponent(id)}`, undefined, token);

/** Every hearing asked for on an application, the earliest first. */
export const listHearings = (applicationId: string, token: string): Promise<HearingRequest[]> =>
  apiGet(`/v1/hearings?application_id=${encodeURIComponent(applicationId)}`, undefined, token);

/** The hearing record beside the replayed trace of the determination under appeal. */
export const getHearingOfficerView = (id: string, token: string): Promise<HearingOfficerView> =>
  apiGet(`/v1/hearings/${encodeURIComponent(id)}/officer-view`, undefined, token);

/** The decision's words in another language, or corrected before the notice is given in it. */
export const writeDecision = (
  id: string,
  body: WrittenDecision,
  token: string,
): Promise<WrittenDecision> =>
  apiPost(`/v1/hearings/${encodeURIComponent(id)}/decision-text`, body, token);

/** A hearing that was over goes on, because the household asked for it on `askedOn`. */
export const reopenHearing = (
  id: string,
  reason: Reopening,
  askedOn: string,
  token: string,
): Promise<HearingView> =>
  apiPost(
    `/v1/hearings/${encodeURIComponent(id)}/${
      reason === 'reinstated' ? 'reinstate' : 'vacate-dismissal'
    }`,
    { asked_on: askedOn },
    token,
  );

/** The notice of the day set for a hearing, or of how it ended. */
export type HearingNoticeKind = 'scheduled' | 'decision';

export const getHearingNotice = async (
  id: string,
  kind: HearingNoticeKind,
  language: string,
  token: string,
  representative?: string,
): Promise<Notice> => {
  const query = new URLSearchParams({ kind, language, ...(representative && { representative }) });
  const notice: Omit<Notice, 'kind' | 'effective_on' | 'waits'> = await apiGet(
    `/v1/hearings/${encodeURIComponent(id)}/notice?${query}`,
    undefined,
    token,
  );
  return { ...notice, kind: 'hearing', effective_on: null, waits: false };
};

export const getHearingNoticeDeliveries = (
  id: string,
  kind: HearingNoticeKind,
  token: string,
): Promise<NoticeDelivery[]> =>
  apiGet(`/v1/hearings/${encodeURIComponent(id)}/notice/given?kind=${kind}`, undefined, token);

export const recordHearingNoticeGiven = (
  id: string,
  body: {
    kind: HearingNoticeKind;
    language: string;
    method: DeliveryMethod;
    given_on?: string;
    representative?: string;
  },
  token: string,
): Promise<unknown> => apiPost(`/v1/hearings/${encodeURIComponent(id)}/notice/given`, body, token);
