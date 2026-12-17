/** Every version of every record about a person, oldest first, with who recorded it and when. */
import { useTranslation } from 'react-i18next';

import { moment } from '../lib/format';
import type { RecordHistory as History, RecordVersion } from '../lib/people';
import type { SnapRecord } from '../lib/snapAnswers';
import { RecordLines } from '../record/RecordLines';
import type { RecordWords } from '../record/useRecordWords';
import { asRecord, latestOf } from './records';

function Version({
  record,
  version,
  latest,
  words,
}: {
  record: History;
  version: RecordVersion;
  latest: SnapRecord[];
  words: RecordWords;
}) {
  const { t, i18n } = useTranslation();
  const at = (iso: string) => moment(iso, i18n.language);
  const by = version.recorded_by ?? t('person.records.unknownWriter');
  if (version.ruled_out)
    return (
      <li className="mb-2">
        <p className="font-semibold">
          {t('person.records.ruledOut', { at: at(version.recorded_at), by })}
        </p>
        <p className="text-sm text-slate-700">{words.standing(asRecord(record, version))}</p>
      </li>
    );
  return (
    <li className="mb-2">
      <p className="font-semibold">
        {t('person.records.recorded', { at: at(version.recorded_at), by })}
      </p>
      <p className="text-sm">
        {version.valid_to
          ? t('person.records.trueUntil', {
              from: words.date(version.valid_from),
              to: words.date(version.valid_to),
            })
          : t('person.records.trueFrom', { from: words.date(version.valid_from) })}
      </p>
      <RecordLines record={asRecord(record, version)} records={latest} words={words} />
      {version.superseded_at && (
        <p className="text-sm text-slate-700">
          {t('person.records.replaced', { at: at(version.superseded_at) })}
        </p>
      )}
    </li>
  );
}

export function RecordHistoryList({ records, words }: { records: History[]; words: RecordWords }) {
  const { t } = useTranslation();
  if (records.length === 0) return <p>{t('person.records.none')}</p>;
  const latest = records.map(latestOf);
  return (
    <ul>
      {records.map((record) => (
        <li key={record.record_id} className="mb-3 rounded border border-slate-300 p-3">
          <h3 className="font-semibold">{words.headline(latestOf(record))}</h3>
          {!record.on_record && <p>{t('person.records.notOnRecord')}</p>}
          <ol className="mt-2 list-decimal pl-6">
            {record.versions.map((v) => (
              <Version
                key={`${v.version} ${v.ruled_out}`}
                record={record}
                version={v}
                latest={latest}
                words={words}
              />
            ))}
          </ol>
        </li>
      ))}
    </ul>
  );
}
