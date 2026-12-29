import { useQueryClient } from '@tanstack/react-query';
import { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Link, useParams, useSearchParams } from 'react-router-dom';

import { Guard } from '../auth/Guard';
import { CaseLink } from '../case/CaseLink';
import { ChecksPanel } from '../case/ChecksPanel';
import { DelaysPanel } from '../case/DelaysPanel';
import { EngagementPanel } from '../case/EngagementPanel';
import { RequestsPanel } from '../case/RequestsPanel';
import { SignedFormsPanel } from '../case/SignedFormsPanel';
import { useAuth } from '../auth/useAuth';
import { useMe } from '../auth/useMe';
import { usePrivateQuery } from '../auth/usePrivateQuery';
import { Button } from '../components/Button';
import { DemoTag } from '../components/Demo';
import { Loaded } from '../components/Loaded';
import { MonthSelect } from '../components/MonthSelect';
import { Page } from '../components/Page';
import { problemOf } from '../determination/problem';
import { personLabel } from '../intake/labels';
import { dayBefore, longDate, moment, monthOf, todayInRhodeIsland } from '../lib/format';
import {
  decideApplication,
  getApplication,
  listApplicationDeterminations,
  monthsAround,
  namedPeople,
  type SsiApplication,
  type SsiDecided,
  type MedicaidKind,
} from '../lib/ssiApplications';
import { LtssAnswers } from '../ssi/LtssAnswers';
import { MspAnswers } from '../ssi/MspAnswers';

const decisionsKey = (kind: MedicaidKind, id: string) => ['ssi-determinations', kind, id];

type Name = (id: string) => string;

