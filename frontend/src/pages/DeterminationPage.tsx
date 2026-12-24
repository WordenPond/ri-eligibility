import { useQueryClient } from '@tanstack/react-query';
import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Link, useParams } from 'react-router-dom';

import { Guard } from '../auth/Guard';
import { useAuth } from '../auth/useAuth';
import { usePrivateQuery } from '../auth/usePrivateQuery';
import { Button } from '../components/Button';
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
import { ApiError } from '../lib/api';
import { longDate, todayInRhodeIsland } from '../lib/format';
import { listHearings, requestHearing, type HearingChannel } from '../lib/hearings';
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

type OnProgram = (kind: MedicaidKind | null) => void;

/** Tells the page which program it shows, for its heading. */
function Shown({ found, onProgram }: { found: Found; onProgram: OnProgram }) {
  const kind = 'ssi' in found ? found.ssi.kind : null;
  useEffect(() => onProgram(kind), [kind, onProgram]);
  return 'ssi' in found ? <SsiResult {...found.ssi} /> : <Result {...found.snap} />;
}

/** Why a hearing request could not be recorded: the key of the words that say so. */
function hearingProblemOf(error: unknown): string {
  if (!(error instanceof ApiError)) return 'error';
  if (error.status === 401) return 'signedOut';
  if (error.status === 403) return 'forbidden';
  if (error.status === 404) return 'notFound';
  return error.issues[0]?.type ?? 'error';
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

/** Records that the household asked for a fair hearing on this determination (#47). */
function RequestHearing({
  determinationId,
  onRequested,
}: {
  determinationId: string;
  onRequested: () => void;
}) {
  const { t } = useTranslation();
  const { user } = useAuth();
  const [channel, setChannel] = useState<HearingChannel>('phone');
  const [reason, setReason] = useState('');
  const [saving, setSaving] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [requested, setRequested] = useState(false);

  async function request() {
    setSaving(true);
    setProblem(null);
    try {
      await requestHearing(
        {
          determination_id: determinationId,
          requested_on: todayInRhodeIsland(),
          channel,
          ...(reason && { reason }),
        },
        user?.access_token as string,
      );
      setRequested(true);
      onRequested();
    } catch (error) {
      setProblem(hearingProblemOf(error));
    } finally {
      setSaving(false);
    }
  }

  if (requested) return <p className="mt-6">{t('hearing.request.recorded')}</p>;

  return (
    <section className="mt-6">
      <h2 className="mb-2 text-lg font-semibold">{t('hearing.request.title')}</h2>
      <div className="flex flex-wrap items-end gap-3">
        <label className="flex flex-col gap-1">
          <span className="font-semibold">{t('hearing.request.channelLabel')}</span>
          <select
            className="rounded border border-slate-500 bg-white px-2 py-1"
            value={channel}
            onChange={(e) => setChannel(e.target.value as HearingChannel)}
          >
            {(['phone', 'in_person', 'by_mail', 'online'] as const).map((c) => (
              <option key={c} value={c}>
                {t(`hearing.request.channel.${c}`)}
              </option>
            ))}
          </select>
        </label>
        <label className="flex flex-col gap-1">
          <span className="font-semibold">{t('hearing.request.reasonLabel')}</span>
          <input
            type="text"
            className="rounded border border-slate-500 bg-white px-2 py-1"
            value={reason}
            onChange={(e) => setReason(e.target.value)}
          />
        </label>
        <Button primary busy={saving} onClick={() => void request()}>
          {t('hearing.request.submit')}
        </Button>
      </div>
      {problem && (
        <p role="alert" className="mt-4 border-l-8 border-red-800 bg-red-50 p-4">
          {t(`hearing.request.problem.${problem}`)}
        </p>
      )}
    </section>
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
              <RequestHearing
                determinationId={id}
                onRequested={() =>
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
