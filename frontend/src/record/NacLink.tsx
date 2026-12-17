import { useTranslation } from 'react-i18next';
import { Link } from 'react-router-dom';

import { useMe } from '../auth/useMe';

/** The way to an application's National Accuracy Clearinghouse queries (#37), for those who may
 * record them. */
export function NacLink({ applicationId }: { applicationId: string }) {
  const { t } = useTranslation();
  if (!useMe().data?.permissions.includes('evidence:record')) return null;
  return (
    <p className="mb-4">
      <Link to={`/snap/applications/${applicationId}/nac`} className="underline">
        {t('nac.link')}
      </Link>
    </p>
  );
}
