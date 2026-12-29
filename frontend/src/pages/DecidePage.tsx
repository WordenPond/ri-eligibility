import { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Link, useNavigate, useParams } from 'react-router-dom';

import { Guard } from '../auth/Guard';
import { CaseLink } from '../case/CaseLink';
import { SignedFormsPanel } from '../case/SignedFormsPanel';
import { useAuth } from '../auth/useAuth';
import { usePrivateQuery } from '../auth/usePrivateQuery';
import { Button } from '../components/Button';
import { DemoTag } from '../components/Demo';
import { Loaded } from '../components/Loaded';
import { Page } from '../components/Page';
import { Clock } from '../determination/Clock';
import { problemOf } from '../determination/problem';
import { useWords } from '../determination/useWords';
import { AnswersLink } from '../record/AnswersLink';
import { NacLink } from '../record/NacLink';
import { personLabel } from '../intake/labels';
import { decideSnapApplication, listDeterminations } from '../lib/determinations';
import { longDate, moment, monthOf } from '../lib/format';
import { getSnapApplication, type SnapApplication } from '../lib/snapApplications';

/** How many later months can be picked. The API knows when the certification period ends. */
const MONTHS_AHEAD = 12;

/** The first days of the months after this one, as YYYY-MM-DD. */
function laterMonths(): string[] {
  const now = new Date();
  return Array.from({ length: MONTHS_AHEAD }, (_, n) =>
    new Date(Date.UTC(now.getFullYear(), now.getMonth() + 1 + n, 1)).toISOString().slice(0, 10),
  );
}

const usePastDecisions = (applicationId: string) =>
  usePrivateQuery(['determinations', applicationId], (token) =>
    listDeterminations(applicationId, token),
  );

/** The decisions already recorded on this application, newest first. */
function PastDecisions({ applicationId }: { applicationId: string }) {
  const { t, i18n } = useTranslation();
  const query = usePastDecisions(applicationId);
  return (
    <Loaded
      query={query}
      loading={t('decide.list.decisions.loading')}
      problem={() => t('decide.list.decisions.error')}
    >
      {(decisions) =>
        decisions.length === 0 ? null : (
          <div className="mb-6">
            <h2 className="mb-2 text-xl font-bold">{t('decide.list.decisions.title')}</h2>
            <ul className="list-disc pl-6">
              {decisions.map((d) => (
                <li key={d.determination_id}>
                  {d.demo && <DemoTag />}
                  <Link to={`/determinations/${d.determination_id}`} className="underline">
                    {t(`result.outcome.${d.outcome}.title`)}
                  </Link>
                  {', '}
                  {moment(d.created_at, i18n.language)}
                </li>
              ))}
            </ul>
          </div>
        )
      }
    </Loaded>
  );
}

