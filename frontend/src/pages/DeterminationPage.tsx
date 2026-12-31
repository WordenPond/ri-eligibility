import { useQueryClient } from '@tanstack/react-query';
import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Link, useParams } from 'react-router-dom';

import { Guard } from '../auth/Guard';
import { useAuth } from '../auth/useAuth';
import { usePrivateQuery } from '../auth/usePrivateQuery';
import { AskForHearing } from '../case/AskForHearing';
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
import { longDate } from '../lib/format';
import { listHearings } from '../lib/hearings';
import {
  getApplication,
  kindOfRule,
  listApplicationDeterminations,
  type SsiApplication,
  type MedicaidKind,
} from '../lib/ssiApplications';
import { getSnapApplication, type SnapApplication } from '../lib/snapApplications';

/** A determination calls people by their id, so their names come from the application, which
 * depends on the program. The programs counted by the SSI method decide each person on their own,
 * and the list of their decisions says whom each is about. EAD and LTSS share a program, so which
 * one decided is known by its rule. */
type Found =
  | {
      ssi: {
        kind: MedicaidKind;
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

const applicationOf = (found: Found): string =>
  ('ssi' in found ? found.ssi : found.snap).application.application_id;

/** Who may ask for a hearing on it: SNAP decides a household, Medicaid each person alone. */
const householdOf = (found: Found) =>
  'ssi' in found
    ? []
    : found.snap.application.people.map((p) => ({
        id: p.person_id,
        name: `${p.given_name} ${p.family_name}`,
      }));

type OnProgram = (kind: MedicaidKind | null) => void;

/** Tells the page which program it shows, for its heading. */
function Shown({ found, onProgram }: { found: Found; onProgram: OnProgram }) {
  const kind = 'ssi' in found ? found.ssi.kind : null;
  useEffect(() => onProgram(kind), [kind, onProgram]);
  return 'ssi' in found ? <SsiResult {...found.ssi} /> : <Result {...found.snap} />;
}

/** The hearings asked for on this decision, each with its page. */
function Hearings({
  applicationId,
  determinationId,
}: {
  applicationId: string;
  determinationId: string;
}) {
  const { t, i18n } = useTranslation();
  const query = usePrivateQuery(['hearings', applicationId], (token) =>
    listHearings(applicationId, token),
  );
  return (
    <Loaded
      query={query}
      loading={t('hearing.list.loading')}
      problem={() => t('hearing.list.error')}
    >
      {(all) => {
        const asked = all.filter((h) => h.determination_id === determinationId);
        return asked.length === 0 ? null : (
          <section className="mt-6">
            <h2 className="mb-2 text-lg font-semibold">{t('hearing.list.title')}</h2>
            <ul className="list-disc pl-6">
              {asked.map((h) => (
                <li key={h.id}>
                  <Link to={`/hearings/${h.id}`} className="underline">
                    {t('hearing.list.asked', { date: longDate(h.requested_on, i18n.language) })}
                  </Link>
                </li>
              ))}
            </ul>
          </section>
        );
      }}
    </Loaded>
  );
}

function Decision({
  id,
  onProgram,
  canRequestHearing,
}: {
  id: string;
  onProgram: OnProgram;
  canRequestHearing: boolean;
}) {
  const { t } = useTranslation();
  const { user } = useAuth();
  const client = useQueryClient();
  const query = usePrivateQuery(['determination', id], (token) => read(id, token));
  return (
    <Loaded
      query={query}
      loading={t('result.loading')}
      problem={(status) => t(status === 404 || status === 422 ? 'result.notFound' : 'result.error')}
    >
      {(found) => (
        <>
          <Shown found={found} onProgram={onProgram} />
          {canRequestHearing && (
            <>
              <Hearings applicationId={applicationOf(found)} determinationId={id} />
              <AskForHearing
                determinationId={id}
                people={householdOf(found)}
                medicaid={'ssi' in found}
                onAsked={() =>
                  void client.invalidateQueries({
                    queryKey: ['private', user?.profile.sub, 'hearings'],
                  })
                }
              />
            </>
          )}
        </>
      )}
    </Loaded>
  );
}

export function DeterminationPage() {
  const { t } = useTranslation();
  const { determinationId = '' } = useParams();
  const [kind, setKind] = useState<MedicaidKind | null>(null);
  return (
    <Page title={t(kind ? `${kind}.result.title` : 'result.title')}>
      <p className="mb-4">{t('decide.unofficial')}</p>
      <Guard
        signedOut={t('result.signedOut')}
        permission="determination:read"
        noPermission={t('result.noPermission')}
      >
        {(me) => (
          <Decision
            id={determinationId}
            onProgram={setKind}
            canRequestHearing={me.permissions.includes('hearing:record')}
          />
        )}
      </Guard>
    </Page>
  );
}
