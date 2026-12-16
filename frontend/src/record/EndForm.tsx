/** Records that an income, a bill or a resource stopped (#182). What was so until then stays. */
import { useState } from 'react';

import { TextField } from '../components/fields';
import { today } from '../intake/draft';
import { endRecord, type RECORD_REQUESTS, type SnapRecord } from '../lib/snapAnswers';
import { dateError, type Problem } from './draft';
import { FormFrame } from './FormFrame';
import { RecordLines } from './RecordLines';
import type { RecordWords } from './useRecordWords';
import { useSending } from './useSending';

export function EndForm({
  applicationId,
  applied,
  request,
  recordId,
  records,
  words,
  refresh,
  onDone,
  onCancel,
}: {
  applicationId: string;
  /** The application date: something can only end after it. */
  applied: string;
  request: (typeof RECORD_REQUESTS)[number];
  recordId: string;
  records: SnapRecord[];
  words: RecordWords;
  refresh: () => Promise<unknown>;
  onDone: (records: SnapRecord[]) => void;
  onCancel: () => void;
}) {
  const { t } = words;
  const [ended, setEnded] = useState('');
  const [reported, setReported] = useState(today);
  const { wrong, sending, send, refuse } = useSending(refresh, onDone);

  const record = records.find((r) => r.record_id === recordId);

  function submit() {
    const problems: Problem[] = [];
    const endedWrong = ended ? dateError(ended) : 'required';
    if (endedWrong) problems.push({ id: 'ended_on', code: endedWrong });
    else if (ended <= applied) problems.push({ id: 'ended_on', code: 'notAChange' });
    const reportedWrong = dateError(reported);
    if (reportedWrong) problems.push({ id: 'reported_on', code: reportedWrong });
    if (!record) problems.push({ id: null, code: 'gone' });
    if (problems.length || !record) return refuse(problems);
    const body = { version: record.version, ended_on: ended, reported_on: reported };
    void send((token) => endRecord(applicationId, request, recordId, body, token));
  }

  return (
    <FormFrame
      title={t('record.end.title')}
      wrong={wrong}
      sending={sending}
      words={words}
      labelOf={(id) => t(`record.end.${id}`)}
      submit={t('record.end.submit')}
      onSubmit={submit}
      onCancel={onCancel}
    >
      {record && (
        <div className="mb-4 bg-slate-100 p-3">
          <h3 className="font-semibold">{words.headline(record)}</h3>
          <RecordLines record={record} records={records} words={words} />
        </div>
      )}
      <p className="mb-4">{t('record.end.text')}</p>
      <TextField
        id="ended_on"
        type="date"
        label={t('record.end.ended_on')}
        hint={t('record.end.endedHint', { date: words.date(applied) })}
        value={ended}
        onChange={setEnded}
      />
      <TextField
        id="reported_on"
        type="date"
        label={t('record.end.reported_on')}
        value={reported}
        onChange={setReported}
      />
    </FormFrame>
  );
}
