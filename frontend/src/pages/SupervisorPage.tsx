/** The supervisor's dashboard (ADR 0011, #339): what each worker did in a period, what is waiting
 * statewide, and one worker's actions. Counts and ids only: never a name or a value about anyone.
 * Each page of one worker's actions is recorded by the API as a disclosure about the people in it.
 * docs/architecture/worker-activity.md */
import { useState, type FormEvent, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { Link, useParams, useSearchParams } from 'react-router-dom';

import { Guard } from '../auth/Guard';
import { usePrivateQuery } from '../auth/usePrivateQuery';
import { Button } from '../components/Button';
import { TextField } from '../components/fields';
import { Loaded } from '../components/Loaded';
import { Page } from '../components/Page';
import { longDate, moment } from '../lib/format';
import {
  getWorkerActivity,
  getWorkerEvents,
  type Period,
  type Queue,
  type Worker,
  type WorkerActivity,
  type WorkerEvent,
  type WorkerEvents,
} from '../lib/supervisor';

export const WORKER_ACTIVITY_READ = 'worker_activity:read';

const CELL = 'py-2 pr-4 align-top';

/** The period (and page) in the address, so a link or a reload shows the same thing. */
function usePeriod(): Period {
  const [params] = useSearchParams();
  const get = (name: string) => params.get(name) ?? undefined;
  return { since: get('since'), until: get('until'), before: get('before') };
}

const periodQuery = (since: string, until: string, extra: Record<string, string> = {}) =>
  `?${new URLSearchParams({ since, until, ...extra }).toString()}`;

function Table({
  caption,
  headings,
  rows,
}: {
  caption: string;
  headings: string[];
  rows: ReactNode[];
}) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full border-collapse text-left">
        <caption className="sr-only">{caption}</caption>
        <thead>
          <tr className="border-b border-slate-400">
            {headings.map((h) => (
              <th key={h} scope="col" className="py-2 pr-4">
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>{rows}</tbody>
      </table>
    </div>
  );
}

/** Which days to count: both in Rhode Island, both included, at most 92 (the API refuses more). */
function PeriodForm({ since, until }: { since: string; until: string }) {
  const { t } = useTranslation();
  const [, setParams] = useSearchParams();
  const [from, setFrom] = useState(since);
  const [to, setTo] = useState(until);
  function show(event: FormEvent) {
    event.preventDefault();
    setParams({ since: from, until: to });
  }
  return (
    <form onSubmit={show} className="mb-6" aria-label={t('supervisor.period.label')}>
      <p className="mb-2">{t('supervisor.period.hint')}</p>
      <div className="flex flex-wrap gap-4">
        <TextField
          id="since"
          type="date"
          label={t('supervisor.period.since')}
          value={from}
          onChange={setFrom}
        />
        <TextField
          id="until"
          type="date"
          label={t('supervisor.period.until')}
          value={to}
          onChange={setTo}
        />
      </div>
      <Button primary type="submit">
        {t('supervisor.period.show')}
      </Button>
    </form>
  );
}

function useWords() {
  const { t, i18n } = useTranslation();
  const days = (value: number) =>
    new Intl.NumberFormat(i18n.language, { maximumFractionDigits: 1 }).format(value);
  const name = (username: string | null) => username ?? t('supervisor.noUsername');
  const date = (iso: string) => longDate(iso, i18n.language);
  const at = (iso: string) => moment(iso, i18n.language);
  return { t, days, name, date, at };
}

function Workers({ activity }: { activity: WorkerActivity }) {
  const { t, days, name, at } = useWords();
  const { workers, since, until } = activity;
  const roles = (worker: Worker) =>
    worker.roles.map((role) => t(`roles.${role}`, { defaultValue: role })).join(', ');
  return (
    <section className="mb-8">
      <h2 className="mb-2 text-xl font-bold">{t('supervisor.workers.title')}</h2>
      <p className="mb-2">{t('supervisor.workers.intro')}</p>
      {workers.length === 0 ? (
        <p>{t('supervisor.workers.none')}</p>
      ) : (
        <Table
          caption={t('supervisor.workers.title')}
          headings={[
            t('supervisor.workers.worker'),
            t('supervisor.workers.filed'),
            t('supervisor.workers.decided'),
            t('supervisor.workers.notices'),
            t('supervisor.workers.changed'),
            t('supervisor.workers.opened'),
            t('supervisor.workers.daysToDecide'),
          ]}
          rows={workers.map((worker) => (
            <tr key={worker.staff_id} className="border-b border-slate-200">
              <td className={CELL}>
                <Link
                  to={`/supervisor/workers/${worker.staff_id}${periodQuery(since, until)}`}
                  className="underline"
                >
                  {name(worker.username)}
                </Link>
                <br />
                <span className="text-sm">
                  {roles(worker)}.{' '}
                  {t('supervisor.workers.lastSeen', { at: at(worker.last_seen_at) })}
                </span>
              </td>
              <td className={CELL}>{worker.applications_filed}</td>
              <td className={CELL}>{worker.decisions_made}</td>
              <td className={CELL}>{worker.notices_given}</td>
              <td className={CELL}>{worker.records_changed}</td>
              <td className={CELL}>{worker.people_opened}</td>
              <td className={CELL}>
                {worker.days_to_decide_average === null || worker.days_to_decide_longest === null
                  ? t('supervisor.workers.noFirstDecision')
                  : t('supervisor.workers.days', {
                      count: worker.first_decisions,
                      average: days(worker.days_to_decide_average),
                      longest: worker.days_to_decide_longest,
                    })}
              </td>
            </tr>
          ))}
        />
      )}
    </section>
  );
}

function Waiting({ queues }: { queues: Queue[] }) {
  const { t, date } = useWords();
  return (
    <section className="mb-8">
      <h2 className="mb-2 text-xl font-bold">{t('supervisor.waiting.title')}</h2>
      <p className="mb-2">
        {t('supervisor.waiting.intro')}{' '}
        <Link to="/tasks" className="underline">
          {t('supervisor.waiting.open')}
        </Link>
      </p>
      <Table
        caption={t('supervisor.waiting.title')}
        headings={[
          t('supervisor.waiting.queue'),
          t('supervisor.waiting.count'),
          t('supervisor.waiting.oldest'),
        ]}
        rows={queues.map((queue) => (
          <tr key={queue.queue} className="border-b border-slate-200">
            <td className={CELL}>{t(`supervisor.queues.${queue.queue}`)}</td>
            <td className={CELL}>{queue.count}</td>
            <td className={CELL}>
              {queue.oldest ? date(queue.oldest) : t('supervisor.waiting.none')}
            </td>
          </tr>
        ))}
      />
    </section>
  );
}

function Dashboard({ activity }: { activity: WorkerActivity }) {
  const { t, date } = useWords();
  return (
    <>
      <p className="mb-4">{t('supervisor.intro')}</p>
      <PeriodForm
        key={`${activity.since}-${activity.until}`}
        since={activity.since}
        until={activity.until}
      />
      <p className="mb-6 font-semibold">
        {t('supervisor.period.shown', { since: date(activity.since), until: date(activity.until) })}
      </p>
      <Workers activity={activity} />
      <Waiting queues={activity.waiting} />
    </>
  );
}

/** What to say when the API refuses: the period is checked there, the permission too. */
function useProblem() {
  const { t } = useTranslation();
  return (status: number) =>
    t(
      {
        403: 'supervisor.noPermission',
        404: 'supervisor.events.notFound',
        422: 'supervisor.period.refused',
      }[status] ?? 'supervisor.error',
    );
}

function LoadDashboard() {
  const { t } = useTranslation();
  const problem = useProblem();
  const { since, until } = usePeriod();
  const query = usePrivateQuery(['worker-activity', since ?? '', until ?? ''], (token) =>
    getWorkerActivity({ since, until }, token),
  );
  return (
    <Loaded query={query} loading={t('supervisor.loading')} problem={problem}>
      {(activity) => <Dashboard activity={activity} />}
    </Loaded>
  );
}

/** The kinds of record a worker's action was on, as the audit log names them. A kind without
 * words of its own is shown by that name. */
function useEventWords() {
  const words = useWords();
  const { t } = words;
  const action = (event: WorkerEvent) =>
    t(`supervisor.events.actions.${event.action}`, { defaultValue: event.action });
  const outcome = (event: WorkerEvent) =>
    t(`supervisor.events.outcomes.${event.outcome}`, { defaultValue: event.outcome });
  const classes = (event: WorkerEvent) =>
    event.data_classes
      .map((c) => t(`supervisor.events.classes.${c}`, { defaultValue: c }))
      .join(', ');
  return { ...words, action, outcome, classes };
}

/** A person by the end of their id (its last group, which tells ids apart): the drill-down names
 * nobody, and the link opens their record, which is a disclosure of its own. */
const short = (id: string) => id.slice(-12);

function Event({ event }: { event: WorkerEvent }) {
  const { t, at, action, outcome, classes } = useEventWords();
  return (
    <tr className="border-b border-slate-200">
      <td className={CELL}>{at(event.occurred_at)}</td>
      <td className={CELL}>
        {action(event)} {t('supervisor.events.on', { count: event.resource_ids.length })}{' '}
        <code>{event.resource_type}</code>
        {event.data_classes.length > 0 && (
          <>
            <br />
            <span className="text-sm">
              {t('supervisor.events.classesOf', { classes: classes(event) })}
            </span>
          </>
        )}
      </td>
      <td className={CELL}>
        {t(`purposes.${event.purpose}`, { defaultValue: event.purpose })}
        {event.reason && (
          <>
            <br />
            <span className="text-sm">
              {t('supervisor.events.reason', { reason: event.reason })}
            </span>
          </>
        )}
      </td>
      <td className={CELL}>{outcome(event)}</td>
      <td className={CELL}>
        {event.subject_person_ids.length === 0 ? (
          t('supervisor.events.nobody')
        ) : (
          <ul>
            {event.subject_person_ids.map((id) => (
              <li key={id}>
                <Link
                  to={`/people/${id}`}
                  className="underline"
                  aria-label={t('supervisor.events.person', { id: short(id) })}
                >
                  <code>{short(id)}</code>
                </Link>
              </li>
            ))}
          </ul>
        )}
      </td>
    </tr>
  );
}

function Events({ found }: { found: WorkerEvents }) {
  const { t, name, date } = useWords();
  const { since, until } = found;
  const base = `/supervisor/workers/${found.staff_id}`;
  const [params] = useSearchParams();
  return (
    <>
      <p className="mb-2">
        <Link to={`/supervisor${periodQuery(since, until)}`} className="underline">
          {t('supervisor.events.back')}
        </Link>
      </p>
      <h2 className="mb-2 text-xl font-bold">
        {t('supervisor.events.title', { name: name(found.username) })}
      </h2>
      <p className="mb-2">
        {t('supervisor.period.shown', { since: date(since), until: date(until) })}
      </p>
      <p className="mb-4">{t('supervisor.events.intro')}</p>
      {found.events.length === 0 ? (
        <p>{t('supervisor.events.none')}</p>
      ) : (
        <Table
          caption={t('supervisor.events.title', { name: name(found.username) })}
          headings={[
            t('supervisor.events.when'),
            t('supervisor.events.what'),
            t('supervisor.events.why'),
            t('supervisor.events.outcome'),
            t('supervisor.events.about'),
          ]}
          rows={found.events.map((event) => (
            <Event key={event.event_id} event={event} />
          ))}
        />
      )}
      <p className="mt-4 flex flex-wrap gap-4">
        {params.get('before') && (
          <Link to={`${base}${periodQuery(since, until)}`} className="underline">
            {t('supervisor.events.newest')}
          </Link>
        )}
        {found.next_before !== null && (
          <Link
            to={`${base}${periodQuery(since, until, { before: String(found.next_before) })}`}
            className="underline"
          >
            {t('supervisor.events.older')}
          </Link>
        )}
      </p>
    </>
  );
}

function LoadEvents({ staffId }: { staffId: string }) {
  const { t } = useTranslation();
  const problem = useProblem();
  const period = usePeriod();
  const query = usePrivateQuery(
    ['worker-events', staffId, period.since ?? '', period.until ?? '', period.before ?? ''],
    (token) => getWorkerEvents(staffId, period, token),
  );
  return (
    <Loaded query={query} loading={t('supervisor.events.loading')} problem={problem}>
      {(found) => <Events found={found} />}
    </Loaded>
  );
}

function Gate({ children }: { children: () => ReactNode }) {
  const { t } = useTranslation();
  return (
    <Guard
      signedOut={t('supervisor.signedOut')}
      permission={WORKER_ACTIVITY_READ}
      noPermission={t('supervisor.noPermission')}
    >
      {children}
    </Guard>
  );
}

export function SupervisorPage() {
  const { t } = useTranslation();
  return (
    <Page title={t('supervisor.title')}>
      <Gate>{() => <LoadDashboard />}</Gate>
    </Page>
  );
}

export function WorkerEventsPage() {
  const { t } = useTranslation();
  const { staffId = '' } = useParams();
  return (
    <Page title={t('supervisor.events.pageTitle')}>
      <Gate>{() => <LoadEvents staffId={staffId} />}</Gate>
    </Page>
  );
}
