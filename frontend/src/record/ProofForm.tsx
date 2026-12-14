/** Records proof of a record as it is, or what speaks against it. */
import { useState } from 'react';

import { TextField } from '../components/fields';
import { today } from '../intake/draft';
import { recordProof, type ProofAction, type SnapRecord } from '../lib/snapAnswers';
import { dateError, type Problem } from './draft';
import { FormFrame } from './FormFrame';
import { RecordLines } from './RecordLines';
import { SourceField } from './SourceField';
import { useBeforeUnload } from './useBeforeUnload';
import type { RecordWords } from './useRecordWords';
import { useSending } from './useSending';

/** The names of the source and the date in each request. */
const FIELDS: Record<ProofAction, { source?: string; date: string }> = {
  verify: { source: 'source', date: 'verified_on' },
  contradict: { source: 'contradicted_by', date: 'found_on' },
  'rule-out': { source: 'source', date: 'verified_on' },
  'uscis-check': { date: 'sent_on' },
};

export function ProofForm({
  applicationId,
  recordId,
  action,
  records,
  words,
  refresh,
  onDone,
  onCancel,
}: {
  applicationId: string;
  recordId: string;
  action: ProofAction;
  records: SnapRecord[];
  words: RecordWords;
  refresh: () => Promise<unknown>;
  onDone: (records: SnapRecord[]) => void;
  onCancel: () => void;
}) {
  const { t } = words;
  const names = FIELDS[action];
  const [source, setSource] = useState('');
  const [date, setDate] = useState(today);
  const { wrong, sending, send, refuse } = useSending(refresh, onDone);
  useBeforeUnload(!!source);

  const record = records.find((r) => r.record_id === recordId);

  function submit() {
    const problems: Problem[] = [];
    if (names.source && !source) problems.push({ id: names.source, code: 'required' });
    const code = dateError(date);
    if (code) problems.push({ id: names.date, code });
    if (!record) problems.push({ id: null, code: 'gone' });
    if (problems.length || !record) return refuse(problems);
    const body = {
      version: record.version,
      [names.date]: date,
      ...(names.source && { [names.source]: source }),
    };
    void send((token) => recordProof(applicationId, recordId, action, body, token));
  }

  const label = (id: string) =>
    t(`record.about.${action}.${id === names.date ? 'date' : 'source'}`);
  const about = record?.kind === 'disqualifications' ? 'match' : 'text';
  return (
    <FormFrame
      title={t(`record.proof.${action}.title`)}
      wrong={wrong}
      sending={sending}
      words={words}
      labelOf={label}
      submit={t(`record.proof.${action}.submit`)}
      onSubmit={submit}
      onCancel={onCancel}
    >
      {record && (
        <div className="mb-4 bg-slate-100 p-3">
          <h3 className="font-semibold">{words.headline(record)}</h3>
          <RecordLines record={record} records={records} words={words} />
        </div>
      )}
      <p className="mb-4">
        {t([`record.proof.${action}.${about}`, `record.proof.${action}.text`])}
      </p>
      {names.source && (
        <SourceField
          id={names.source}
          label={label(names.source)}
          value={source}
          onChange={setSource}
          words={words}
        />
      )}
      <TextField
        id={names.date}
        type="date"
        label={label(names.date)}
        value={date}
        onChange={setDate}
      />
    </FormFrame>
  );
}
