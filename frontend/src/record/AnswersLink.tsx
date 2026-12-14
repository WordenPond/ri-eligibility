import { useTranslation } from 'react-i18next';
import { Link } from 'react-router-dom';

import { useMe } from '../auth/useMe';

/** The way to an application's answers and proof, for those who may record them. */
export function AnswersLink({ applicationId }: { applicationId: string }) {
  const { t } = useTranslation();
  if (!useMe().data?.permissions.includes('evidence:record')) return null;
  return (
    <p className="mb-4">
      <Link to={`/snap/applications/${applicationId}/answers`} className="underline">
        {t('record.link')}
      </Link>
    </p>
  );
}
