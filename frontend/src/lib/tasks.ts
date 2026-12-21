/** What is waiting on a worker (#48): docs/architecture/task-queues.md. */
import { apiGet } from './api';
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

/** A case whose renewal is due within its program's own renewal-notice lead time (#45). `kind`
 * is null for MAGI (no page yet) or when EAD/LTSS can't be told apart; `program` always names it.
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
  unfinished: UnfinishedTask[];
}

export const getTasks = (token: string): Promise<Tasks> => apiGet('/v1/tasks', undefined, token);
