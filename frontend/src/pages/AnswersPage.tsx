import { useEffect, useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { Link, useParams } from 'react-router-dom';

import { Guard } from '../auth/Guard';
import { usePrivateQuery } from '../auth/usePrivateQuery';
import { Button } from '../components/Button';
import { TextField } from '../components/fields';
import { Loaded } from '../components/Loaded';
import { Page } from '../components/Page';
import { useFocusRequest } from '../components/useFocusRequest';
import { useWords } from '../determination/useWords';
import { getDetermination, type Determination } from '../lib/determinations';
import { getJoined, getRecords, type Joined, type SnapRecord } from '../lib/snapAnswers';
import { getSnapApplication, type SnapApplication } from '../lib/snapApplications';
import { AddAnswer } from '../record/AddAnswer';
import { AnswerForm } from '../record/AnswerForm';
import { EndForm } from '../record/EndForm';
import { JoinForm } from '../record/JoinForm';
import { taskOf } from '../record/items';
import { OpenList } from '../record/OpenList';
import { ProofForm } from '../record/ProofForm';
import { RecordList } from '../record/RecordList';
import { SnapChecks } from '../record/SnapChecks';
import type { Task } from '../record/task';
import { useRecordWords } from '../record/useRecordWords';

const DONE = 'record-done';

interface Case {
  application: SnapApplication;
  /** The decision that the page goes by, or null if none was made yet. */
  determination: Determination | null;
}

function Answers({
  application,
  determination,
  records,
  joined,
  on,
  onDay,
  item,
  refresh,
  outdated,
}: Case & {
  records: SnapRecord[];
  /** Who joined the household after it applied (#182). */
  joined: Joined[];
  /** The day the records are for: the application date, or a later one. */
  on: string;
  onDay: (day: string) => void;
  item: string;
  refresh: () => Promise<unknown>;
  /** Whether reading the records again has failed, so that the page shows an earlier state. */
  outdated: boolean;
}) {
  const people = [
    ...application.people.map((p) => ({ ...p, id: p.person_id })),
    ...joined.map((j) => ({
      id: j.person_id,
      given_name: j.given_name ?? '',
      family_name: j.family_name ?? '',
    })),
  ];
  const ids = people.map((p) => p.id);
  const words = useWords(people);
  const applicant = application.people.find((p) => p.ref === application.applicant)?.person_id;
  const recordWords = useRecordWords(words, applicant);
  const { t } = words;
  const focus = useFocusRequest();
  const [task, setTask] = useState(() => determination && taskOf(item, determination));
  const [opener, setOpener] = useState(item);
  const [done, setDone] = useState<'saved' | 'later' | null>(null);

  // Somebody who followed a fact to verify goes to it in the list, where the ways to do that are.
  const [arrived] = useState(task ? '' : item);
  useEffect(() => document.getElementById(arrived)?.focus(), [arrived]);

  function open(next: Task, from: string) {
    setTask(next);
    setOpener(from);
    setDone(null);
  }
  function close() {
    setTask(null);
    focus(opener);
  }
  function finish(touched: SnapRecord[]) {
    // A change after the application date waits for a later decision. So does someone who joined.
    setDone(touched.some((r) => !r.counts) || (task && 'join' in task) ? 'later' : 'saved');
    setTask(null);
    focus(DONE);
    void refresh();
  }

  const shared = { records, words: recordWords, refresh, onDone: finish, onCancel: close };
  const applied = application.application_date;
  const [day, setDay] = useState(on);
  const decide = (
    <Link to={`/snap/applications/${application.application_id}`} className="underline">
      {t(determination ? 'result.next.again' : 'intake.submitted.decide')}
    </Link>
  );
  return (
    <>
      <div id={DONE} tabIndex={-1} role="status">
        {done && (
          <div className="mb-6 border-l-8 border-green-800 bg-green-50 p-4">
            <p>{t(`record.done.${done}`)}</p>
            <p>{decide}</p>
          </div>
        )}
      </div>
      {outdated && (
        <div role="alert" className="mb-6 border-l-8 border-red-800 bg-red-50 p-4">
          <p className="mb-2">{t('record.notReloaded')}</p>
          <Button onClick={() => void refresh()}>{t('record.reload')}</Button>
        </div>
      )}
      {task && 'to' in task && (
        <AnswerForm
          // A form of its own for each request, so that nothing typed in one shows up in another.
          key={JSON.stringify(task.to)}
          application={application}
          to={task.to}
          facts={task.facts}
          takeBack={task.takeBack}
          onInstead={(to) => setTask({ to, facts: task.facts })}
          people={ids}
          {...shared}
        />
      )}
      {task && 'end' in task && (
        <EndForm
          applicationId={application.application_id}
          applied={applied}
          request={task.end}
          recordId={task.recordId}
          {...shared}
        />
      )}
      {task && 'join' in task && (
        <JoinForm
          applicationId={application.application_id}
          applied={applied}
          words={recordWords}
          refresh={refresh}
          onDone={() => finish([])}
          onCancel={close}
        />
      )}
      {task && 'action' in task && (
        <ProofForm
          applicationId={application.application_id}
          recordId={task.recordId}
          action={task.action}
          {...shared}
        />
      )}
      {!task && (
        <>
          {determination ? (
            <OpenList
              determination={determination}
              records={records}
              words={words}
              recordWords={recordWords}
              onOpen={open}
            />
          ) : (
            <p className="mb-8">{t('record.open.undecided')}</p>
          )}
          <p className="mb-8">
            {t('record.thenDecide')} {decide}
          </p>
          <section className="mb-8">
            <h2 className="mb-2 text-xl font-bold">{t('record.list.title')}</h2>
            <p className="mb-4">
              {t(on === applied ? 'record.list.text' : 'record.list.later', {
                date: recordWords.date(on),
                applied: recordWords.date(applied),
              })}
            </p>
            <TextField
              id="records-on"
              type="date"
              label={t('record.list.on')}
              hint={t('record.list.onHint')}
              value={day}
              onChange={(typed) => {
                setDay(typed);
                // Only a whole later day changes what is shown; anything else is the application date.
                const whole = /^\d{4}-\d\d-\d\d$/.test(typed);
                onDay(whole && typed > applied ? typed : applied);
              }}
            />
            <RecordList records={records} people={ids} words={recordWords} onOpen={open} />
          </section>
          <SnapChecks applicationId={application.application_id} refresh={refresh} />
          <AddAnswer people={ids} words={recordWords} onOpen={open} />
          <section className="mb-8">
            <h2 className="mb-2 text-xl font-bold">{t('record.changes.title')}</h2>
            <p className="mb-2">{t('record.changes.text')}</p>
            <p className="mb-4">{t('record.changes.leaves')}</p>
            {joined.length > 0 && (
              <ul className="mb-4 list-disc pl-6">
                {joined.map((j) => (
                  <li key={j.person_id}>
                    {t('record.changes.joined', {
                      name: words.person(j.person_id),
                      date: recordWords.date(j.since),
                    })}
                  </li>
                ))}
              </ul>
            )}
            <Button id="join-open" onClick={() => open({ join: true }, 'join-open')}>
              {t('record.join.open')}
            </Button>
          </section>
        </>
      )}
    </>
  );
}

function Records({ found, item }: { found: Case; item: string }) {
  const { t } = useTranslation();
  const id = found.application.application_id;
  const applied = found.application.application_date;
  const [on, setOn] = useState(applied);
  const query = usePrivateQuery(
    ['records', id, on],
    (token) => getRecords(id, token, on === applied ? undefined : on),
    { keepPrevious: true },
  );
  const joined = usePrivateQuery(['joined', id], (token) => getJoined(id, token));
  const refresh = () => Promise.all([query.refetch(), joined.refetch()]);
  // What was read before stays on the page if reading it again fails: a form may be open.
  if (!query.data)
    return (
      <Loaded query={query} loading={t('record.loading')} problem={() => t('record.error')}>
        {() => null}
      </Loaded>
    );
  const { records, latest_determination_id: latest } = query.data;
  const view = (determination: Determination | null) => (
    <Answers
      application={found.application}
      determination={determination}
      records={records}
      joined={joined.data?.joined ?? []}
      on={on}
      onDay={setOn}
      item={item}
      refresh={refresh}
      outdated={query.isRefetchError}
    />
  );
  if (found.determination)
    return (
      <>
        {latest && latest !== found.determination.determination_id && (
          <p className="mb-4 border-l-8 border-amber-700 bg-amber-50 p-3">
            {t('record.newer')}{' '}
            <Link to={`/snap/applications/${id}/answers`} className="underline">
              {t('record.seeNewer')}
            </Link>
          </p>
        )}
        {view(found.determination)}
      </>
    );
  return latest ? <Latest id={latest}>{view}</Latest> : view(null);
}

/** Keeps the decision it started with. A form that is open must not vanish for a newer one. */
function Latest({
  id: latest,
  children,
}: {
  id: string;
  children: (determination: Determination) => ReactNode;
}) {
  const { t } = useTranslation();
  const [id] = useState(latest);
  const query = usePrivateQuery(['decision', id], (token) => getDetermination(id, token));
  return (
    <Loaded query={query} loading={t('result.loading')} problem={() => t('result.error')}>
      {children}
    </Loaded>
  );
}

function Opened({
  id,
  read,
  missing,
  item = '',
}: {
  id: string[];
  read: (token: string) => Promise<Case>;
  missing: string;
  item?: string;
}) {
  const { t } = useTranslation();
  const query = usePrivateQuery(id, read);
  return (
    <Loaded
      query={query}
      loading={t('record.loading')}
      problem={(status) => (status === 404 || status === 422 ? missing : t('record.error'))}
    >
      {(found) => <Records found={found} item={item} />}
    </Loaded>
  );
}

function AnswersPage({ children }: { children: ReactNode }) {
  const { t } = useTranslation();
  return (
    <Page title={t('record.title')}>
      <p className="mb-4">{t('record.unofficial')}</p>
      <Guard
        signedOut={t('record.signedOut')}
        permission="evidence:record"
        noPermission={t('record.noPermission')}
      >
        {() => children}
      </Guard>
    </Page>
  );
}

/** The answers and proof of an application, with what its latest decision still waits for. */
export function ApplicationAnswersPage() {
  const { t } = useTranslation();
  const { applicationId = '' } = useParams();
  return (
    <AnswersPage>
      <Opened
        key={applicationId}
        id={['answers of application', applicationId]}
        read={async (token) => ({
          application: await getSnapApplication(applicationId, token),
          determination: null,
        })}
        missing={t('decide.notFound')}
      />
    </AnswersPage>
  );
}

/** The same, from one decision. `item` is the open fact that somebody followed here. */
export function DecisionAnswersPage() {
  const { t } = useTranslation();
  const { determinationId = '', item = '' } = useParams();
  return (
    <AnswersPage>
      <Opened
        key={`${determinationId} ${item}`}
        id={['answers of decision', determinationId]}
        read={async (token) => {
          const determination = await getDetermination(determinationId, token);
          const application = await getSnapApplication(determination.application_id, token);
          return { application, determination };
        }}
        missing={t('result.notFound')}
        item={item}
      />
    </AnswersPage>
  );
}
