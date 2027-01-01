/** What is waiting on a worker (#48): applications to decide, notices to give, changes to decide,
 * renewals due, months owed to restore, reminder letters due, hearings and applications saved to finish later, the longest waiting first. docs/architecture/task-queues.md */
import { useQueryClient } from '@tanstack/react-query';
import { useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router-dom';

import { Guard } from '../auth/Guard';
import { useAuth } from '../auth/useAuth';
import { useMe } from '../auth/useMe';
import { privateKey, usePrivateQuery } from '../auth/usePrivateQuery';
import { Button } from '../components/Button';
import { DemoTag } from '../components/Demo';
import { Loaded } from '../components/Loaded';
import { Page } from '../components/Page';
import { problemOf } from '../determination/problem';
import { longDate, moment, money, monthOf } from '../lib/format';
import type { ApplicationKind } from '../lib/people';
import { PROGRAMS } from '../lib/ssiApplications';
import {
  getTasks,
  type ChangeTask,
  type DecideTask,
  type HearingTask,
  type NoticeTask,
  type ReminderTask,
  type RenewalTask,
  type RestoreTask,
  restoreMonth,
  type Tasks,
  type UnfinishedTask,
} from '../lib/tasks';

const applicationPath = (kind: ApplicationKind, id: string) =>
  kind === 'snap' ? `/snap/applications/${id}` : `${PROGRAMS[kind].path}/${id}`;

function useNames() {
  const { t } = useTranslation();
  const name = (task: { given_name: string | null; family_name: string | null }) =>
    [task.given_name, task.family_name].filter(Boolean).join(' ') || t('person.noName');
  const program = (kind: ApplicationKind) => t(`tasks.programs.${kind}`);
  return { name, program };
}

function Queue({
  title,
  intro,
  none,
  headings,
  rows,
  after,
}: {
  title: string;
  intro: string;
  none: string;
  headings: string[];
  rows: ReactNode[];
  /** Shown below the table, such as a link to where the work is done. */
  after?: ReactNode;
}) {
  return (
    <section className="mb-8">
      <h2 className="mb-2 text-xl font-bold">
        {title} ({rows.length})
      </h2>
      <p className="mb-2">{intro}</p>
      {rows.length === 0 ? (
        <p>{none}</p>
      ) : (
        <table className="w-full border-collapse text-left">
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
      )}
      {after && <p className="mt-2">{after}</p>}
    </section>
  );
}

function ToDecide({ tasks }: { tasks: DecideTask[] }) {
  const { t, i18n } = useTranslation();
  const { name, program } = useNames();
  const date = (iso: string) => longDate(iso, i18n.language);
  return (
    <Queue
      title={t('tasks.decide.title')}
      intro={t('tasks.decide.intro')}
      none={t('tasks.decide.none')}
      headings={[
        t('tasks.applicant'),
        t('tasks.program'),
        t('decide.applied'),
        t('tasks.decide.waiting'),
      ]}
      rows={tasks.map((task) => (
        <tr key={task.application_id} className="border-b border-slate-200">
          <td className="py-2 pr-4">
            <Link to={`/people/${task.person_id}`} className="underline">
              {name(task)}
            </Link>
          </td>
          <td className="py-2 pr-4">{program(task.kind)}</td>
          <td className="py-2 pr-4">{date(task.application_date)}</td>
          <td className="py-2 pr-4">
            {task.waiting_on === 'household'
              ? t('tasks.decide.onHousehold', {
                  count: task.still_missing ?? 0,
                  date: task.may_deny_from ? date(task.may_deny_from) : '',
                })
              : task.waiting_on === 'agency'
                ? t('tasks.decide.onAgency', { date: task.decide_by ? date(task.decide_by) : '' })
                : t('tasks.decide.noClock')}{' '}
            <Link to={applicationPath(task.kind, task.application_id)} className="underline">
              {t('tasks.decide.open')}
            </Link>
          </td>
        </tr>
      ))}
    />
  );
}

function Notices({ tasks }: { tasks: NoticeTask[] }) {
  const { t, i18n } = useTranslation();
  const { name, program } = useNames();
  return (
    <Queue
      title={t('tasks.notices.title')}
      intro={t('tasks.notices.intro')}
      none={t('tasks.notices.none')}
      headings={[t('tasks.about'), t('tasks.program'), t('tasks.notices.decision')]}
      rows={tasks.map((task) => (
        <tr key={task.determination_id} className="border-b border-slate-200">
          <td className="py-2 pr-4">
            <Link to={`/people/${task.person_id}`} className="underline">
              {name(task)}
            </Link>
          </td>
          <td className="py-2 pr-4">{program(task.kind)}</td>
          <td className="py-2 pr-4">
            {task.demo && <DemoTag />}
            {t(task.month ? 'tasks.notices.decided' : 'tasks.notices.decidedNoMonth', {
              month: task.month ? monthOf(task.month, i18n.language) : '',
              outcome: t(`result.outcome.${task.outcome}.title`),
              at: moment(task.decided_at, i18n.language),
            })}{' '}
            <Link to={`/determinations/${task.determination_id}/notice`} className="underline">
              {t('tasks.notices.open')}
            </Link>
          </td>
        </tr>
      ))}
    />
  );
}

function Changes({ tasks }: { tasks: ChangeTask[] }) {
  const { t, i18n } = useTranslation();
  const { name, program } = useNames();
  const at = (iso: string) => moment(iso, i18n.language);
  return (
    <Queue
      title={t('tasks.changes.title')}
      intro={t('tasks.changes.intro')}
      none={t('tasks.changes.none')}
      headings={[t('tasks.applicant'), t('tasks.program'), t('tasks.changes.what')]}
      rows={tasks.map((task) => (
        <tr key={task.application_id} className="border-b border-slate-200">
          <td className="py-2 pr-4">
            <Link to={`/people/${task.person_id}`} className="underline">
              {name(task)}
            </Link>
          </td>
          <td className="py-2 pr-4">{program(task.kind)}</td>
          <td className="py-2 pr-4">
            {t('tasks.changes.since', {
              count: task.changes,
              changed: at(task.changed_at),
              decided: at(task.decided_at),
            })}{' '}
            <Link to={applicationPath(task.kind, task.application_id)} className="underline">
              {t('tasks.decide.open')}
            </Link>
          </td>
        </tr>
      ))}
    />
  );
}

/** The page to redecide this renewal, ex parte, with its month pre-selected if the page offers
 * it — null when it can't be told which page does (EAD or LTSS). For SNAP, the notice that
 * the certification period ends, to give: the household applies again itself (#45). */
const renewalPath = (task: RenewalTask) => {
  if (!task.kind || !task.application_id) return null;
  if (task.kind === 'snap') return `/snap/applications/${task.application_id}/expiration-notice`;
  return `${applicationPath(task.kind, task.application_id)}?month=${task.renewal_due_date}`;
};

function Renewals({ tasks }: { tasks: RenewalTask[] }) {
  const { t, i18n } = useTranslation();
  const { name } = useNames();
  const date = (iso: string) => longDate(iso, i18n.language);
  return (
    <Queue
      title={t('tasks.renewals.title')}
      intro={t('tasks.renewals.intro')}
      none={t('tasks.renewals.none')}
      headings={[t('tasks.applicant'), t('tasks.program'), t('tasks.renewals.due')]}
      rows={tasks.map((task) => {
        const path = renewalPath(task);
        return (
          <tr key={task.case_id} className="border-b border-slate-200">
            <td className="py-2 pr-4">
              <Link to={`/people/${task.person_id}`} className="underline">
                {name(task)}
              </Link>
            </td>
            <td className="py-2 pr-4">
              {task.kind ? t(`tasks.programs.${task.kind}`) : t(`person.programs.${task.program}`)}
            </td>
            <td className="py-2 pr-4">
              {date(task.renewal_due_date)}
              {task.expiration_notice_given_on && (
                <>
                  {' '}
                  {t('tasks.renewals.expirationGiven', {
                    date: date(task.expiration_notice_given_on),
                  })}
                </>
              )}
              {path && (
                <>
                  {' '}
                  <Link to={path} className="underline">
                    {t(
                      task.kind === 'snap' ? 'tasks.renewals.expiration' : 'tasks.renewals.decide',
                    )}
                  </Link>
                </>
              )}
            </td>
          </tr>
        );
      })}
    />
  );
}

/** Months a SNAP approval owes before its month of application (#45): a worker restores each
 * one here, with the restoration check (docs/architecture/snap-restoration.md). */
function Restorations({ tasks }: { tasks: RestoreTask[] }) {
  const { t, i18n } = useTranslation();
  const { name, program } = useNames();
  const { user } = useAuth();
  const me = useMe();
  const client = useQueryClient();
  const [busy, setBusy] = useState<string | null>(null);
  const [said, setSaid] = useState<string | null>(null);
  const may = me.data?.permissions.includes('determination:create');
  const month = (iso: string) => monthOf(iso, i18n.language);

  async function restore(task: RestoreTask) {
    setBusy(task.determination_id);
    setSaid(null);
    try {
      const found = await restoreMonth(
        task.application_id,
        task.month,
        user?.access_token as string,
      );
      setSaid(
        found.restorable
          ? t('tasks.restorations.restored', {
              month: month(found.benefit_month),
              amount: money(found.restored_amount),
            })
          : t('tasks.restorations.notRestored', {
              month: month(found.benefit_month),
              reason: t([
                `tasks.restorations.reasons.${found.reason}`,
                'tasks.restorations.reasons.other',
              ]),
            }),
      );
      await client.invalidateQueries({ queryKey: privateKey(user?.profile.sub, ['tasks']) });
    } catch (error) {
      setSaid(t([`decide.problem.${problemOf(error)}`, 'decide.problem.refused']));
    } finally {
      setBusy(null);
    }
  }

  return (
    <Queue
      title={t('tasks.restorations.title')}
      intro={t('tasks.restorations.intro')}
      none={t('tasks.restorations.none')}
      headings={[t('tasks.applicant'), t('tasks.program'), t('tasks.restorations.owed')]}
      rows={tasks.map((task) => (
        <tr key={`${task.application_id}-${task.month}`} className="border-b border-slate-200">
          <td className="py-2 pr-4">
            <Link to={`/people/${task.person_id}`} className="underline">
              {name(task)}
            </Link>
          </td>
          <td className="py-2 pr-4">{program(task.kind)}</td>
          <td className="py-2 pr-4">
            {task.demo && <DemoTag />}
            {t('tasks.restorations.month', { month: month(task.month) })}{' '}
            {may && (
              <Button busy={busy === task.determination_id} onClick={() => void restore(task)}>
                {t('tasks.restorations.restore', { month: month(task.month) })}
              </Button>
            )}
          </td>
        </tr>
      ))}
      after={said && <span role="status">{said}</span>}
    />
  );
}

/** Reminder letters of migrant and seasonal farmworker households, due this month (#45). */
function Reminders({ tasks }: { tasks: ReminderTask[] }) {
  const { t, i18n } = useTranslation();
  const { name, program } = useNames();
  return (
    <Queue
      title={t('tasks.reminders.title')}
      intro={t('tasks.reminders.intro')}
      none={t('tasks.reminders.none')}
      headings={[t('tasks.applicant'), t('tasks.program'), t('tasks.reminders.due')]}
      rows={tasks.map((task) => (
        <tr key={task.case_id} className="border-b border-slate-200">
          <td className="py-2 pr-4">
            <Link to={`/people/${task.person_id}`} className="underline">
              {name(task)}
            </Link>
          </td>
          <td className="py-2 pr-4">{program(task.kind)}</td>
          <td className="py-2 pr-4">
            {longDate(task.due, i18n.language)}{' '}
            <Link
              to={`/snap/applications/${task.application_id}/migrant-reminder`}
              className="underline"
            >
              {t('tasks.reminders.open')}
            </Link>
          </td>
        </tr>
      ))}
    />
  );
}

/** Fair hearings not over yet (#47). Their page is for who records hearings or decides them. */
function Hearings({ tasks }: { tasks: HearingTask[] }) {
  const { t, i18n } = useTranslation();
  const { name, program } = useNames();
  const me = useMe();
  const may = ['hearing:record', 'hearing:decide'].some((p) => me.data?.permissions.includes(p));
  const date = (iso: string) => longDate(iso, i18n.language);

  function waiting(task: HearingTask) {
    if (task.step === 'redecide')
      return t('tasks.hearings.redecide', {
        month: monthOf(task.redecide_month as string, i18n.language),
      });
    if (task.step === 'notice') return t('tasks.hearings.notice');
    return task.scheduled_for
      ? t('tasks.hearings.decide', { at: moment(task.scheduled_for, i18n.language) })
      : t('tasks.hearings.schedule');
  }
  function limit(task: HearingTask) {
    if (task.step === 'redecide' || task.step === 'notice') return null;
    if (task.decide_by) return date(task.decide_by);
    return t(task.on_hold ? 'hearing.officer.onHold' : 'hearing.officer.noLimit');
  }

  return (
    <Queue
      title={t('tasks.hearings.title')}
      intro={t('tasks.hearings.intro')}
      none={t('tasks.hearings.none')}
      headings={[
        t('tasks.hearings.who'),
        t('tasks.program'),
        t('tasks.hearings.asked'),
        t('hearing.officer.decideBy'),
        t('tasks.hearings.waiting'),
      ]}
      rows={tasks.map((task) => (
        <tr key={task.hearing_id} className="border-b border-slate-200">
          <td className="py-2 pr-4">
            <Link to={`/people/${task.person_id}`} className="underline">
              {name(task)}
            </Link>
          </td>
          <td className="py-2 pr-4">{program(task.kind)}</td>
          <td className="py-2 pr-4">
            {date(task.requested_on)}
            {task.expedited && ` (${t('hearing.officer.expedited')})`}
          </td>
          <td className="py-2 pr-4">{limit(task)}</td>
          <td className="py-2 pr-4">
            {task.demo && <DemoTag />}
            {waiting(task)}{' '}
            {task.notice_due &&
              task.step !== 'notice' &&
              `${t(`tasks.hearings.${task.step === 'redecide' ? 'notice' : 'tellDay'}`)} `}
            {task.notice_by && `${t('hearing.notices.by', { date: date(task.notice_by) })} `}
            {task.step === 'redecide' && (
              <Link
                to={`${applicationPath(task.kind, task.application_id)}?month=${task.redecide_month}`}
                className="underline"
              >
                {t('tasks.decide.open')}
              </Link>
            )}{' '}
            {may && (
              <Link to={`/hearings/${task.hearing_id}`} className="underline">
                {t('tasks.hearings.open')}
              </Link>
            )}
          </td>
        </tr>
      ))}
    />
  );
}

/** Applications saved to finish later (#42), without names: those are on the list of
 * unfinished applications, for those who may finish one. */
function Unfinished({ tasks }: { tasks: UnfinishedTask[] }) {
  const { t, i18n } = useTranslation();
  return (
    <Queue
      title={t('tasks.unfinished.title')}
      intro={t('tasks.unfinished.intro')}
      none={t('tasks.unfinished.none')}
      headings={[
        t('tasks.unfinished.form'),
        t('tasks.unfinished.date'),
        t('tasks.unfinished.saved'),
      ]}
      rows={tasks.map((task) => (
        <tr key={task.submission_key} className="border-b border-slate-200">
          <td className="py-2 pr-4">{t(`unfinished.forms.${task.form}`)}</td>
          <td className="py-2 pr-4">
            {task.application_date
              ? longDate(task.application_date, i18n.language)
              : t('unfinished.noDate')}
          </td>
          <td className="py-2 pr-4">{moment(task.saved_at, i18n.language)}</td>
        </tr>
      ))}
      after={
        tasks.length > 0 && (
          <Link to="/apply/unfinished" className="underline">
            {t('tasks.unfinished.open')}
          </Link>
        )
      }
    />
  );
}

function Queues({ tasks }: { tasks: Tasks }) {
  const { t } = useTranslation();
  return (
    <>
      <p className="mb-6">{t('tasks.intro')}</p>
      <ToDecide tasks={tasks.to_decide} />
      <Notices tasks={tasks.notices} />
      <Changes tasks={tasks.changes} />
      <Renewals tasks={tasks.renewals} />
      <Restorations tasks={tasks.restorations} />
      <Reminders tasks={tasks.reminders} />
      <Hearings tasks={tasks.hearings} />
      <Unfinished tasks={tasks.unfinished} />
    </>
  );
}

function Loading() {
  const { t } = useTranslation();
  const query = usePrivateQuery(['tasks'], getTasks);
  return (
    <Loaded query={query} loading={t('tasks.loading')} problem={() => t('tasks.error')}>
      {(tasks) => <Queues tasks={tasks} />}
    </Loaded>
  );
}

export function TasksPage() {
  const { t } = useTranslation();
  return (
    <Page title={t('tasks.title')}>
      <Guard
        signedOut={t('tasks.signedOut')}
        permission="determination:read"
        noPermission={t('tasks.noPermission')}
      >
        {() => <Loading />}
      </Guard>
    </Page>
  );
}
