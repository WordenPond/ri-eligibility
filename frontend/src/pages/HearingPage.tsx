import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Link, useParams } from 'react-router-dom';

import { Guard } from '../auth/Guard';
import { useAuth } from '../auth/useAuth';
import { usePrivateQuery } from '../auth/usePrivateQuery';
import { DelaysPanel } from '../case/DelaysPanel';
import { ScheduleHearing } from '../case/ScheduleHearing';
import { Button } from '../components/Button';
import { Loaded } from '../components/Loaded';
import { Page } from '../components/Page';
import { ApiError } from '../lib/api';
import {
  decideHearing,
  getHearing,
  getHearingOfficerView,
  type HearingOfficerView,
  type HearingOutcome,
  type HearingView,
} from '../lib/hearings';
import { longDate, moment, todayInRhodeIsland } from '../lib/format';

const OUTCOMES: HearingOutcome[] = [
  'upheld',
  'reversed',
  'modified',
  'withdrawn',
  'dismissed',
  'no_show',
];
const NEEDS_REDECIDE = new Set<HearingOutcome>(['reversed', 'modified']);

function problemOf(error: unknown): string {
  if (!(error instanceof ApiError)) return 'error';
  if (error.status === 401) return 'signedOut';
  if (error.status === 403) return 'forbidden';
  if (error.status === 404) return 'notFound';
  if (error.status === 409) return 'alreadyDecided';
  return error.issues[0]?.type ?? 'error';
}

