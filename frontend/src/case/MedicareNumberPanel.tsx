/** A person's Medicare number (#50, docs/architecture/tmsis.md#the-medicare-number). A worker
 * records it; it is never shown again, only that there is one. */
import { useState, type FormEvent } from 'react';
import { useTranslation } from 'react-i18next';

import { Button } from '../components/Button';
import { SelectField, TextField } from '../components/fields';
import { NUMBER_SOURCES, recordMedicareNumber, type StaffCase } from '../lib/people';
import { useCaseChanged } from './useCaseChanged';
import { useSend } from './useSend';

export function MedicareNumberPanel({
  personId,
  onRecord,
}: {
  personId: string;
  onRecord: StaffCase['medicare_number'];
}) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const [number, setNumber] = useState('');
  const [source, setSource] = useState('');
  const [incomplete, setIncomplete] = useState(false);
  const [said, setSaid] = useState<'changed' | 'same' | null>(null);
  const { send, busy, problem } = useSend();
  const changed = useCaseChanged(personId);
  const shown = incomplete ? 'incomplete' : problem;

  function close() {
    setOpen(false);
    setNumber('');
    setSource('');
    setIncomplete(false);
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    if (busy) return;
    const missing = !number.trim() || !source;
    setIncomplete(missing);
    if (missing) return;
    void send(
      (token) => recordMedicareNumber(personId, { number: number.trim(), source }, token),
      (result) => {
        setSaid(result.changed ? 'changed' : 'same');
        close();
        changed();
      },
    );
  }

  return (
    <>
      <p className="mb-2">{t(`person.medicareNumber.${onRecord ?? 'none'}`)}</p>
      <p role="status" className="mb-2">
        {said && t(`person.medicareNumber.${said}`)}
      </p>
      {!open ? (
        <Button
          onClick={() => {
            setSaid(null);
            setOpen(true);
          }}
        >
          {t(onRecord ? 'person.medicareNumber.replace' : 'person.medicareNumber.add')}
        </Button>
      ) : (
        <form noValidate autoComplete="off" onSubmit={submit}>
          <TextField
            id="medicare-number"
            label={t('person.medicareNumber.number')}
            hint={t('person.medicareNumber.hint')}
            maxLength={20}
            value={number}
            onChange={setNumber}
          />
          <SelectField
            id="medicare-number-source"
            label={t('person.medicareNumber.source')}
            value={source}
            onChange={setSource}
            options={NUMBER_SOURCES.map((value) => ({
              value,
              label: t(`person.medicareNumber.sources.${value}`),
            }))}
          />
          {shown && (
            <p role="alert" className="mb-4 border-l-8 border-red-800 bg-red-50 p-4">
              {t([`person.medicareNumber.problem.${shown}`, 'person.medicareNumber.problem.error'])}
            </p>
          )}
          <div className="flex flex-wrap gap-2">
            <Button primary type="submit" busy={busy}>
              {t('person.medicareNumber.save')}
            </Button>
            <Button onClick={close}>{t('person.cancel')}</Button>
          </div>
        </form>
      )}
    </>
  );
}
