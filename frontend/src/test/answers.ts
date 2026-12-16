/** Answers and proof as the API returns them, for a synthetic household, and a fake of that API. */
import { vi } from 'vitest';

import type { Determination, OpenFact } from '../lib/determinations';
import type { Joined, RecordKind, SnapRecord } from '../lib/snapAnswers';
import type { SnapApplication } from '../lib/snapApplications';
import { ANA, APPLICATION, DECISION_ID, UNKNOWN, uuid } from './decisions';
import { APPLICATION_ID, respond, stubApi, WORKER } from './intake';

export const RECORDER = [...WORKER, 'evidence:record'];
export const RECORDS = `/v1/snap/applications/${APPLICATION_ID}/records`;
export const JOINED = `/v1/snap/applications/${APPLICATION_ID}/joined`;

let made = 100;
/** A record of something Ana said, unless `more` says otherwise. */
export function record(
  kind: RecordKind,
  answers: SnapRecord['answers'],
  more: Partial<SnapRecord> = {},
): SnapRecord {
  made += 1;
  return {
    record_id: uuid(made),
    version: uuid(made + 5000),
    kind,
    person_id: ANA,
    answers,
    source: 'self_attested',
    reported_on: '2026-11-04',
    verification: 'unverified',
    without_proof: [],
    proved: [],
    contradicted_by: null,
    contradicted_on: null,
    valid_from: '2026-11-04',
    valid_to: null,
    counts: true,
    actions: ['answer', 'verify', 'contradict'],
    ...more,
  };
}

/** An undecided application with these open facts. */
export const waitingFor = (needed: OpenFact[], verify: OpenFact[] = []): Determination => ({
  ...UNKNOWN,
  facts_needed: needed,
  facts_to_verify: verify,
  facts_without_effect: [],
});

export const refuse =
  (status: number, type: string, loc: (string | number)[] = ['body']) =>
  () =>
    respond(status, { detail: [{ type, loc, msg: 'English from the API' }] });

/**
 * Stubs the API. `records` holds what each read of the records gives, and the last one stays.
 * `answers` does the same for what is sent.
 */
export function stubAnswers({
  records = [[]],
  answers = [() => respond(200, { records: [] })],
  determination = UNKNOWN,
  application = APPLICATION,
  latest = DECISION_ID,
  permissions = RECORDER,
  joined = [[]],
  later = {},
}: {
  records?: (SnapRecord[] | null)[];
  answers?: (() => Promise<unknown>)[];
  determination?: Determination;
  application?: SnapApplication;
  latest?: string | null;
  permissions?: string[];
  /** Who joined the household after it applied (#182), at each read; the last one stays. */
  joined?: Joined[][];
  /** What is on record on a later day, by the day. */
  later?: Record<string, SnapRecord[]>;
} = {}) {
  const next = <T>(list: T[]): T => (list.length > 1 ? list.shift() : list[0]) as T;
  const reads = [...records];
  const replies = [...answers];
  const joins = [...joined];
  const read = vi.fn(() => {
    const found = next(reads);
    return found
      ? respond(200, { records: found, latest_determination_id: latest })
      : respond(500, {});
  });
  return {
    read,
    ...stubApi({
      permissions,
      post: () => next(replies)(),
      get: {
        [RECORDS]: read,
        [JOINED]: () => respond(200, { joined: next(joins) }),
        ...Object.fromEntries(
          Object.entries(later).map(([day, found]) => [
            `${RECORDS}?on=${day}`,
            () => respond(200, { records: found, latest_determination_id: latest }),
          ]),
        ),
        [`/v1/snap/applications/${APPLICATION_ID}`]: () => respond(200, application),
        [`/v1/determinations/${DECISION_ID}`]: () => respond(200, determination),
      },
    }),
  };
}
