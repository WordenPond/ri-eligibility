/** Typed client for fair hearings and appeals (#47): docs/architecture/appeals.md. */
import { apiGet, apiPost } from './api';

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
  created_at: string;
  created_by: string;
}

export interface HearingView {
  request: HearingRequest;
  schedule: HearingSchedule | null;
  decision: HearingDecision | null;
  /** The last day to decide it; null when its limit isn't on record, or while it is on hold. */
  decide_by: string | null;
  /** A delay the law excuses goes on, so the last day isn't known yet. */
  on_hold: boolean;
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
  body: { scheduled_for: string; adjustment_conference: boolean; location?: string },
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
    rationale?: string;
    redecide_month?: string;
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
