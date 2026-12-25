/** A person's case view (#48): their coverage, applications, every decision about them and every
 * version of every record about them. docs/architecture/case-view.md */
import { useTranslation } from 'react-i18next';
import { Link, useParams } from 'react-router-dom';

import { Guard } from '../auth/Guard';
import { usePrivateQuery } from '../auth/usePrivateQuery';
import { RecordHistoryList } from '../case/RecordHistory';
import { AccountLinks } from '../case/AccountLinks';
import { DeathPanel } from '../case/DeathPanel';
import { MedicareNumberPanel } from '../case/MedicareNumberPanel';
import { Representatives } from '../case/Representatives';
import { TmsisRecords } from '../case/TmsisRecords';
import { DemoTag } from '../components/Demo';
import { Loaded } from '../components/Loaded';
import { Page } from '../components/Page';
import { AUDIT_READ } from '../lib/accessHistory';
import { useWords } from '../determination/useWords';
import { dayBefore, longDate, moment, monthOf, todayInRhodeIsland } from '../lib/format';
import {
  getCase,
  getCaseHistory,
  type Case,
  type CaseApplication,
  type Coverage,
  type StaffCase,
} from '../lib/people';
import { PROGRAMS } from '../lib/ssiApplications';
import { useRecordWords } from '../record/useRecordWords';

/** The page that shows an application, if one does. */
const applicationPath = ({ kind, application_id: id }: CaseApplication) =>
  kind === null
    ? null
    : kind === 'snap'
      ? `/snap/applications/${id}`
      : `${PROGRAMS[kind].path}/${id}`;

function useProgram() {
  const { t } = useTranslation();
  return (program: string, group?: string | null) =>
    t(group ? [`ssi.groups.${group}`, `person.programs.${program}`] : `person.programs.${program}`);
}

function CoverageList({ coverage }: { coverage: Coverage[] }) {
  const { t, i18n } = useTranslation();
  const program = useProgram();
  const date = (iso: string) => longDate(iso, i18n.language);
  if (coverage.length === 0) return <p>{t('person.coverage.none')}</p>;
  return (
    <ul className="list-disc pl-6">
      {coverage.map((c) => (
        <li key={`${c.determination_id} ${c.start}`}>
          {t(
            c.goes_on
              ? 'person.coverage.goesOn'
              : c.end
                ? 'person.coverage.period'
                : 'person.coverage.open',
            {
              program: program(c.program, c.eligibility_group),
              from: date(c.start),
              to: c.end ? date(dayBefore(c.end)) : '',
            },
          )}{' '}
          <Link to={`/determinations/${c.determination_id}`} className="underline">
            {t('person.coverage.decision')}
          </Link>
          {c.ended_by_determination_id && (
            <>
              {' '}
              <Link to={`/determinations/${c.ended_by_determination_id}`} className="underline">
                {t('person.coverage.endedBy')}
              </Link>
            </>
          )}
        </li>
      ))}
    </ul>
  );
}

function Renewals({ found }: { found: StaffCase }) {
  const { t, i18n } = useTranslation();
  const program = useProgram();
  if (found.renewals.length === 0) return <p>{t('person.renewals.none')}</p>;
  const today = todayInRhodeIsland();
  return (
    <ul className="list-disc pl-6">
      {found.renewals.map((r) => {
        const on = found.applications.find((a) => a.application_id === r.application_id);
        const path = on && applicationPath(on);
        return (
          <li key={`${r.program} ${r.last_day}`}>
            {t(r.last_day < today ? 'person.renewals.late' : 'person.renewals.due', {
              program: program(r.program),
              date: longDate(r.last_day, i18n.language),
            })}{' '}
            {path && (
              <Link to={path} className="underline">
                {t('tasks.decide.open')}
              </Link>
            )}
          </li>
        );
      })}
    </ul>
  );
}

