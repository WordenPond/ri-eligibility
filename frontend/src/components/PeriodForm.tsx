import { useState, type FormEvent } from 'react';
import { useTranslation } from 'react-i18next';
import { useSearchParams } from 'react-router-dom';

import { Button } from './Button';
import { TextField } from './fields';

/** Which days to count: both in Rhode Island, both included, at most 92 (the API refuses more). */
export function PeriodForm({ since, until }: { since: string; until: string }) {
  const { t } = useTranslation();
  const [, setParams] = useSearchParams();
  const [from, setFrom] = useState(since);
  const [to, setTo] = useState(until);
  function show(event: FormEvent) {
    event.preventDefault();
    setParams({ since: from, until: to });
  }
  return (
    <form onSubmit={show} className="mb-6" aria-label={t('supervisor.period.label')}>
      <p className="mb-2">{t('supervisor.period.hint')}</p>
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
