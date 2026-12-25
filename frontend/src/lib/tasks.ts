/** What is waiting on a worker (#48): docs/architecture/task-queues.md. */
import { apiGet, apiPost } from './api';
import type { Outcome } from './determinations';
import type { ApplicationKind } from './people';

interface Task {
  application_id: string;
  kind: ApplicationKind;
  /** The applicant, or whom the decision is about. */
  person_id: string;
  given_name: string | null;
  family_name: string | null;
}

/** An application not approved or denied yet. The days are SNAP's; null for other programs. */
export interface DecideTask extends Task {
  application_date: string;
  waiting_on: 'household' | 'agency' | null;
  decide_by: string | null;
  may_deny_from: string | null;
  still_missing: number | null;
}

/** A decision whose notice is not recorded as given. */
export interface NoticeTask extends Task {
  determination_id: string;
  month: string | null;
  outcome: Outcome;
  decided_at: string;
  demo: boolean;
}

/** An approved application about whose people something changed since its latest decision. */
export interface ChangeTask extends Task {
  determination_id: string;
  decided_at: string;
  changed_at: string;
  changes: number;
}

/** A SNAP approval that owes a month before its month of application: filed after the household's
 * period ended, delayed by the agency, the new period should have begun then (#45). Shown until a
 * restoration check is recorded for that month. */
export interface RestoreTask extends Task {
  determination_id: string;
  month: string;
  decided_at: string;
  demo: boolean;
}

/** What a restoration check found for one month (docs/architecture/snap-restoration.md). */
export interface Restoration {
  restoration_id: string;
  benefit_month: string;
  restorable: boolean;
  restored_amount: string;
  reason: string;
  demo: boolean;
}

/** A household certified as migrant or seasonal farmworkers in the month its reminder letter
 * is sent, while none is recorded as given (#45; RICR 1.13.1(A)(1)(e)). */
export interface ReminderTask extends Task {
  case_id: string;
  /** The day it is sent on or about. */
  due: string;
}

/** A case whose renewal is due within its program's own renewal-notice lead time (#45). `kind`
 * is null when EAD/LTSS can't be told apart; `program` always names it.
 * `application_id` is the one to redecide for the renewal, ex parte — the case's most recently
 * linked filing; null only if the case somehow has no linked application. */
export interface RenewalTask {
  case_id: string;
  program: string;
  kind: ApplicationKind | null;
  person_id: string;
  given_name: string | null;
  family_name: string | null;
  renewal_due_date: string;
  application_id: string | null;
  /** SNAP only: the last day the notice that the period ends was given, if it was (#45). */
  expiration_notice_given_on?: string | null;
}

/** A fair hearing not over yet (#47): to schedule, to decide, or, once the hearing officer reversed
 * or modified the decision, with the month they named still to decide again; and one that is over but
 * whose household was not told how it ended. */
export interface HearingTask extends Task {
  hearing_id: string;
  step: 'schedule' | 'decide' | 'redecide' | 'notice';
  requested_on: string;
  expedited: boolean;
  scheduled_for: string | null;
  decide_by: string | null;
  /** A delay the law excuses goes on, so there is no last day yet. */
  on_hold: boolean;
  redecide_month: string | null;
  /** The notice of the day set, or of how it ended, is still to give, by `notice_by` if it has a
   * last day. */
  notice_due: boolean;
  notice_by: string | null;
  demo: boolean;
}

/** An application saved to finish later and not filed yet (#42). No names: the list of
 * unfinished applications shows them. */
export interface UnfinishedTask {
  submission_key: string;
  form: 'snap' | 'one';
  application_date: string | null;
  saved_at: string;
}

export interface Tasks {
  to_decide: DecideTask[];
  notices: NoticeTask[];
  changes: ChangeTask[];
  renewals: RenewalTask[];
  restorations: RestoreTask[];
  reminders: ReminderTask[];
  hearings: HearingTask[];
  unfinished: UnfinishedTask[];
}

/** Checks one month of a SNAP application for benefits owed, and records what was found. */
export const restoreMonth = (
  applicationId: string,
  month: string,
  token: string,
): Promise<Restoration> =>
  apiPost(`/v1/snap/applications/${applicationId}/restoration`, { benefit_month: month }, token);

export const getTasks = (token: string): Promise<Tasks> => apiGet('/v1/tasks', undefined, token);
