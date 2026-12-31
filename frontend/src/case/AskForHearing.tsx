/**
 * Records that a household asked for a fair hearing on a decision (docs/architecture/appeals.md,
 * #47). The day they asked decides whether benefits go on and when the hearing is to be decided by,
 * so it is asked, never taken to be the day this is typed.
 */
import { useState, type FormEvent } from 'react';
import { useTranslation } from 'react-i18next';

import { useAuth } from '../auth/useAuth';
import { Button } from '../components/Button';
import { CheckField, SelectField, TextField, YesNoField } from '../components/fields';
import { requestHearing, type HearingChannel } from '../lib/hearings';
import { problemOf, type Who } from './useRecords';

const CHANNELS: HearingChannel[] = ['phone', 'in_person', 'by_mail', 'online'];

export function AskForHearing({
  determinationId,
  people,
  medicaid,
  onAsked,
}: {
  determinationId: string;
  /** Who may ask, when the decision is about several: any of a SNAP household. */
  people: Who[];
  medicaid: boolean;
  onAsked: () => void;
}) {
  const { t } = useTranslation();
  const { user } = useAuth();
  const [who, setWho] = useState('');
  const [day, setDay] = useState('');
  const [channel, setChannel] = useState<HearingChannel>('phone');
  const [goOn, setGoOn] = useState('yes');
  const [expedited, setExpedited] = useState(false);
  const [reason, setReason] = useState('');
  const [saving, setSaving] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [asked, setAsked] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (saving) return;
    if (!day) {
      setProblem('missing');
      return;
    }
    setSaving(true);
    setProblem(null);
    try {
      await requestHearing(
        {
          determination_id: determinationId,
          requested_on: day,
          channel,
          continued_benefits_elected: goOn === 'yes',
          expedited,
          ...(reason && { reason }),
          ...(who && { person_id: who }),
        },
        user?.access_token as string,
      );
      setAsked(true);
      onAsked();
    } catch (error) {
      setProblem(problemOf(error));
    }
    setSaving(false);
  }

  if (asked)
    return (
      <p role="status" className="mt-6">
        {t('hearing.request.recorded')}
      </p>
    );

  return (
    <section className="mt-6">
      <h2 className="mb-2 text-lg font-semibold">{t('hearing.request.title')}</h2>
      <form noValidate autoComplete="off" onSubmit={(event) => void submit(event)}>
        {people.length > 1 && (
          <SelectField
            id="hearing-person"
            label={t('hearing.request.personLabel')}
            required={false}
            blank={t('hearing.request.applicant')}
            value={who}
            onChange={setWho}
            options={people.map((p) => ({ value: p.id, label: p.name }))}
          />
        )}
        <TextField
          id="hearing-day"
          type="date"
          label={t('hearing.request.dayLabel')}
          hint={t('hearing.request.dayHint')}
          value={day}
          onChange={setDay}
        />
        <SelectField
          id="hearing-channel"
          label={t('hearing.request.channelLabel')}
          value={channel}
          onChange={(value) => setChannel(value as HearingChannel)}
          options={CHANNELS.map((c) => ({ value: c, label: t(`hearing.request.channel.${c}`) }))}
        />
        <YesNoField
          id="hearing-go-on"
          label={t('hearing.request.goOnLabel')}
          hint={t('hearing.request.goOnHint')}
          value={goOn}
          onChange={setGoOn}
        />
        {medicaid && (
          <CheckField
            id="hearing-expedited"
            label={t('hearing.request.expedited')}
            checked={expedited}
            onChange={setExpedited}
          />
        )}
        <TextField
          id="hearing-reason"
          label={t('hearing.request.reasonLabel')}
          required={false}
          value={reason}
          onChange={setReason}
        />
        <Button primary type="submit" busy={saving}>
          {t('hearing.request.submit')}
        </Button>
      </form>
      {problem && (
        <p role="alert" className="mt-4 border-l-8 border-red-800 bg-red-50 p-4">
          {t([`hearing.request.problem.${problem}`, 'hearing.request.problem.error'])}
        </p>
      )}
    </section>
  );
}
