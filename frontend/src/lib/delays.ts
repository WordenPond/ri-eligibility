/** Typed client for why a deadline was missed, when the law excuses it (#367):
 * docs/architecture/delays.md. */
import { apiGet, apiPost } from './api';

export type DelayReason =
  | 'applicant_action'
  | 'physician_action'
  | 'delay_requested'
  | 'appellant_action'
  | 'postponement'
  | 'emergency';

export interface Delay {
  id: string;
  /** Whom it concerns; null for everyone applying. */
  person_id: string | null;
  reason: DelayReason;
  began_on: string;
  ended_on: string | null;
}

export interface Delays {
  deadline: 'medicaid_application' | 'medicaid_hearing' | 'snap_hearing';
  /** The closed list for this deadline, with the law that names each. */
  reasons: { reason: DelayReason; citation: string }[];
  delays: Delay[];
}

export interface DelayRequest {
  reason: DelayReason;
  began_on: string;
  ended_on?: string;
  person_id?: string;
}

/** What a delay is about: a Medicaid application, or a hearing. */
export type Late = { application: string } | { hearing: string };

const pathOf = (late: Late): string =>
  'hearing' in late
    ? `/v1/hearings/${encodeURIComponent(late.hearing)}/delays`
    : `/v1/medicaid/applications/${encodeURIComponent(late.application)}/delays`;

export const getDelays = (late: Late, token: string): Promise<Delays> =>
  apiGet(pathOf(late), undefined, token);

export const recordDelay = (late: Late, body: DelayRequest, token: string): Promise<Delays> =>
  apiPost(pathOf(late), body, token);

export const endDelay = (
  late: Late,
  id: string,
  ended_on: string,
  token: string,
): Promise<Delays> => apiPost(`${pathOf(late)}/${encodeURIComponent(id)}/end`, { ended_on }, token);

/** It was recorded in error. Its history is kept. */
export const retractDelay = (late: Late, id: string, token: string): Promise<Delays> =>
  apiPost(`${pathOf(late)}/${encodeURIComponent(id)}/retraction`, {}, token);
