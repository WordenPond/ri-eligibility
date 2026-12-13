import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';

import { Page } from '../components/Page';
import { getHealth } from '../lib/api';

export function StatusPage() {
  const { t } = useTranslation();
  const health = useQuery({ queryKey: ['health'], queryFn: getHealth, retry: false });

  let state: string;
  if (health.isPending) state = t('status.checking');
  else if (health.isSuccess && health.data.status === 'ok') state = t('status.ok');
  else state = t('status.down');

  return (
    <Page title={t('status.title')}>
      <p className="mb-4">{t('status.intro')}</p>
      <dl className="grid grid-cols-[auto_1fr] gap-x-4">
        <dt className="font-semibold">{t('status.api')}</dt>
        <dd>
          <span role="status" aria-live="polite">
            {state}
          </span>
        </dd>
      </dl>
    </Page>
  );
}
