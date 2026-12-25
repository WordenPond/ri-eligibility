/**
 * The electronic checks of a SNAP application (#43): docs/architecture/snap-answers.md. The API
 * answers in counts; what was found is in the records on this page, which are read again.
 */
import { useState } from 'react';
import { useTranslation } from 'react-i18next';

import { checkedWords } from '../case/checkedWords';
import { Outcome } from '../case/Outcome';
import { useSend } from '../case/useSend';
import { Button } from '../components/Button';
import type { Checked } from '../lib/medicaidChecks';
import { runSnapCheck, type SnapCheck } from '../lib/snapAnswers';

export function SnapChecks({
  applicationId,
  refresh,
}: {
  applicationId: string;
  refresh: () => Promise<unknown>;
}) {
  const { t } = useTranslation();
  const [done, setDone] = useState<{ check: SnapCheck; result: Checked } | null>(null);
  const { send, ...sending } = useSend();

  const said = () => {
    if (!done) return '';
    const { check, result } = done;
    // Someone asked about whose status wasn't confirmed: the form is the worker's to send.
    const unconfirmed = check === 'status' && result.asked > (result.confirmed ?? 0);
    return [
      checkedWords(t, check, result),
      ...(unconfirmed ? [t('record.checks.unconfirmed')] : []),
      t('record.checks.next'),
    ].join(' ');
  };

  const ask = (check: SnapCheck) =>
    void send(
      async (token) => {
        const result = await runSnapCheck(applicationId, check, token);
        // Recorded whether or not they can be read again; the page says so if they can't.
        await refresh();
        return result;
      },
      (result) => setDone({ check, result }),
    );

  return (
    <section className="mb-8">
      <h2 className="mb-2 text-xl font-bold">{t('checks.askTitle')}</h2>
      <p className="mb-2">{t('record.checks.about')}</p>
      <ul className="mb-4 list-disc pl-6">
        <li>{t('record.checks.income')}</li>
        <li>{t('record.checks.status')}</li>
      </ul>
      <div className="mb-4 flex flex-wrap gap-4">
        <Button busy={sending.busy} onClick={() => ask('income')}>
          {t('record.checks.askIncome')}
        </Button>
        <Button busy={sending.busy} onClick={() => ask('status')}>
          {t('checks.ask.status')}
        </Button>
      </div>
      <Outcome sending={sending} saved={said()} />
    </section>
  );
}
