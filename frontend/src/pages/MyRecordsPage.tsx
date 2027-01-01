/** My records (#20): docs/architecture/account-links.md. Someone signed in types the code a worker
 * gave them, and then sees their coverage, applications and decisions, and those of the people on
 * the applications they made, or of the person they represent. Nobody else's. */
import { useState, type FormEvent } from 'react';
import { useTranslation } from 'react-i18next';
import { Link, useParams } from 'react-router-dom';

import { Guard } from '../auth/Guard';
import { useAuth } from '../auth/useAuth';
import { usePrivateQuery } from '../auth/usePrivateQuery';
import { Button } from '../components/Button';
import { DemoTag } from '../components/Demo';
import { Loaded } from '../components/Loaded';
import { Page } from '../components/Page';
import { ApiError } from '../lib/api';
import {
  claimLink,
  myCase,
  myNotice,
  myNotices,
  myPeople,
  type MyNotice,
  type MyPerson,
} from '../lib/accountLinks';
import { NoticeText } from './NoticePage';
import { dayBefore, longDate, monthOf } from '../lib/format';
import type { Case } from '../lib/people';
import { APPLY_ONLINE_PATH } from './ApplyOnlinePage';

const nameOf = (p: { given_name: string | null; family_name: string | null }) =>
  [p.given_name, p.family_name].filter(Boolean).join(' ');

function Claim({ onLinked }: { onLinked: () => void }) {
  const { t } = useTranslation();
  const { user } = useAuth();
  const [code, setCode] = useState('');
  const [busy, setBusy] = useState(false);
  const [said, setSaid] = useState<{ key: string; alert: boolean } | null>(null);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (busy) return;
    if (!code.trim()) return setSaid({ key: 'empty', alert: true });
    setBusy(true);
    try {
      const linked = await claimLink(code, user?.access_token ?? '');
      setCode('');
      setSaid({ key: linked.kind === 'self' ? 'linkedSelf' : 'linkedOther', alert: false });
      onLinked();
    } catch (error) {
      const status = error instanceof ApiError ? error.status : 0;
      // A code that can't be one (too long, say) is as unusable as one that isn't on record.
      const key =
        status === 404 || status === 422 ? 'notUsable' : status === 429 ? 'tooMany' : 'failed';
      setSaid({ key, alert: true });
    }
    setBusy(false);
  }

  return (
    <form onSubmit={(e) => void submit(e)} className="mb-6" noValidate>
      <label htmlFor="link-code" className="mb-1 block font-semibold">
        {t('myRecords.claim.label')}
      </label>
      <p id="link-code-hint" className="mb-2">
        {t('myRecords.claim.hint')}
      </p>
      <div className="flex flex-wrap gap-2">
        <input
          id="link-code"
          aria-describedby="link-code-hint"
          autoComplete="one-time-code"
          className="rounded border border-slate-500 px-2 py-1 font-mono uppercase"
          value={code}
          onChange={(e) => setCode(e.target.value)}
        />
        <Button primary busy={busy} type="submit">
          {t('myRecords.claim.submit')}
        </Button>
      </div>
      <div role={said?.alert ? 'alert' : 'status'} className="mt-2">
        {said && t(`myRecords.claim.said.${said.key}`)}
      </div>
    </form>
  );
}

function People({ people, current }: { people: MyPerson[]; current: string | undefined }) {
  const { t } = useTranslation();
  if (people.length === 0) return <p className="mb-6">{t('myRecords.none')}</p>;
  return (
    <ul className="mb-6 list-disc pl-6">
      {people.map((p) => (
        <li key={p.person_id}>
          <Link
            to={`/my-records/${p.person_id}`}
            className="underline"
            aria-current={p.person_id === current ? 'page' : undefined}
          >
            {nameOf(p) || t('person.noName')}
          </Link>{' '}
          ({t(p.kind === 'self' ? 'myRecords.you' : 'myRecords.youActFor')})
        </li>
      ))}
    </ul>
  );
}

function Records({ found }: { found: Case }) {
  const { t, i18n } = useTranslation();
  const date = (iso: string) => longDate(iso, i18n.language);
  const program = (p: string, group?: string | null) =>
    t(group ? [`ssi.groups.${group}`, `person.programs.${p}`] : `person.programs.${p}`);
  return (
    <>
      <h2 className="mb-2 text-xl font-bold">
        {t('myRecords.about', { name: nameOf(found) || t('person.noName') })}
      </h2>
      <section className="mb-6">
        <h3 className="mb-2 text-lg font-bold">{t('person.coverage.title')}</h3>
        {found.coverage.length === 0 ? (
          <p>{t('person.coverage.none')}</p>
        ) : (
          <ul className="list-disc pl-6">
            {found.coverage.map((c) => (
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
                )}
              </li>
            ))}
          </ul>
        )}
      </section>
      <section className="mb-6">
        <h3 className="mb-2 text-lg font-bold">{t('person.applications.title')}</h3>
        {found.applications.length === 0 ? (
          <p>{t('person.applications.none')}</p>
        ) : (
          <ul className="list-disc pl-6">
            {found.applications.map((a) => (
              <li key={a.application_id}>
                {t('myRecords.application', {
                  program: program(a.program),
                  date: date(a.application_date),
                  role: t(
                    a.applicant ? 'person.applications.applicant' : 'person.applications.onIt',
                  ),
                })}
              </li>
            ))}
          </ul>
        )}
      </section>
      <section className="mb-6">
        <h3 className="mb-2 text-lg font-bold">{t('person.decisions.title')}</h3>
        {found.determinations.length === 0 ? (
          <p>{t('person.decisions.none')}</p>
        ) : (
          <ul className="list-disc pl-6">
            {found.determinations.map((d) => (
              <li key={d.determination_id}>
                {d.demo && <DemoTag />}
                {t(d.month ? 'person.decisions.item' : 'person.decisions.itemNoMonth', {
                  program: program(d.program),
                  month: d.month ? monthOf(d.month, i18n.language) : '',
                  outcome: t(`result.outcome.${d.outcome}.title`),
                })}
              </li>
            ))}
          </ul>
        )}
      </section>
    </>
  );
}

