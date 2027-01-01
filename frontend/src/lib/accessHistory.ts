/** Who touched a person's record, and why (#19): docs/architecture/audit-log.md */
import { apiGet } from './api';

/** One event of the audit log about the person: never the data itself. */
export interface AccessEvent {
  event_id: string;
  seq: number;
  occurred_at: string;
  actor_id: string;
  actor_type: 'user' | 'service' | 'system';
  /** A member of staff's; null for anyone else. */
  username: string | null;
  action: string;
  purpose: string;
  /** Emergency access: the reason they gave. */
  reason: string | null;
  resource_type: string;
  resource_ids: string[];
  data_classes: string[];
  fields: string[];
  outcome: string;
}

export interface AccessHistory {
  person_id: string;
  /** Other records of the same person, merged with this one: their events are included. */
  merged_person_ids: string[];
  events: AccessEvent[];
  /** Pass as `before` for the next, older page; null on the last one. */
  next_before: number | null;
}

/** Who may read it: auditors and supervisors. */
export const AUDIT_READ = 'audit:read';

export const getAccessHistory = (
  personId: string,
  before: string | null,
  token: string,
): Promise<AccessHistory> =>
  apiGet(
    `/v1/audit/people/${encodeURIComponent(personId)}/access-history${
      before ? `?${new URLSearchParams({ before }).toString()}` : ''
    }`,
    undefined,
    token,
  );