function Applications({ applications }: { applications: CaseApplication[] }) {
  const { t, i18n } = useTranslation();
  const program = useProgram();
  if (applications.length === 0) return <p>{t('person.applications.none')}</p>;
  return (
    <table className="w-full border-collapse text-left">
      <thead>
        <tr className="border-b border-slate-400">
          <th scope="col" className="py-2 pr-4">
            {t('person.applications.program')}
          </th>
          <th scope="col" className="py-2 pr-4">
            {t('decide.applied')}
          </th>
          <th scope="col" className="py-2 pr-4">
            {t('person.applications.role')}
          </th>
          <th scope="col" className="py-2">
            <span className="sr-only">{t('decide.open.submit')}</span>
          </th>
        </tr>
      </thead>
      <tbody>
        {applications.map((a) => {
          const path = applicationPath(a);
          return (
            <tr key={a.application_id} className="border-b border-slate-200">
              <td className="py-2 pr-4">
                {a.kind && a.kind !== 'snap' ? t(`nav.${a.kind}`) : program(a.program)}
              </td>
              <td className="py-2 pr-4">{longDate(a.application_date, i18n.language)}</td>
              <td className="py-2 pr-4">
                {t(a.applicant ? 'person.applications.applicant' : 'person.applications.onIt')}
              </td>
              <td className="py-2">
                {path && (
                  <Link to={path} className="underline">
                    {t('decide.open.submit')}
                  </Link>
                )}
              </td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

function Decisions({ found }: { found: Case }) {
  const { t, i18n } = useTranslation();
  const program = useProgram();
  if (found.determinations.length === 0) return <p>{t('person.decisions.none')}</p>;
  return (
    <ul className="list-disc pl-6">
      {found.determinations.map((d) => (
        <li key={d.determination_id}>
          {d.demo && <DemoTag />}
          <Link to={`/determinations/${d.determination_id}`} className="underline">
            {t(d.month ? 'person.decisions.item' : 'person.decisions.itemNoMonth', {
              program: program(d.program),
              month: d.month ? monthOf(d.month, i18n.language) : '',
              outcome: t(`result.outcome.${d.outcome}.title`),
            })}
          </Link>
          {', '}
          {moment(d.created_at, i18n.language)}
          {!d.about_them && <> ({t('person.decisions.aboutSomeoneElse')})</>}
        </li>
      ))}
    </ul>
  );
}

function Records({ found }: { found: Case }) {
  const { t } = useTranslation();
  const me = {
    id: found.person_id,
    given_name: found.given_name ?? '',
    family_name: found.family_name ?? '',
  };
  const words = useWords([me]);
  const name = words.person(found.person_id);
  // Someone else in a record is not named here: their own case view does.
  const person = (id: string) => (id === found.person_id ? name : t('person.someoneElse'));
  const recordWords = useRecordWords({ ...words, person }, found.person_id);
  const query = usePrivateQuery(['person-history', found.person_id], (token) =>
    getCaseHistory(found.person_id, token),
  );
  return (
    <Loaded
      query={query}
      loading={t('person.records.loading')}
      problem={() => t('person.records.error')}
    >
      {({ records }) => <RecordHistoryList records={records} words={recordWords} />}
    </Loaded>
  );
}

function CaseView({ found, permissions }: { found: StaffCase; permissions: string[] }) {
  const { t, i18n } = useTranslation();
  // Recording a death decides on coverage, so it takes both.
  const mayRecordDeath = ['evidence:record', 'determination:create'].every((p) =>
    permissions.includes(p),
  );
  const name = [found.given_name, found.family_name].filter(Boolean).join(' ');
  return (
    <>
      <p className="mb-2">{t('decide.unofficial')}</p>
      <dl className="mb-6">
        <dt className="font-semibold">{t('person.name')}</dt>
        <dd className="mb-2">{name || t('person.noName')}</dd>
        <dt className="font-semibold">{t('person.number')}</dt>
        <dd className={found.death ? 'mb-2' : undefined}>{found.person_id}</dd>
        {found.death && (
          <>
            <dt className="font-semibold">{t('person.death.title')}</dt>
            <dd>
              {t(`person.death.${found.death.confirmed ? 'confirmed' : 'unconfirmed'}`, {
                date: longDate(found.death.died_on, i18n.language),
              })}
            </dd>
          </>
        )}
      </dl>
      {permissions.includes(AUDIT_READ) && (
        <p className="mb-6">
          <Link to={`/access-history/${found.person_id}`} className="underline">
            {t('accessHistory.fromPerson')}
          </Link>
        </p>
      )}
      <section className="mb-6">
        <h2 className="mb-2 text-xl font-bold">{t('person.coverage.title')}</h2>
        <CoverageList coverage={found.coverage} />
      </section>
      <section className="mb-6">
        <h2 className="mb-2 text-xl font-bold">{t('person.renewals.title')}</h2>
        <p className="mb-2">{t('person.renewals.intro')}</p>
        <Renewals found={found} />
      </section>
      {permissions.includes('evidence:record') && (
        <section className="mb-6">
          <h2 className="mb-2 text-xl font-bold">{t('person.medicareNumber.title')}</h2>
          <MedicareNumberPanel personId={found.person_id} onRecord={found.medicare_number} />
        </section>
      )}
      {mayRecordDeath && (
        <section className="mb-6">
          <h2 className="mb-2 text-xl font-bold">{t('person.death.title')}</h2>
          <DeathPanel personId={found.person_id} death={found.death} />
        </section>
      )}
      {permissions.includes('person:read') && (
        <section className="mb-6">
          <h2 className="mb-2 text-xl font-bold">{t('person.representatives.title')}</h2>
          <p className="mb-2">{t('person.representatives.intro')}</p>
          <Representatives
            personId={found.person_id}
            canRecord={permissions.includes('evidence:record')}
          />
        </section>
      )}
      {permissions.includes('person:read') && (
        <section className="mb-6">
          <h2 className="mb-2 text-xl font-bold">{t('person.tmsis.title')}</h2>
          <p className="mb-2">{t('person.tmsis.intro')}</p>
          <TmsisRecords
            personId={found.person_id}
            canRecord={permissions.includes('evidence:record')}
          />
        </section>
      )}
      {permissions.includes('account:link') && (
        <section className="mb-6">
          <h2 className="mb-2 text-xl font-bold">{t('person.access.title')}</h2>
          <AccountLinks personId={found.person_id} />
        </section>
      )}
      <section className="mb-6">
        <h2 className="mb-2 text-xl font-bold">{t('person.applications.title')}</h2>
        <Applications applications={found.applications} />
      </section>
      <section className="mb-6">
        <h2 className="mb-2 text-xl font-bold">{t('person.decisions.title')}</h2>
        <Decisions found={found} />
      </section>
      <section className="mb-6">
        <h2 className="mb-2 text-xl font-bold">{t('person.records.title')}</h2>
        <p className="mb-4">{t('person.records.intro')}</p>
        <Records found={found} />
      </section>
    </>
  );
}

function Person({ id, permissions }: { id: string; permissions: string[] }) {
  const { t } = useTranslation();
  const query = usePrivateQuery(['person-case', id], (token) => getCase(id, token));
  return (
    <Loaded
      query={query}
      loading={t('person.loading')}
      problem={(status) => t(status === 404 || status === 422 ? 'person.notFound' : 'person.error')}
    >
      {(found) => <CaseView found={found} permissions={permissions} />}
    </Loaded>
  );
}

export function PersonPage() {
  const { t } = useTranslation();
  const { personId = '' } = useParams();
  return (
    <Page title={t('person.title')}>
      <Guard
        signedOut={t('person.signedOut')}
        permission="determination:read"
        noPermission={t('person.noPermission')}
      >
        {(me) => <Person id={personId} permissions={me.permissions} />}
      </Guard>
    </Page>
  );
}
