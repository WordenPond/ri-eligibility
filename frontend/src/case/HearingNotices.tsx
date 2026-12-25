/** Whether the household was told of the day of its hearing, and of how it ended, with the notice
 * to give; and a hearing that goes on after all (docs/architecture/appeals.md#notices, #47). */
import { useState, type FormEvent } from 'react';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router-dom';

import { useAuth } from '../auth/useAuth';
import { Button } from '../components/Button';
import { TextField } from '../components/fields';
import { longDate } from '../lib/format';
import { reopenHearing, type HearingView, type Reopening, type Told } from '../lib/hearings';
import { problemOf } from './useRecords';

/** One notice: given or not, by when, and where to read it and record it as given. */
function OneNotice({ id, kind, told }: { id: string; kind: 'scheduled' | 'decision'; told: Told }) {
  const { t, i18n } = useTranslation();
  const date = (iso: string) => longDate(iso, i18n.language);
  return (
    <div className="mb-4">
      <p>
        {told.given_on
          ? t(`hearing.notices.${kind}.given`, { date: date(told.given_on) })
          : t(`hearing.notices.${kind}.owed`)}{' '}
        {told.copies_owed > 0 && t('hearing.notices.copies', { count: told.copies_owed })}{' '}
        {told.by && told.in_time === null && t('hearing.notices.by', { date: date(told.by) })}
      </p>
      {told.in_time === false && told.by && (
        <p className="my-2 border-l-8 border-amber-700 bg-amber-50 p-4">
          {t(`hearing.notices.${kind}.late`, { date: date(told.by) })}
        </p>
      )}
      <Link to={`/hearings/${id}/notices/${kind}`} className="underline">
        {t(`hearing.notices.${kind}.open`)}
      </Link>
    </div>
  );
}

export function HearingNotices({ view }: { view: HearingView }) {
  const { t } = useTranslation();
  const { request, day_notice: day, decision_notice: decision } = view;
  if (!day && !decision) return null;
  return (
    <section className="mb-6">
      <h2 className="mb-2 text-xl font-bold">{t('hearing.notices.title')}</h2>
      {day && <OneNotice id={request.id} kind="scheduled" told={day} />}
      {decision && <OneNotice id={request.id} kind="decision" told={decision} />}
    </section>
  );
}

/** Records that a hearing which was over goes on: the household took its withdrawal back, or the
 * hearing officer found good cause for not appearing. */
export function ReopenHearing({
  view,
  reason,
  onReopened,
}: {
  view: HearingView;
  reason: Reopening;
  onReopened: () => void;
}) {
  const { t, i18n } = useTranslation();
  const { user } = useAuth();
  const [day, setDay] = useState('');
  const [saving, setSaving] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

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
      await reopenHearing(view.request.id, reason, day, user?.access_token as string);
      onReopened();
    } catch (error) {
      setProblem(problemOf(error));
      setSaving(false);
    }
  }

  return (
    <section className="mb-6">
      <h2 className="mb-2 text-xl font-bold">{t(`hearing.reopen.${reason}.title`)}</h2>
      <p className="mb-4">
        {t(`hearing.reopen.${reason}.about`)}{' '}
        {view.reinstate_until &&
          t('hearing.reopen.until', { date: longDate(view.reinstate_until, i18n.language) })}
      </p>
      <form noValidate autoComplete="off" onSubmit={(event) => void submit(event)}>
        <TextField
          id="hearing-reopen-day"
          type="date"
          label={t('hearing.reopen.day')}
          value={day}
          onChange={setDay}
        />
        {problem && (
          <p role="alert" className="mb-4 border-l-8 border-red-800 bg-red-50 p-4">
            {t([`hearing.reopen.problem.${problem}`, 'hearing.reopen.problem.error'])}
          </p>
        )}
        <Button type="submit" busy={saving}>
          {t(`hearing.reopen.${reason}.submit`)}
        </Button>
      </form>
    </section>
  );
}
