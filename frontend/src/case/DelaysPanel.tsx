/**
 * Why a deadline was missed, when the law excuses it (docs/architecture/delays.md): the delays on
 * record for a Medicaid application or a hearing, and, for who may record them, one more from the
 * closed list the API gives for that deadline. It decides nothing.
 */
import { useQueryClient } from '@tanstack/react-query';
import { useState, type FormEvent } from 'react';
import { useTranslation } from 'react-i18next';

import { useAuth } from '../auth/useAuth';
import { usePrivateQuery } from '../auth/usePrivateQuery';
import { Button } from '../components/Button';
import { Loaded } from '../components/Loaded';
import { SelectField, TextField } from '../components/fields';
import { ApiError } from '../lib/api';
import {
  endDelay,
  getDelays,
  recordDelay,
  retractDelay,
  type Delay,
  type DelayReason,
  type Delays,
  type Late,
} from '../lib/delays';
import { longDate } from '../lib/format';

type Save = (write: (token: string) => Promise<Delays>, done?: () => void) => Promise<void>;
/** Someone a delay can concern, when there is more than one. */
export interface Who {
  id: string;
  name: string;
}

function problemOf(error: unknown): string {
  const { status, issues } = error instanceof ApiError ? error : { status: 0, issues: [] };
  if (status === 401) return 'signedOut';
  if (status === 403) return 'forbidden';
  if (status === 404) return 'notFound';
  return issues[0]?.type ?? 'error';
}

/** One delay on record, with what can still be said of it. */
function OnRecord({
  delay,
  mayRecord,
  people,
  saving,
  save,
  late,
}: {
  delay: Delay;
  mayRecord: boolean;
  people: Who[];
  saving: boolean;
  save: Save;
  late: Late;
}) {
  const { t, i18n } = useTranslation();
  const [ended, setEnded] = useState('');
  const date = (iso: string) => longDate(iso, i18n.language);
  const reason = t(`delays.reason.${delay.reason}`);
  const who = people.find((p) => p.id === delay.person_id)?.name;
  return (
    <li className="mb-4">
      <p>
        <strong>{reason}</strong>
        {who && ` (${who})`}
        {': '}
        {delay.ended_on
          ? t('delays.from', { from: date(delay.began_on), to: date(delay.ended_on) })
          : t('delays.since', { from: date(delay.began_on) })}
      </p>
      {mayRecord && !delay.ended_on && (
        <div className="mt-2">
          <TextField
            id={`delay-end-${delay.id}`}
            type="date"
            label={t('delays.endLabel', { reason })}
            value={ended}
            onChange={setEnded}
          />
          <Button
            busy={saving || !ended}
            onClick={() => void save((token) => endDelay(late, delay.id, ended, token))}
          >
            {t('delays.end')}
          </Button>
        </div>
      )}
      {mayRecord && (
        <div className="mt-2">
          <Button
            busy={saving}
            onClick={() => void save((token) => retractDelay(late, delay.id, token))}
          >
            {t('delays.retract', { reason })}
          </Button>
        </div>
      )}
    </li>
  );
}