function Decide({ application }: { application: SnapApplication }) {
  const { t, i18n } = useTranslation();
  const { user } = useAuth();
  const navigate = useNavigate();
  const [leaveOut, setLeaveOut] = useState(false);
  const [month, setMonth] = useState('');
  const approved = usePastDecisions(application.application_id).data?.some(
    (d) => d.outcome === 'pass',
  );
  const [deciding, setDeciding] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const people = application.people.map((p) => ({ ...p, id: p.person_id }));
  const words = useWords(people);
  const filer = people.find((p) => p.ref === application.applicant)?.id ?? '';
  const applicant = { id: filer, name: personLabel({ people }, filer, t) };
  const date = (iso: string) => longDate(iso, i18n.language);

  const open = useRef(false);
  useEffect(() => {
    open.current = true;
    return () => {
      open.current = false;
    };
  }, []);

  // Not a TanStack mutation, because its cache would keep a copy of the decision.
  async function decide() {
    setDeciding(true);
    setProblem(null);
    try {
      const token = user?.access_token as string;
      const id = application.application_id;
      const made = await decideSnapApplication(id, leaveOut, month || null, token);
      // Whoever has left this page in the meantime is not pulled away from the next one.
      if (open.current) await navigate(`/determinations/${made.determination_id}`);
    } catch (error) {
      setProblem(problemOf(error));
      setDeciding(false);
    }
  }

  return (
    <>
      <p className="mb-2">{t('decide.unofficial')}</p>
      <dl className="mb-6">
        <dt className="font-semibold">{t('decide.number')}</dt>
        <dd className="mb-2">{application.application_id}</dd>
        <dt className="font-semibold">{t('decide.applied')}</dt>
        <dd className="mb-2">{date(application.application_date)}</dd>
        <dt className="font-semibold">{t('decide.people')}</dt>
        <dd>
          <ul className="list-disc pl-6">
            {people.map((p) => (
              <li key={p.id}>
                {t(p.ref === application.applicant ? 'decide.applicant' : 'decide.person', {
                  name: personLabel({ people }, p.id, t),
                  date: date(p.birth_date),
                })}
                <CaseLink personId={p.id} name={personLabel({ people }, p.id, t)} />
              </li>
            ))}
          </ul>
        </dd>
      </dl>
      <Clock applicationId={application.application_id} words={words} />
      <PastDecisions applicationId={application.application_id} />
      <SignedFormsPanel
        application={application.application_id}
        snap
        applicant={applicant}
        people={[applicant]}
      />
      <AnswersLink applicationId={application.application_id} />
      <NacLink applicationId={application.application_id} />
      <p className="mb-4">{t('decide.what')}</p>
      {approved && (
        <div className="mb-6">
          <label htmlFor="month" className="font-semibold">
            {t('decide.month.label')}
          </label>
          <select
            id="month"
            className="mt-1 block rounded border border-slate-500 bg-white p-2"
            value={month}
            onChange={(e) => setMonth(e.target.value)}
            aria-describedby="month-hint"
          >
            <option value="">{t('decide.month.application')}</option>
            {laterMonths().map((first) => (
              <option key={first} value={first}>
                {monthOf(first, i18n.language)}
              </option>
            ))}
          </select>
          <p id="month-hint" className="mt-1 text-sm text-slate-700">
            {t('decide.month.hint')}
          </p>
        </div>
      )}
      <div className="mb-6 flex items-start gap-3">
        <input
          id="leave-out"
          type="checkbox"
          className="mt-1 size-5 shrink-0"
          checked={leaveOut}
          onChange={(e) => setLeaveOut(e.target.checked)}
          aria-describedby="leave-out-hint"
        />
        <div>
          <label htmlFor="leave-out" className="font-semibold">
            {t('decide.leaveOut')}
          </label>
          <p id="leave-out-hint" className="text-sm text-slate-700">
            {t('decide.leaveOutHint')}
          </p>
          <p className="mt-1 text-sm text-slate-700">{t('decide.leaveOutRecords')}</p>
        </div>
      </div>
      {problem && (
        <p role="alert" className="mb-4 border-l-8 border-red-800 bg-red-50 p-4">
          {t([`decide.problem.${problem}`, 'decide.problem.refused'])}
        </p>
      )}
      <Button primary busy={deciding} onClick={() => void decide()}>
        {t(deciding ? 'decide.submitting' : 'decide.submit')}
      </Button>
    </>
  );
}

function Application({ id }: { id: string }) {
  const { t } = useTranslation();
  const query = usePrivateQuery(['application', id], (token) => getSnapApplication(id, token));
  return (
    <Loaded
      query={query}
      loading={t('decide.loading')}
      problem={(status) => t(status === 404 || status === 422 ? 'decide.notFound' : 'decide.error')}
    >
      {(application) => <Decide application={application} />}
    </Loaded>
  );
}

export function DecidePage() {
  const { t } = useTranslation();
  const { applicationId = '' } = useParams();
  return (
    <Page title={t('decide.title')}>
      <Guard
        signedOut={t('decide.signedOut')}
        permission="determination:create"
        noPermission={t('decide.noPermission')}
      >
        {() => <Application id={applicationId} />}
      </Guard>
    </Page>
  );
}
