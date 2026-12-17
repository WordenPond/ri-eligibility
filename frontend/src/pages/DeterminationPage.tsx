import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useParams } from 'react-router-dom';

import { Guard } from '../auth/Guard';
import { usePrivateQuery } from '../auth/usePrivateQuery';
import { Loaded } from '../components/Loaded';
import { Page } from '../components/Page';
import { MspResult } from '../determination/MspResult';
import { Result } from '../determination/Result';
import {
  getDetermination,
  getNoticeDeliveries,
  type Determination,
  type NoticeDelivery,
} from '../lib/determinations';
import {
  getMspApplication,
  listMspDeterminations,
  type MspApplication,
} from '../lib/mspApplications';
import { getSnapApplication, type SnapApplication } from '../lib/snapApplications';

/** A determination calls people by their id, so their names come from the application, which
 * depends on the program. A Medicare Savings Program decides each person on its own, and the list
 * of its decisions says whom each is about. */
type Found =
  | {
      msp: {
        determination: Determination;
        application: MspApplication;
        person: string;
        deliveries: NoticeDelivery[];
      };
    }
  | {
      snap: {
        determination: Determination;
        application: SnapApplication;
        deliveries: NoticeDelivery[];
      };
    };

async function read(id: string, token: string): Promise<Found> {
  const determination = await getDetermination(id, token);
  const applicationId = determination.application_id;
  // The record of notices given is supplementary, so its failure must not hide the decision.
  const deliveries = () => getNoticeDeliveries(id, token).catch((): NoticeDelivery[] => []);
  if (determination.program === 'msp') {
    const [application, decisions] = await Promise.all([
      getMspApplication(applicationId, token),
      listMspDeterminations(applicationId, token),
    ]);
    const person =
      decisions.find((d) => d.determination_id === id)?.person_id ?? application.applicant;
    return { msp: { determination, application, person, deliveries: await deliveries() } };
  }
  const application = await getSnapApplication(applicationId, token);
  return { snap: { determination, application, deliveries: await deliveries() } };
}

/** Tells the page which program it shows, for its heading. */
function Shown({ found, onProgram }: { found: Found; onProgram: (msp: boolean) => void }) {
  const msp = 'msp' in found;
  useEffect(() => onProgram(msp), [msp, onProgram]);
  return 'msp' in found ? <MspResult {...found.msp} /> : <Result {...found.snap} />;
}

function Decision({ id, onProgram }: { id: string; onProgram: (msp: boolean) => void }) {
  const { t } = useTranslation();
  const query = usePrivateQuery(['determination', id], (token) => read(id, token));
  return (
    <Loaded
      query={query}
      loading={t('result.loading')}
      problem={(status) => t(status === 404 || status === 422 ? 'result.notFound' : 'result.error')}
    >
      {(found) => <Shown found={found} onProgram={onProgram} />}
    </Loaded>
  );
}

export function DeterminationPage() {
  const { t } = useTranslation();
  const { determinationId = '' } = useParams();
  const [msp, setMsp] = useState(false);
  return (
    <Page title={t(msp ? 'msp.result.title' : 'result.title')}>
      <p className="mb-4">{t('decide.unofficial')}</p>
      <Guard
        signedOut={t('result.signedOut')}
        permission="determination:read"
        noPermission={t('result.noPermission')}
      >
        {() => <Decision id={determinationId} onProgram={setMsp} />}
      </Guard>
    </Page>
  );
}
