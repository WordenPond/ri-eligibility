import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useParams } from 'react-router-dom';

import { Guard } from '../auth/Guard';
import { usePrivateQuery } from '../auth/usePrivateQuery';
import { Loaded } from '../components/Loaded';
import { Page } from '../components/Page';
import { Result } from '../determination/Result';
import { SsiResult } from '../determination/SsiResult';
import {
  getDetermination,
  getNoticeDeliveries,
  type Determination,
  type NoticeDelivery,
} from '../lib/determinations';
import {
  getApplication,
  kindOfRule,
  listApplicationDeterminations,
  type SsiApplication,
  type SsiKind,
} from '../lib/ssiApplications';
import { getSnapApplication, type SnapApplication } from '../lib/snapApplications';

/** A determination calls people by their id, so their names come from the application, which
 * depends on the program. The programs counted by the SSI method decide each person on their own,
 * and the list of their decisions says whom each is about. EAD and LTSS share a program, so which
 * one decided is known by its rule. */
type Found =
  | {
      ssi: {
        kind: SsiKind;
        determination: Determination;
        application: SsiApplication;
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
  const kind = kindOfRule(determination.rule_id);
  if (kind) {
    const [application, decisions] = await Promise.all([
      getApplication(kind, applicationId, token),
      listApplicationDeterminations(kind, applicationId, token),
    ]);
    const person =
      decisions.find((d) => d.determination_id === id)?.person_id ?? application.applicant;
    return { ssi: { kind, determination, application, person, deliveries: await deliveries() } };
  }
  const application = await getSnapApplication(applicationId, token);
  return { snap: { determination, application, deliveries: await deliveries() } };
}

type OnProgram = (kind: SsiKind | null) => void;

/** Tells the page which program it shows, for its heading. */
function Shown({ found, onProgram }: { found: Found; onProgram: OnProgram }) {
  const kind = 'ssi' in found ? found.ssi.kind : null;
  useEffect(() => onProgram(kind), [kind, onProgram]);
  return 'ssi' in found ? <SsiResult {...found.ssi} /> : <Result {...found.snap} />;
}

function Decision({ id, onProgram }: { id: string; onProgram: OnProgram }) {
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
  const [kind, setKind] = useState<SsiKind | null>(null);
  return (
    <Page title={t(kind ? `${kind}.result.title` : 'result.title')}>
      <p className="mb-4">{t('decide.unofficial')}</p>
      <Guard
        signedOut={t('result.signedOut')}
        permission="determination:read"
        noPermission={t('result.noPermission')}
      >
        {() => <Decision id={determinationId} onProgram={setKind} />}
      </Guard>
    </Page>
  );
}
