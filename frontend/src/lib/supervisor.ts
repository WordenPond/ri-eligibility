/** The supervisor's dashboard (ADR 0011, #337, #338): what each worker did, and what is waiting.
 * docs/architecture/worker-activity.md */
import { apiGet } from './api';

/** One member of staff and their counts for the period: counts only, nobody's records. */
export interface Worker {
  staff_id: string;
  username: string | null;
  roles: string[];
  last_seen_at: string;
  applications_filed: number;
  decisions_made: number;
  notices_given: number;
  records_changed: number;
  people_opened: number;
  first_decisions: number;
  /** From filing to the first decision, for the first decisions they made; null for none. */
  days_to_decide_average: number | null;
  days_to_decide_longest: number | null;
}

export type QueueName =
  | 'to_decide'
  | 'notices'
  | 'changes'
  | 'renewals'
  | 'restorations'
  | 'reminders'
  | 'hearings'
  | 'unfinished';

/** A queue of the task page, statewide: nothing is assigned to a worker. */
export interface Queue {
  queue: QueueName;
  count: number;
  oldest: string | null;
}

export interface WorkerActivity {
  /** Days in Rhode Island, both included. */
  since: string;
  until: string;
  workers: Worker[];
  waiting: Queue[];
}

/** One thing a worker did, as the audit log has it, by id: never a name or a value. */
export interface WorkerEvent {
  event_id: string;
  seq: number;
  occurred_at: string;
  action: string;
  purpose: string;
  /** Emergency access: the reason they gave. */
  reason: string | null;
  outcome: string;
  resource_type: string;
  resource_ids: string[];
  subject_person_ids: string[];
  data_classes: string[];
}

export interface WorkerEvents {
  staff_id: string;
  username: string | null;
  since: string;
  until: string;
  events: WorkerEvent[];
  /** Pass as `before` for the next, older page; null on the last one. */
  next_before: number | null;
}

/** The period asked for, and for the drill-down the page; anything left out is the API's default
 * (the last 30 days, the newest page). */
export interface Period {
  since?: string;
  until?: string;
  before?: string;
}

const query = (period: Period) => {
  const given = Object.entries(period).filter(([, value]) => value) as [string, string][];
  return given.length ? `?${new URLSearchParams(given).toString()}` : '';
};

export const getWorkerActivity = (period: Period, token: string): Promise<WorkerActivity> =>
  apiGet(`/v1/supervisor/worker-activity${query(period)}`, undefined, token);

export const getWorkerEvents = (
  staffId: string,
  period: Period,
  token: string,
): Promise<WorkerEvents> =>
  apiGet(
    `/v1/supervisor/worker-activity/${encodeURIComponent(staffId)}/events${query(period)}`,
    undefined,
    token,
  );