function Selected({ id }: { id: string }) {
  const { t } = useTranslation();
  const query = usePrivateQuery(['my-case', id], (token) => myCase(id, token));
  return (
    <Loaded
      query={query}
      loading={t('myRecords.loading')}
      problem={(status) =>
        t(status === 404 || status === 422 ? 'myRecords.notYours' : 'myRecords.error')
      }
    >
      {(found) => (
        <>
          <Records found={found} />
          <Notices personId={id} />
        </>
      )}
    </Loaded>
  );
}

/** The notices given about them (#42): listed once given, never before. */
function Notices({ personId }: { personId: string }) {
  const { t, i18n } = useTranslation();
  const query = usePrivateQuery(['my-notices', personId], (token) => myNotices(personId, token));
  return (
    <section className="mb-6">
      <h3 className="mb-2 text-lg font-bold">{t('myRecords.notices.title')}</h3>
      <Loaded query={query} loading={t('myRecords.loading')} problem={() => t('myRecords.error')}>
        {({ notices }) =>
          notices.length === 0 ? (
            <p>{t('myRecords.notices.none')}</p>
          ) : (
            <ul className="list-disc pl-6">
              {notices.map((n) => (
                <li key={n.notice_id}>
                  {n.demo && <DemoTag />}
                  {t('myRecords.notices.item', {
                    kind: t(`myRecords.notices.kinds.${n.kind}`),
                    program: t(`person.programs.${n.program}`),
                    date: longDate(n.given_on, i18n.language),
                  })}{' '}
                  {n.copy_for_representative && <>{t('myRecords.notices.copy')} </>}
                  <Link
                    to={`/my-records/${encodeURIComponent(personId)}/notices/${encodeURIComponent(n.notice_id)}`}
                    className="underline"
                  >
                    {t('myRecords.notices.open')}
                  </Link>
                </li>
              ))}
            </ul>
          )
        }
      </Loaded>
    </section>
  );
}

function Given({ given }: { given: MyNotice }) {
  const { t, i18n } = useTranslation();
  return (
    <p className="mb-4">
      {t('myRecords.notices.given', {
        date: longDate(given.given_on, i18n.language),
        method: t(`notice.given.method.${given.method}`),
      })}
    </p>
  );
}

function ReadNotice({ personId, noticeId }: { personId: string; noticeId: string }) {
  const { t } = useTranslation();
  const query = usePrivateQuery(['my-notice', personId, noticeId], (token) =>
    myNotice(personId, noticeId, token),
  );
  return (
    <>
      <p className="mb-4">
        <Link to={`/my-records/${encodeURIComponent(personId)}`} className="underline">
          {t('myRecords.notices.back')}
        </Link>
      </p>
      <Loaded
        query={query}
        loading={t('myRecords.notices.loading')}
        problem={(status) =>
          t(
            status === 409
              ? 'myRecords.notices.cannotShow'
              : status === 404 || status === 422
                ? 'myRecords.notices.notYours'
                : 'myRecords.notices.error',
          )
        }
      >
        {({ given, notice }) => (
          <>
            <Given given={given} />
            <NoticeText notice={notice} />
          </>
        )}
      </Loaded>
    </>
  );
}

/** One notice as it was given: its words, in its language. */
export function MyNoticePage() {
  const { t } = useTranslation();
  const { personId = '', noticeId = '' } = useParams();
  return (
    <Page title={t('myRecords.notices.title')}>
      <Guard
        signedOut={t('myRecords.signedOut')}
        permission="own_record:read"
        noPermission={t('myRecords.noPermission')}
      >
        {() => <ReadNotice personId={personId} noticeId={noticeId} />}
      </Guard>
    </Page>
  );
}

function Mine({ canLink, canApply }: { canLink: boolean; canApply: boolean }) {
  const { t } = useTranslation();
  const { personId } = useParams();
  const people = usePrivateQuery(['my-people'], myPeople);
  return (
    <>
      <p className="mb-4">{t('myRecords.intro')}</p>
      {canApply && (
        <p className="mb-4">
          <Link to={APPLY_ONLINE_PATH} className="underline">
            {t('myRecords.apply')}
          </Link>
        </p>
      )}
      {canLink && <Claim onLinked={() => void people.refetch()} />}
      <Loaded query={people} loading={t('myRecords.loading')} problem={() => t('myRecords.error')}>
        {({ people: found }) => <People people={found} current={personId} />}
      </Loaded>
      {personId && <Selected id={personId} />}
    </>
  );
}

export function MyRecordsPage() {
  const { t } = useTranslation();
  return (
    <Page title={t('myRecords.title')}>
      <Guard
        signedOut={t('myRecords.signedOut')}
        permission="own_record:read"
        noPermission={t('myRecords.noPermission')}
      >
        {(me) => (
          <Mine
            canLink={me.permissions.includes('own_record:link')}
            canApply={me.permissions.includes('own_application:file')}
          />
        )}
      </Guard>
    </Page>
  );
}
