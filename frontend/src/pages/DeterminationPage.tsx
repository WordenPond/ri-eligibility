import { useTranslation } from 'react-i18next';
import { useParams } from 'react-router-dom';

import { Guard } from '../auth/Guard';
import { usePrivateQuery } from '../auth/usePrivateQuery';
import { Loaded } from '../components/Loaded';
import { Page } from '../components/Page';
import { Result } from '../determination/Result';
import { getDetermination, getNoticeDeliveries } from '../lib/determinations';
import { getSnapApplication } from '../lib/snapApplications';

/** A determination calls people by their id, so their names come from the application. */
async function read(id: string, token: string) {
  const determination = await getDetermination(id, token);
  const application = await getSnapApplication(determination.application_id, token);
  // The record of notices given is supplementary, so its failure must not hide the decision.
  const deliveries = await getNoticeDeliveries(id, token).catch(() => []);
  return { determination, application, deliveries };
}

function Decision({ id }: { id: string }) {
  const { t } = useTranslation();
  const query = usePrivateQuery(['determination', id], (token) => read(id, token));
  return (
    <Loaded
      query={query}
      loading={t('result.loading')}
      problem={(status) => t(status === 404 || status === 422 ? 'result.notFound' : 'result.error')}
    >
      {(found) => <Result {...found} />}
    </Loaded>
  );
}

export function DeterminationPage() {
  const { t } = useTranslation();
  const { determinationId = '' } = useParams();
  return (
    <Page title={t('result.title')}>
      <p className="mb-4">{t('decide.unofficial')}</p>
      <Guard
        signedOut={t('result.signedOut')}
        permission="determination:read"
        noPermission={t('result.noPermission')}
      >
        {() => <Decision id={determinationId} />}
      </Guard>
    </Page>
  );
}
