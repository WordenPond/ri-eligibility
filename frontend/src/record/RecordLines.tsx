import type { SnapRecord } from '../lib/snapAnswers';
import type { RecordWords } from './useRecordWords';

/** What a record says, and how far it is verified. */
export function RecordLines({
  record,
  records,
  words,
}: {
  record: SnapRecord;
  records: SnapRecord[];
  words: RecordWords;
}) {
  const lines = words.lines(record, records);
  return (
    <>
      {lines.length > 0 && (
        <dl className="grid gap-x-6 gap-y-1 sm:grid-cols-[auto_1fr]">
          {lines.map(([label, value]) => (
            <div key={label} className="contents">
              <dt>{label}</dt>
              <dd className="mb-1 font-semibold sm:mb-0">{value}</dd>
            </div>
          ))}
        </dl>
      )}
      <p className="text-sm text-slate-700">{words.standing(record)}</p>
      {words.proofOfEach(record).map((text) => (
        <p key={text} className="text-sm text-slate-700">
          {text}
        </p>
      ))}
    </>
  );
}
