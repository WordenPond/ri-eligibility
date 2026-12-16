/** Someone who joined the household after it applied: born, or moved in (#182). */
import { useState } from 'react';

import { SelectField, TextField, YesNoField } from '../components/fields';
import { today } from '../intake/draft';
import { recordJoined } from '../lib/snapAnswers';
import { INTAKE_CITIZENSHIP } from '../lib/snapApplications';
import { dateError, type Problem } from './draft';
import { FormFrame } from './FormFrame';
import { useBeforeUnload } from './useBeforeUnload';
import type { RecordWords } from './useRecordWords';
import { useSending } from './useSending';

const NAMES = ['given_name', 'family_name'] as const;
const DATES = ['birth_date', 'since', 'reported_on'] as const;

export function JoinForm({
  applicationId,
  applied,
  words,
  refresh,
  onDone,
  onCancel,
}: {
  applicationId: string;
  /** The application date: someone who was there then is corrected on the application. */
  applied: string;
  words: RecordWords;
  refresh: () => Promise<unknown>;
  onDone: () => void;
  onCancel: () => void;
}) {
  const { t } = words;
  const [draft, setDraft] = useState<Record<string, string>>({ reported_on: today() });
  const set = (id: string) => (value: string) => setDraft((d) => ({ ...d, [id]: value }));
  const { wrong, sending, send, refuse } = useSending(refresh, onDone);
  useBeforeUnload(Object.entries(draft).some(([id, value]) => id !== 'reported_on' && !!value));

  function submit() {
    const problems: Problem[] = [];
    for (const id of [...NAMES, 'citizenship_status', 'disabled', 'eats_together'])
      if (!draft[id]?.trim()) problems.push({ id, code: 'required' });
    for (const id of DATES) {
      const code = draft[id] ? dateError(draft[id]) : 'required';
      if (code) problems.push({ id, code });
    }
    if (!problems.some((p) => p.id === 'since') && (draft.since as string) <= applied)
      problems.push({ id: 'since', code: 'notAChange' });
    if (problems.length) return refuse(problems);
    const body = {
      given_name: (draft.given_name as string).trim(),
      family_name: (draft.family_name as string).trim(),
      birth_date: draft.birth_date as string,
      citizenship_status: draft.citizenship_status as string,
      disabled: draft.disabled === 'yes',
      eats_together: draft.eats_together === 'yes',
      since: draft.since as string,
      reported_on: draft.reported_on as string,
    };
    void send((token) => recordJoined(applicationId, body, token).then(() => ({ records: [] })));
  }

  const label = (id: string) => t(`record.join.${id}`);
  return (
    <FormFrame
      title={t('record.join.title')}
      wrong={wrong}
      sending={sending}
      words={words}
      labelOf={label}
      submit={t('record.join.submit')}
      onSubmit={submit}
      onCancel={onCancel}
    >
      <p className="mb-4">{t('record.join.text')}</p>
      {NAMES.map((id) => (
        <TextField key={id} id={id} label={label(id)} value={draft[id] ?? ''} onChange={set(id)} />
      ))}
      <TextField
        id="birth_date"
        type="date"
        label={label('birth_date')}
        value={draft.birth_date ?? ''}
        onChange={set('birth_date')}
      />
      <SelectField
        id="citizenship_status"
        label={label('citizenship_status')}
        hint={t('intake.people.citizenshipHint')}
        value={draft.citizenship_status ?? ''}
        onChange={set('citizenship_status')}
        options={INTAKE_CITIZENSHIP.map((value) => ({
          value,
          label: t(`intake.citizenship.${value}`),
        }))}
      />
      <YesNoField
        id="disabled"
        label={label('disabled')}
        value={draft.disabled ?? ''}
        onChange={set('disabled')}
      />
      <YesNoField
        id="eats_together"
        label={label('eats_together')}
        hint={t('record.join.eatsHint')}
        value={draft.eats_together ?? ''}
        onChange={set('eats_together')}
      />
      <TextField
        id="since"
        type="date"
        label={label('since')}
        hint={t('record.join.sinceHint', { date: words.date(applied) })}
        value={draft.since ?? ''}
        onChange={set('since')}
      />
      <TextField
        id="reported_on"
        type="date"
        label={label('reported_on')}
        value={draft.reported_on ?? ''}
        onChange={set('reported_on')}
      />
    </FormFrame>
  );
}
