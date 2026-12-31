import { useTranslation } from 'react-i18next';

import type { Sending } from './useSend';

/** What came of something recorded: a refusal in words, or that it is on record. */
export function Outcome({ sending, saved }: { sending: Sending; saved: string }) {
  const { t } = useTranslation();
  const { problem } = sending;
  return (
    <>
      {problem && (
        <p role="alert" className="mb-4 border-l-8 border-red-800 bg-red-50 p-4">
          {t([`checks.problem.${problem}`, 'checks.problem.error'])}
        </p>
      )}
      <p role="status" className="mb-4">
        {sending.saved && saved}
      </p>
    </>
  );
}
