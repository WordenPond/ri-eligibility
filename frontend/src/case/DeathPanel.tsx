/** A person's death (#52, docs/architecture/death.md): a worker records it, or takes back one that
 * was reported in error. A confirmed one is decided on at once, so what was decided is shown. */
import { useState, type FormEvent } from 'react';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router-dom';

import { Button } from '../components/Button';
import { SelectField, TextField } from '../components/fields';
import { longDate, monthOf, todayInRhodeIsland } from '../lib/format';
import {
  confirmsDeath,
  DEATH_SOURCES,
  recordDeath,
  REPORTERS,
  retractDeath,
  type Death,
  type DecidedMonth,
} from '../lib/people';
import { useCaseChanged } from './useCaseChanged';
import { useSend } from './useSend';

interface Done {
  said: 'recorded' | 'unconfirmed' | 'retracted';
  decided: DecidedMonth[];
}

function Decided({ done }: { done: Done }) {
  const { t, i18n } = useTranslation();
  const { said, decided } = done;
  return (
    <div role="status" className="mb-4 border-l-8 border-rigov-blue-600 bg-slate-50 p-4">
      <p>{t(`person.death.done.${said}`)}</p>
      {said !== 'unconfirmed' && decided.length === 0 && <p>{t('person.death.done.nothing')}</p>}
      {decided.length > 0 && (
        <>
          <p className="mt-2">{t(`person.death.done.next.${said}`)}</p>
          <ul className="list-disc pl-6">
            {decided.map((d) => (
              <li key={`${d.application_id} ${d.month}`}>
                {monthOf(d.month, i18n.language)}
                {': '}
                {d.waiting
                  ? t('person.death.done.waiting')
                  : d.determination_ids.map((id) => (
                      <Link key={id} to={`/determinations/${id}`} className="mr-3 underline">
                        {t('person.death.done.open')}
                      </Link>
                    ))}
              </li>
            ))}
          </ul>
        </>
      )}
    </div>
  );
}

function Problem({ code }: { code: string }) {
  const { t } = useTranslation();
  return (
    <p role="alert" className="mb-4 border-l-8 border-red-800 bg-red-50 p-4">
      {t([`person.death.problem.${code}`, 'person.death.problem.error'])}
    </p>
  );
}

export function DeathPanel({ personId, death }: { personId: string; death: Death | null }) {
  const { t, i18n } = useTranslation();
  const [open, setOpen] = useState(false);
  const [diedOn, setDiedOn] = useState('');
  const [reportedBy, setReportedBy] = useState('');
  const [source, setSource] = useState('');
  const [wrong, setWrong] = useState<string | null>(null);
  const [done, setDone] = useState<Done | null>(null);
  const { send, busy, problem } = useSend();
  const changed = useCaseChanged(personId);
  const shown = wrong ?? problem;

  function submit(event: FormEvent) {
    event.preventDefault();
    if (busy) return;
    const missing = !source || (!death && (!diedOn || !reportedBy));
    const code = missing
      ? 'incomplete'
      : !death && diedOn > todayInRhodeIsland()
        ? 'future_date'
        : null;
    setWrong(code);
    setDone(null);
    if (code) return;
    void send(
      (token) =>
        death
          ? retractDeath(personId, source, token)
          : recordDeath(personId, { died_on: diedOn, reported_by: reportedBy, source }, token),
      ({ decided }) => {
        setDone({
          said: death ? 'retracted' : confirmsDeath(source) ? 'recorded' : 'unconfirmed',
          decided,
        });
        setOpen(false);
        setDiedOn('');
        setReportedBy('');
        setSource('');
        changed();
      },
    );
  }

  return (
    <>
      <p className="mb-2">
        {death
          ? t(`person.death.${death.confirmed ? 'confirmed' : 'unconfirmed'}`, {
              date: longDate(death.died_on, i18n.language),
            })
          : t('person.death.none')}
      </p>
      {done && <Decided done={done} />}
      {!open ? (
        <Button onClick={() => setOpen(true)}>
          {t(death ? 'person.death.retract' : 'person.death.record')}
        </Button>
      ) : (
        <form noValidate autoComplete="off" onSubmit={submit}>
          <p className="mb-4">{t(death ? 'person.death.aboutRetract' : 'person.death.about')}</p>
          {!death && (
            <>
              <TextField
                id="died-on"
                type="date"
                label={t('person.death.diedOn')}
                value={diedOn}
                onChange={setDiedOn}
              />
              <SelectField
                id="death-reported-by"
                label={t('person.death.reportedBy')}
                value={reportedBy}
                onChange={setReportedBy}
                options={REPORTERS.map((value) => ({
                  value,
                  label: t(`person.death.reporters.${value}`),
                }))}
              />
            </>
          )}
          <SelectField
            id="death-source"
            label={t(death ? 'person.death.shownBy' : 'person.death.source')}
            value={source}
            onChange={setSource}
            options={DEATH_SOURCES.map((value) => ({
              value,
              label: t(`person.death.sources.${value}`),
            }))}
          />
          {shown && <Problem code={shown} />}
          <div className="flex flex-wrap gap-2">
            <Button primary type="submit" busy={busy}>
              {t(death ? 'person.death.saveRetract' : 'person.death.save')}
            </Button>
            <Button onClick={() => setOpen(false)}>{t('person.cancel')}</Button>
          </div>
        </form>
      )}
    </>
  );
}
