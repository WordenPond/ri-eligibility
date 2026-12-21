/** Finds records, and tells what has become of an open fact since a decision was made. */
import type { OpenFact } from '../lib/determinations';
import {
  isAboutPerson,
  PERSON_REQUESTS,
  HOUSEHOLD_REQUESTS,
  RECORD_REQUESTS,
  type AnswerWith,
  type RequestName,
  type SnapRecord,
} from '../lib/snapAnswers';
import { isSettled, toProve, type Draft } from './draft';
import { asksAbout, QUESTIONS } from './questions';

const REQUESTS: readonly string[] = [...PERSON_REQUESTS, ...HOUSEHOLD_REQUESTS, ...RECORD_REQUESTS];
export const isRequest = (kind: string): kind is RequestName => REQUESTS.includes(kind);

/** Requests meant only by a record's id: there can be several, and without one they add one. An
 * application can have several interviews, held or missed (#45). */
const isOnRecordOnly = (request: RequestName) =>
  (RECORD_REQUESTS as readonly string[]).includes(request) || request === 'interview';

/** The record that a request would correct, as it is now. */
export function recordFor(
  { request, person_id, record_id }: AnswerWith,
  draft: Draft,
  records: SnapRecord[],
): SnapRecord | undefined {
  const named = records.find((r) => r.record_id === record_id);
  if (request === 'relationships') {
    const pair = [draft.a, draft.b].sort().join();
    const same = ({ a, b }: SnapRecord['answers']) => [a, b].sort().join() === pair;
    return named && !draft.a
      ? named
      : records.find((r) => r.kind === 'relationships' && same(r.answers));
  }
  // An income, a bill or a resource is only ever meant by its id: there can be several.
  if (named || isOnRecordOnly(request)) return named;
  return records.find(
    (r) => r.kind === request && (!isAboutPerson(request) || r.person_id === person_id),
  );
}

/** The request that corrects a record. */
export const correctionOf = ({ kind, person_id, record_id }: SnapRecord): AnswerWith | null =>
  isRequest(kind)
    ? { request: kind, person_id: isAboutPerson(kind) ? person_id : null, record_id }
    : null;

/** The answers on a record that an open fact is about. */
const answersTo = ({ fact }: OpenFact, { kind, answers }: SnapRecord): string[] =>
  isRequest(kind)
    ? QUESTIONS[kind]
        .filter((q) => asksAbout(q, [fact]) && answers[q.name] !== null)
        .map((q) => q.name)
    : [];

/**
 * The answer that can be taken back so that its record no longer waits for its proof, if others on it
 * are proved. A decision can wait for a fact that is proved itself, because of an answer beside it
 * that isn't. Leaving out what isn't verified would leave out all of the record (#155).
 */
export function takeBackOf(
  fact: OpenFact,
  records: SnapRecord[],
): { request: RequestName; name: string; facts: string[] } | null {
  const record = records.find((r) => r.record_id === fact.fact_id);
  if (record?.verification !== 'unverified' || !record.proved.length || !isRequest(record.kind))
    return null;
  const waiting = toProve(record);
  const own = waiting.filter((name) => answersTo(fact, record).includes(name));
  const question = QUESTIONS[record.kind].find(
    (q) => (own.length > 0 ? own : waiting).includes(q.name) && q.clears,
  );
  return question ? { request: record.kind, name: question.name, facts: question.facts } : null;
}

/**
 * What has become of an open fact, or null if it is as open as before. Only the next decision can
 * say whether that is enough.
 */
export function progressOf(
  fact: OpenFact,
  needed: boolean,
  records: SnapRecord[],
): 'answered' | 'verified' | 'proved' | 'gone' | null {
  if (!needed) {
    const record = records.find((r) => r.record_id === fact.fact_id);
    if (!record) return fact.fact_id ? 'gone' : null;
    if (isSettled(record)) return 'verified';
    const names = answersTo(fact, record);
    return names.length > 0 && names.every((n) => record.proved.includes(n)) ? 'proved' : null;
  }
  const answered = fact.answer_with.some((to) => {
    const answers = recordFor(to, {}, records)?.answers ?? {};
    return QUESTIONS[to.request].some((q) => {
      const given = q.kind === 'ssn' ? answers.on_file || answers.status || null : answers[q.name];
      return asksAbout(q, [fact.fact]) && given !== null && given !== undefined; // "no" is an answer
    });
  });
  return answered ? 'answered' : null;
}
