/** Records of a person's case view in the shape the record words take. */
import type { RecordHistory, RecordVersion } from '../lib/people';
import type { SnapRecord } from '../lib/snapAnswers';

/** A version, in the shape the record words take. */
export const asRecord = (record: RecordHistory, v: RecordVersion): SnapRecord => ({
  record_id: record.record_id,
  version: v.version,
  kind: record.kind,
  person_id: record.person_id,
  answers: v.answers,
  source: v.source,
  reported_on: v.reported_on,
  verification: v.verification,
  without_proof: v.without_proof,
  proved: v.proved.map((p) => p.answer),
  contradicted_by: v.contradicted_by,
  contradicted_on: v.contradicted_on,
  valid_from: v.valid_from,
  valid_to: v.valid_to,
  counts: true,
  actions: [],
});

/** A record as it is now: its latest version. Every record has at least one. */
export const latestOf = (record: RecordHistory): SnapRecord =>
  asRecord(record, record.versions[record.versions.length - 1] as RecordVersion);
