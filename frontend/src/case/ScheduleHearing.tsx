/** Sets or changes the day of a hearing, or of the adjustment conference that can come before it
 * (docs/architecture/appeals.md, #47). The time typed is the time in Rhode Island. */
import { useState, type FormEvent } from 'react';
import { useTranslation } from 'react-i18next';

import { useAuth } from '../auth/useAuth';
import { Button } from '../components/Button';
import { CheckField, TextField } from '../components/fields';
import { scheduleHearing, type HearingView } from '../lib/hearings';
import { problemOf } from './useRecords';

export function ScheduleHearing({ view, onSet }: { view: HearingView; onSet: () => void }) {
  const { t } = useTranslation();
  const { user } = useAuth();
  const [day, setDay] = useState('');
  const [time, setTime] = useState('');
  const [place, setPlace] = useState('');
  const [conference, setConference] = useState(false);
  const [less, setLess] = useState(false);
  const [saving, setSaving] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (saving) return;
    setSaved(false);
    if (!day || !time) {
      setProblem('missing');
      return;
    }
    setSaving(true);
    setProblem(null);
    try {
      await scheduleHearing(
        view.request.id,
        {
          scheduled_for: `${day}T${time}`,
          adjustment_conference: conference,
          ...(place && { location: place }),
          ...(less && { less_notice: true }),
        },
        user?.access_token as string,
      );
      setSaved(true);
      setDay('');
      setTime('');
      setPlace('');
      setConference(false);
      setLess(false);
      onSet();
    } catch (error) {
      setProblem(problemOf(error));
    }
    setSaving(false);
  }

  return (
    <section className="mb-6">
      <h2 className="mb-2 text-xl font-bold">
        {t(view.schedule ? 'hearing.schedule.change' : 'hearing.schedule.title')}
      </h2>
      <p className="mb-4">{t('hearing.schedule.about')}</p>
      <form noValidate autoComplete="off" onSubmit={(event) => void submit(event)}>
        <TextField
          id="hearing-set-day"
          type="date"
          label={t('hearing.schedule.day')}
          value={day}
          onChange={setDay}
        />
        <TextField
          id="hearing-set-time"
          type="time"
          label={t('hearing.schedule.time')}
          hint={t('hearing.schedule.timeHint')}
          value={time}
          onChange={setTime}
        />
        <TextField
          id="hearing-set-place"
          label={t('hearing.schedule.place')}
          hint={t('hearing.schedule.placeHint')}
          required={false}
          maxLength={200}
          value={place}
          onChange={setPlace}
        />
        {view.request.program === 'snap' && (
          <>
            <CheckField
              id="hearing-set-conference"
              label={t('hearing.schedule.conference')}
              checked={conference}
              onChange={setConference}
            />
            <CheckField
              id="hearing-set-less"
              label={t('hearing.schedule.lessNotice')}
              checked={less}
              onChange={setLess}
            />
          </>
        )}
        {problem && (
          <p role="alert" className="mb-4 border-l-8 border-red-800 bg-red-50 p-4">
            {t([`hearing.schedule.problem.${problem}`, 'hearing.schedule.problem.error'])}
          </p>
        )}
        <Button type="submit" busy={saving}>
          {t('hearing.schedule.submit')}
        </Button>
      </form>
      <p role="status" className="mt-2">
        {saved && t('hearing.schedule.saved')}
      </p>
    </section>
  );
}