function RecordForm({
  found,
  people,
  saving,
  save,
  late,
}: {
  found: Delays;
  people: Who[];
  saving: boolean;
  save: Save;
  late: Late;
}) {
  const { t } = useTranslation();
  const [reason, setReason] = useState('');
  const [who, setWho] = useState('');
  const [began, setBegan] = useState('');
  const [ended, setEnded] = useState('');
  const [missing, setMissing] = useState(false);
  const postponed = found.deadline === 'snap_hearing';

  function submit(event: FormEvent) {
    event.preventDefault();
    const incomplete = !reason || !began;
    setMissing(incomplete);
    if (incomplete || saving) return;
    const body = {
      reason: reason as DelayReason,
      began_on: began,
      ...(ended && { ended_on: ended }),
      ...(who && { person_id: who }),
    };
    void save(
      (token) => recordDelay(late, body, token),
      () => {
        setReason('');
        setWho('');
        setBegan('');
        setEnded('');
      },
    );
  }

  return (
    <form noValidate autoComplete="off" onSubmit={submit}>
      <h3 className="mb-2 font-semibold">{t('delays.add')}</h3>
      <SelectField
        id="delay-reason"
        label={t('delays.reasonLabel')}
        hint={t('delays.reasonHint')}
        value={reason}
        onChange={setReason}
        options={found.reasons.map((r) => ({
          value: r.reason,
          label: `${t(`delays.reason.${r.reason}`)} (${r.citation})`,
        }))}
      />
      {people.length > 1 && (
        <SelectField
          id="delay-person"
          label={t('delays.personLabel')}
          required={false}
          blank={t('delays.everyone')}
          value={who}
          onChange={setWho}
          options={people.map((p) => ({ value: p.id, label: p.name }))}
        />
      )}
      <TextField
        id="delay-began"
        type="date"
        label={t(postponed ? 'delays.setFor' : 'delays.beganLabel')}
        value={began}
        onChange={setBegan}
      />
      <TextField
        id="delay-ended"
        type="date"
        label={t(postponed ? 'delays.putOffTo' : 'delays.endedLabel')}
        hint={postponed ? undefined : t('delays.endedHint')}
        required={postponed}
        value={ended}
        onChange={setEnded}
      />
      {missing && (
        <p role="alert" className="mb-4 font-semibold text-red-800">
          {t('delays.missing')}
        </p>
      )}
      <Button type="submit" busy={saving}>
        {t('delays.submit')}
      </Button>
    </form>
  );
}

export function DelaysPanel({
  late,
  mayRecord,
  people = [],
}: {
  late: Late;
  mayRecord: boolean;
  people?: Who[];
}) {
  const { t } = useTranslation();
  const { user } = useAuth();
  const client = useQueryClient();
  const key = ['delays', 'hearing' in late ? late.hearing : late.application];
  const query = usePrivateQuery(key, (token) => getDelays(late, token));
  const [saving, setSaving] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);

  const save: Save = async (write, done) => {
    setSaving(true);
    setProblem(null);
    setSaved(false);
    try {
      const now = await write(user?.access_token as string);
      client.setQueryData(['private', user?.profile.sub, ...key], now);
      setSaved(true);
      done?.();
    } catch (error) {
      setProblem(problemOf(error));
    }
    setSaving(false);
  };

  return (
    <section className="mb-6">
      <h2 className="mb-2 text-xl font-bold">{t('delays.title')}</h2>
      <Loaded query={query} loading={t('delays.loading')} problem={() => t('delays.error')}>
        {(found) => (
          <>
            <p className="mb-4">{t(`delays.about.${found.deadline}`)}</p>
            {found.delays.length === 0 ? (
              <p className="mb-4">{t('delays.none')}</p>
            ) : (
              <ul className="mb-4 list-disc pl-6">
                {found.delays.map((delay) => (
                  <OnRecord
                    key={delay.id}
                    delay={delay}
                    mayRecord={mayRecord}
                    people={people}
                    saving={saving}
                    save={save}
                    late={late}
                  />
                ))}
              </ul>
            )}
            {problem && (
              <p role="alert" className="mb-4 border-l-8 border-red-800 bg-red-50 p-4">
                {t([`delays.problem.${problem}`, 'delays.problem.error'])}
              </p>
            )}
            <p role="status" className="mb-4">
              {saved && t('delays.saved')}
            </p>
            {/* A SNAP household has one postponement, so there is nothing to add to it. */}
            {mayRecord && !(found.deadline === 'snap_hearing' && found.delays.length > 0) && (
              <RecordForm found={found} people={people} saving={saving} save={save} late={late} />
            )}
          </>
        )}
      </Loaded>
    </section>
  );
}
