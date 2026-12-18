/**
 * What to do with an answer that needs proof, beside others that are proved. Recording it makes
 * decisions wait for its proof, so the worker chooses: docs/architecture/snap-answers.md.
 */
import type { ReactNode } from 'react';
import { Link } from 'react-router-dom';

import { Button } from '../components/Button';
import type { RecordWords } from './useRecordWords';

export function ProofChoice({
  words: { t },
  applicationId,
  onProve,
  onWait,
}: {
  words: RecordWords;
  applicationId: string;
  onProve: () => void;
  onWait: () => void;
}) {
  const choices: [key: string, way: ReactNode][] = [
    [
      'decide',
      <Link
        key="decide"
        to={`/snap/applications/${applicationId}`}
        className="inline-block rounded bg-rigov-navy-800 px-4 py-2 text-white no-underline hover:bg-rigov-navy-900 hover:text-white"
      >
        {t('record.choice.decide')}
      </Link>,
    ],
    [
      'prove',
      <Button key="prove" onClick={onProve}>
        {t('record.choice.prove')}
      </Button>,
    ],
    [
      'wait',
      <Button key="wait" onClick={onWait}>
        {t('record.choice.wait')}
      </Button>,
    ],
  ];
  return (
    <div className="mt-4">
      <h4 className="mb-2 font-semibold">{t('record.choice.title')}</h4>
      <ul>
        {choices.map(([key, way]) => (
          <li key={key} className="mb-4">
            {way}
            <p className="mt-1">{t(`record.choice.${key}Text`)}</p>
          </li>
        ))}
      </ul>
    </div>
  );
}
