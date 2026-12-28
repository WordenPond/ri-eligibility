import { useState, type FormEvent } from 'react';
import { useTranslation } from 'react-i18next';
import { useSearchParams } from 'react-router-dom';

import { Button } from './Button';
import { TextField } from './fields';

/** The most days the API counts at once. */
export const MAX_PERIOD_DAYS = 92;

/** Whether the API would count these days: both given, in order, at most ``MAX_PERIOD_DAYS``. */
export function periodOk(since: string, until: string): boolean {
  const day = /^\d{4}-\d{2}-\d{2}$/;
  if (!day.test(since) || !day.test(until)) return false;
  const days = (Date.parse(`${until}T00:00:00Z`) - Date.parse(`${since}T00:00:00Z`)) / 86_400_000;
  return days >= 0 && days < MAX_PERIOD_DAYS;
}

/** Which days to count: both in Rhode Island, both included, at most 92 (the API refuses more). */
export function PeriodForm({ since, until }: { since: string; until: string }) {
  const { t } = useTranslation();
  const [, setParams] = useSearchParams();
  const [from, setFrom] = useState(since);
  const [to, setTo] = useState(until);
  const [refused, setRefused] = useState(false);
  function show(event: FormEvent) {
    event.preventDefault();
    // Checked here too, so that the form stays on screen with what was typed.
    if (!periodOk(from, to)) {
      setRefused(true);
      return;
    }
    setRefused(false);
    setParams({ since: from, until: to });
  }
  return (
    <form onSubmit={show} className="mb-6" aria-label={t('supervisor.period.label')}>
      <p className="mb-2">{t('supervisor.period.hint')}</p>
      {refused && (
        <p role="alert" className="mb-2 border-l-8 border-red-800 bg-red-50 p-4">
          {t('supervisor.period.refused')}
        </p>
      )}
      <div className="flex flex-wrap gap-4">
        <TextField
          id="since"
          type="date"
          label={t('supervisor.period.since')}
          value={from}
          onChange={setFrom}
        />
        <TextField
          id="until"
          type="date"
          label={t('supervisor.period.until')}
          value={to}
          onChange={setTo}
        />
      </div>
      <Button primary type="submit">
        {t('supervisor.period.show')}
      </Button>
    </form>
  );
}