function Replay({ replay }: { replay: HearingOfficerView['replay'] }) {
  const { t } = useTranslation();
  return (
    <section className="mb-6">
      <h2 className="mb-2 text-lg font-semibold">{t('hearing.officer.replay.title')}</h2>
      <p>
        {t(
          replay.identical
            ? 'hearing.officer.replay.identical'
            : 'hearing.officer.replay.different',
        )}
      </p>
      {replay.code_changed && <p>{t('hearing.officer.replay.codeChanged')}</p>}
      {replay.differences.length > 0 && (
        <ul className="list-disc pl-6">
          {replay.differences.map((path) => (
            <li key={path}>
              <code>{path}</code>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

/** Records the hearing officer's decision. A reversal or modification needs the month to
 * redecide; it never rewrites the determination under appeal (#47). */
function Decide({ id, onDecided }: { id: string; onDecided: () => void }) {
  const { t } = useTranslation();
  const { user } = useAuth();
  const [outcome, setOutcome] = useState<HearingOutcome>('upheld');
  const [redecideMonth, setRedecideMonth] = useState('');
  const [rationale, setRationale] = useState('');
  const [saving, setSaving] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  async function decide() {
    setSaving(true);
    setProblem(null);
    try {
      await decideHearing(
        id,
        {
          outcome,
          decided_on: todayInRhodeIsland(),
          ...(rationale && { rationale }),
          ...(NEEDS_REDECIDE.has(outcome) && redecideMonth
            ? { redecide_month: `${redecideMonth}-01` }
            : {}),
        },
        user?.access_token as string,
      );
      onDecided();
    } catch (error) {
      setProblem(problemOf(error));
    } finally {
      setSaving(false);
    }
  }

  return (
    <section className="mt-6 border-t border-slate-300 pt-4">
      <h2 className="mb-2 text-lg font-semibold">{t('hearing.officer.decide.title')}</h2>
      <div className="flex flex-wrap items-end gap-3">
        <label className="flex flex-col gap-1">
          <span className="font-semibold">{t('hearing.officer.decide.outcomeLabel')}</span>
          <select
            className="rounded border border-slate-500 bg-white px-2 py-1"
            value={outcome}
            onChange={(e) => setOutcome(e.target.value as HearingOutcome)}
          >
            {OUTCOMES.map((o) => (
              <option key={o} value={o}>
                {t(`hearing.officer.decide.outcome.${o}`)}
              </option>
            ))}
          </select>
        </label>
        {NEEDS_REDECIDE.has(outcome) && (
          <label className="flex flex-col gap-1">
            <span className="font-semibold">{t('hearing.officer.decide.redecideMonthLabel')}</span>
            <input
              type="month"
              className="rounded border border-slate-500 bg-white px-2 py-1"
              value={redecideMonth}
              onChange={(e) => setRedecideMonth(e.target.value)}
            />
          </label>
        )}
        <label className="flex flex-col gap-1">
          <span className="font-semibold">{t('hearing.officer.decide.rationaleLabel')}</span>
          <input
            type="text"
            className="rounded border border-slate-500 bg-white px-2 py-1"
            value={rationale}
            onChange={(e) => setRationale(e.target.value)}
          />
        </label>
        <Button primary busy={saving} onClick={() => void decide()}>
          {t('hearing.officer.decide.submit')}
        </Button>
      </div>
      {problem && (
        <p role="alert" className="mt-4 border-l-8 border-red-800 bg-red-50 p-4">
          {t(`hearing.officer.decide.problem.${problem}`)}
        </p>
      )}
    </section>
  );
}

/** The request, and what was decided on it, if anything. */
function Hearing({ view }: { view: HearingView }) {
  const { t, i18n } = useTranslation();
  const date = (iso: string) => longDate(iso, i18n.language);
  return (
    <>
      <p className="mb-4">
        <Link to={`/determinations/${view.request.determination_id}`} className="underline">
          {t('hearing.officer.back')}
        </Link>
      </p>
      <dl className="mb-6 grid max-w-xl grid-cols-[auto_1fr] gap-x-6 gap-y-1">
        <dt className="font-semibold">{t('hearing.officer.program')}</dt>
        <dd>{t(`person.programs.${view.request.program}`)}</dd>
        <dt className="font-semibold">{t('hearing.officer.requestedOn')}</dt>
        <dd>{date(view.request.requested_on)}</dd>
        <dt className="font-semibold">{t('hearing.officer.channel')}</dt>
        <dd>{t(`hearing.request.channel.${view.request.channel}`)}</dd>
        {view.request.reason && (
          <>
            <dt className="font-semibold">{t('hearing.officer.reason')}</dt>
            <dd>{view.request.reason}</dd>
          </>
        )}
        <dt className="font-semibold">{t('hearing.officer.continuedBenefits')}</dt>
        <dd>
          {t(
            view.request.continued_benefits_elected
              ? 'hearing.officer.continuedBenefitsYes'
              : 'hearing.officer.continuedBenefitsNo',
          )}
        </dd>
        <dt className="font-semibold">{t('hearing.officer.setFor')}</dt>
        <dd>
          {view.schedule
            ? view.schedule.adjustment_conference
              ? t('hearing.officer.conferenceAt', {
                  at: moment(view.schedule.scheduled_for, i18n.language),
                })
              : moment(view.schedule.scheduled_for, i18n.language)
            : t('hearing.officer.notSet')}
          {view.schedule?.location && ` (${view.schedule.location})`}
        </dd>
        {!view.decision && (
          <>
            <dt className="font-semibold">{t('hearing.officer.decideBy')}</dt>
            <dd>
              {view.decide_by
                ? date(view.decide_by)
                : t(view.on_hold ? 'hearing.officer.onHold' : 'hearing.officer.noLimit')}
              {view.request.expedited && ` (${t('hearing.officer.expedited')})`}
            </dd>
          </>
        )}
      </dl>
      {view.decision && (
        <p className="mb-4">
          {t('hearing.officer.decided', {
            outcome: t(`hearing.officer.decide.outcome.${view.decision.outcome}`),
            date: date(view.decision.decided_on),
          })}
        </p>
      )}
    </>
  );
}

const problemWords = (status: number) =>
  status === 404 ? 'hearing.officer.notFound' : 'hearing.officer.error';

/** What the staff who record and schedule hearings see: the hearing, and why it was late. */
function StaffView({ id }: { id: string }) {
  const { t } = useTranslation();
  const query = usePrivateQuery(['hearing', id], (token) => getHearing(id, token));
  return (
    <Loaded
      query={query}
      loading={t('hearing.officer.loading')}
      problem={(status) => t(problemWords(status))}
    >
      {(view) => (
        <>
          <Hearing view={view} />
          {!view.decision && <ScheduleHearing view={view} onSet={() => void query.refetch()} />}
          <DelaysPanel
            late={{ hearing: id }}
            mayRecord
            // A delay moves the day to decide the hearing by.
            onChange={() => void query.refetch()}
          />
        </>
      )}
    </Loaded>
  );
}

function OfficerView({ id }: { id: string }) {
  const { t } = useTranslation();
  const query = usePrivateQuery(['hearingOfficerView', id], (token) =>
    getHearingOfficerView(id, token),
  );
  return (
    <Loaded
      query={query}
      loading={t('hearing.officer.loading')}
      problem={(status) => t(problemWords(status))}
    >
      {({ view, replay }) => (
        <>
          <Hearing view={view} />
          <Replay replay={replay} />
          <DelaysPanel late={{ hearing: id }} mayRecord={false} />
          {!view.decision && <Decide id={view.request.id} onDecided={() => void query.refetch()} />}
        </>
      )}
    </Loaded>
  );
}

export function HearingPage() {
  const { t } = useTranslation();
  const { hearingId = '' } = useParams();
  return (
    <Page title={t('hearing.officer.title')}>
      <Guard
        signedOut={t('hearing.officer.signedOut')}
        permission="determination:read"
        noPermission={t('hearing.officer.noPermission')}
      >
        {({ permissions }) => {
          // The officer who decides it, or the staff who record and schedule it: never one person.
          if (permissions.includes('hearing:decide')) return <OfficerView id={hearingId} />;
          if (permissions.includes('hearing:record')) return <StaffView id={hearingId} />;
          return <p role="alert">{t('hearing.officer.noPermission')}</p>;
        }}
      </Guard>
    </Page>
  );
}