/** The decisions already recorded on the application, newest first: whom and which month. */
function PastDecisions({
  kind,
  applicationId,
  name,
}: {
  kind: MedicaidKind;
  applicationId: string;
  name: Name;
}) {
  const { t, i18n } = useTranslation();
  const query = usePrivateQuery(decisionsKey(kind, applicationId), (token) =>
    listApplicationDeterminations(kind, applicationId, token),
  );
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
                    {t('ssi.decide.decision', {
                      name: name(d.person_id),
                      month: d.month ? monthOf(d.month, i18n.language) : '',
                      outcome: t(`result.outcome.${d.outcome}.title`),
                    })}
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

/** What a request just decided, for each person applying, and the eligibility it granted.
 * `applying` is in the order of the determinations: the applicant first. */
function JustDecided({
  decided,
  applying,
  name,
}: {
  decided: SsiDecided;
  applying: string[];
  name: Name;
}) {
  const { t, i18n } = useTranslation();
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => heading.current?.focus(), [decided]);
  const date = (iso: string) => longDate(iso, i18n.language);
  return (
    <section className="mb-6 border-l-8 border-slate-500 bg-slate-50 p-4">
      <h2 ref={heading} tabIndex={-1} className="mb-2 text-xl font-bold">
        {t('ssi.decide.done.title')}
      </h2>
      <ul className="mb-2 list-disc pl-6">
        {decided.determinations.map((d, n) => (
          <li key={d.determination_id}>
            {d.demo && <DemoTag />}
            <Link to={`/determinations/${d.determination_id}`} className="underline">
              {t('ssi.decide.decision', {
                name: name(applying[n] ?? ''),
                month: monthOf(d.dates.benefit_month, i18n.language),
                outcome: t(`result.outcome.${d.outcome}.title`),
              })}
            </Link>
          </li>
        ))}
      </ul>
      {decided.granted.length === 0 ? (
        <p>{t('ssi.decide.done.none')}</p>
      ) : (
        <ul className="list-disc pl-6">
          {decided.granted.map((g) => (
            <li key={`${g.determination_id} ${g.start}`}>
              {t('ssi.decide.done.granted', {
                name: name(g.person_id),
                group: t(`ssi.groups.${g.eligibility_group}`),
                from: date(g.start),
                to: date(dayBefore(g.end)),
              })}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function Decide({ kind, application }: { kind: MedicaidKind; application: SsiApplication }) {
  const { t, i18n } = useTranslation();
  const { user } = useAuth();
  const me = useMe();
  const client = useQueryClient();
  const [searchParams] = useSearchParams();
  const asked = searchParams.get('month');
  const months = monthsAround(kind, application.application_date, todayInRhodeIsland());
  // Only pre-select a month the dropdown offers: any renewal due is among them (TasksPage.tsx).
  const offered = asked && months.includes(asked) ? asked : '';
  const [month, setMonth] = useState(offered);
  const [receivedOn, setReceivedOn] = useState('');
  const [deciding, setDeciding] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [decided, setDecided] = useState<SsiDecided | null>(null);
  const people = namedPeople(application);
  const name: Name = (id) => personLabel({ people }, id, t);
  const date = (iso: string) => longDate(iso, i18n.language);
  const id = application.application_id;
  const applicant = application.applicant;
  const applying = application.people
    // A spouse who asks for long-term care too is decided on an application of their own.
    .filter((p) => (kind === 'ltss' ? p.person_id === applicant : p.applying))
    .map((p) => p.person_id)
    .sort((a, b) => Number(b === applicant) - Number(a === applicant));
  const named = applying.map((who) => ({ id: who, name: name(who) }));

  const open = useRef(false);
  useEffect(() => {
    open.current = true;
    return () => {
      open.current = false;
    };
  }, []);

  // Not a TanStack mutation, because its cache would keep a copy of the decisions.
  async function decide() {
    setDeciding(true);
    setProblem(null);
    setDecided(null);
    try {
      const made = await decideApplication(
        kind,
        id,
        month || null,
        user?.access_token as string,
        receivedOn || null,
      );
      if (!open.current) return;
      setDecided(made);
      const key = ['private', user?.profile.sub, ...decisionsKey(kind, id)];
      await client.invalidateQueries({ queryKey: key });
    } catch (error) {
      setProblem(problemOf(error));
    }
    setDeciding(false);
  }

  return (
    <>
      <p className="mb-2">{t('decide.unofficial')}</p>
      <dl className="mb-6">
        <dt className="font-semibold">{t('decide.number')}</dt>
        <dd className="mb-2">{id}</dd>
        <dt className="font-semibold">{t('decide.applied')}</dt>
        <dd className="mb-2">{date(application.application_date)}</dd>
        <dt className="font-semibold">{t('decide.people')}</dt>
        <dd>
          <ul className="list-disc pl-6">
            {application.people.map((p) => (
              <li key={p.person_id}>
                {t(
                  p.person_id === application.applicant
                    ? 'ssi.decide.applicant'
                    : p.applying
                      ? [`${kind}.decide.alsoApplying`, 'ssi.decide.spouseApplying']
                      : [`${kind}.decide.notApplying`, 'ssi.decide.spouseNotApplying'],
                  { name: name(p.person_id) },
                )}
                <CaseLink personId={p.person_id} name={name(p.person_id)} />
              </li>
            ))}
          </ul>
        </dd>
      </dl>
      {decided && <JustDecided decided={decided} applying={applying} name={name} />}
      <PastDecisions kind={kind} applicationId={id} name={name} />
      <SignedFormsPanel
        application={id}
        snap={false}
        applicant={{ id: applicant, name: name(applicant) }}
        people={named}
        months={months.filter((m) => m > application.application_date)}
        month={offered}
      />
      {kind === 'msp' && me.data?.permissions.includes('evidence:record') && (
        <MspAnswers applicationId={id} name={name} />
      )}
      {kind === 'ltss' && me.data?.permissions.includes('evidence:record') && (
        <LtssAnswers applicationId={id} name={name} />
      )}
      {me.data?.permissions.includes('evidence:record') && (
        <>
          {/* The State has no time of its own for MSP, and a MAGI application is complete when
              filed (complete-applications.md). */}
          {(kind === 'ead' || kind === 'ltss') && <RequestsPanel application={id} people={named} />}
          <ChecksPanel
            kind={kind}
            application={id}
            applied={application.application_date}
            months={months}
            people={application.people.map((p) => ({ id: p.person_id, name: name(p.person_id) }))}
            applying={named}
          />
          {kind === 'magi' && (
            <EngagementPanel
              application={id}
              applied={application.application_date}
              people={named}
            />
          )}
          <DelaysPanel late={{ application: id }} mayRecord people={named} />
        </>
      )}
      <p className="mb-4">{t(`${kind}.decide.what`)}</p>
      <MonthSelect
        id="month"
        label={t('decide.month.label')}
        hint={t(`${kind}.decide.month.hint`)}
        applied={application.application_date}
        months={months}
        value={month}
        onChange={setMonth}
      />
      <div className="mb-6">
        <label htmlFor="received-on" className="font-semibold">
          {t('ssi.decide.received.label')}
        </label>
        <input
          id="received-on"
          type="date"
          className="mt-1 block rounded border border-slate-500 bg-white p-2"
          value={receivedOn}
          onChange={(e) => setReceivedOn(e.target.value)}
          aria-describedby="received-on-hint"
        />
        <p id="received-on-hint" className="mt-1 text-sm text-slate-700">
          {t('ssi.decide.received.hint')}
        </p>
      </div>
      {problem && (
        <p role="alert" className="mb-4 border-l-8 border-red-800 bg-red-50 p-4">
          {t([
            `${kind}.decide.problem.${problem}`,
            `decide.problem.${problem}`,
            'decide.problem.refused',
          ])}
        </p>
      )}
      <Button primary busy={deciding} onClick={() => void decide()}>
        {t(deciding ? 'decide.submitting' : 'decide.submit')}
      </Button>
    </>
  );
}

function Application({ kind, id }: { kind: MedicaidKind; id: string }) {
  const { t } = useTranslation();
  const query = usePrivateQuery(['ssi-application', kind, id], (token) =>
    getApplication(kind, id, token),
  );
  return (
    <Loaded
      query={query}
      loading={t('decide.loading')}
      problem={(status) => t(status === 404 || status === 422 ? 'decide.notFound' : 'decide.error')}
    >
      {(application) => <Decide kind={kind} application={application} />}
    </Loaded>
  );
}

/** Decide a month of an application of the program for each person applying. */
export function SsiDecidePage({ kind }: { kind: MedicaidKind }) {
  const { t } = useTranslation();
  const { applicationId = '' } = useParams();
  return (
    <Page title={t(`${kind}.decide.title`)}>
      <Guard
        signedOut={t(`${kind}.decide.signedOut`)}
        permission="determination:create"
        noPermission={t('decide.noPermission')}
      >
        {() => <Application kind={kind} id={applicationId} />}
      </Guard>
    </Page>
  );
}
