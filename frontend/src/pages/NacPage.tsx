/** The worker's screen for the National Accuracy Clearinghouse (#37): docs/architecture/nac.md. */
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Link, useParams } from 'react-router-dom';

import { Guard } from '../auth/Guard';
import { useAuth } from '../auth/useAuth';
import { usePrivateQuery } from '../auth/usePrivateQuery';
import { Button } from '../components/Button';
import { DemoTag } from '../components/Demo';
import { TextField } from '../components/fields';
import { Loaded } from '../components/Loaded';
import { Page } from '../components/Page';
import { SUPPORTED_LANGUAGES } from '../i18n';
import { today } from '../intake/draft';
import { personLabel } from '../intake/labels';
import { ApiError } from '../lib/api';
import {
  getNac,
  getNacNotice,
  queryNac,
  recordNacNoticeGiven,
  resolveNacMatch,
  type Nac,
  type NacMatch,
  type NacNotice,
  type NacResolution,
} from '../lib/nac';
import { longDate, monthOf } from '../lib/format';
import { getSnapApplication, type SnapApplication } from '../lib/snapApplications';

/** 401, 403 and 503 mean the same thing everywhere a NAC request can fail. */
function commonProblem(error: unknown): string | null {
  if (!(error instanceof ApiError)) return 'error';
  if (error.status === 401) return 'signedOut';
  if (error.status === 403) return 'forbidden';
  if (error.status === 503) return 'unavailable';
  return null;
}

/** Why querying the NAC could not be completed. */
function queryProblemOf(error: unknown): string {
  const common = commonProblem(error);
  if (common) return common;
  const type = error instanceof ApiError ? error.issues[0]?.type : undefined;
  return type === 'too_many_queries' ? type : 'error';
}

/** Why a match's resolution could not be recorded (422: `before_query`, `in_future`). */
function resolveProblemOf(error: unknown): string {
  const common = commonProblem(error);
  if (common) return common;
  const type = error instanceof ApiError ? error.issues[0]?.type : undefined;
  return type === 'before_query' || type === 'in_future' ? type : 'error';
}

/** Why the notice of match results could not be sent or recorded as given (409). */
function noticeProblemOf(error: unknown): string {
  const common = commonProblem(error);
  if (common) return common;
  const type = error instanceof ApiError ? error.issues[0]?.type : undefined;
  if (type === 'already_given' || type === 'no_notice_needed' || type === 'name_missing') {
    return type;
  }
  return type === 'figures_not_reviewed' ? type : 'error';
}

/** Reads and, once resolved as a duplicate, sends the notice of match results for one match. */
function MatchNotice({
  applicationId,
  personId,
  matchId,
  refresh,
}: {
  applicationId: string;
  personId: string;
  matchId: string;
  refresh: () => void;
}) {
  const { t, i18n } = useTranslation();
  const { user } = useAuth();
  const [language, setLanguage] = useState(i18n.language);
  const [recording, setRecording] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const query = usePrivateQuery(
    ['nacNotice', applicationId, personId, matchId, language],
    (token) => getNacNotice(applicationId, personId, matchId, language, token),
  );

  async function record() {
    setRecording(true);
    setProblem(null);
    try {
      await recordNacNoticeGiven(applicationId, personId, matchId, user?.access_token as string);
      await query.refetch();
      refresh();
    } catch (error) {
      setProblem(noticeProblemOf(error));
    } finally {
      setRecording(false);
    }
  }

  const written = (notice: NacNotice) => (
    <article lang={notice.language} className="border border-slate-400 p-4">
      <p>{longDate(notice.dated, notice.language)}</p>
      <p className="mb-4">{notice.addressee}</p>
      <h4 className="mb-4 text-lg font-bold">
        {notice.draft && <DemoTag language={notice.language} />}
        {notice.title}
      </h4>
      {notice.sections.map((section) => (
        <section key={section.id} className="mb-4">
          <h5 className="mb-1 font-semibold">{section.heading}</h5>
          {section.passages.map(({ text, items }) => (
            <div key={text} className="mb-2">
              <p>{text}</p>
              {items.length > 0 && (
                <ul className="list-disc pl-6">
                  {items.map((item) => (
                    <li key={item}>{item}</li>
                  ))}
                </ul>
              )}
            </div>
          ))}
        </section>
      ))}
      <ul>
        {notice.contacts.map(({ label, name, phone }) => (
          <li key={label}>
            {label}: {[name, phone].filter(Boolean).join(', ')}
          </li>
        ))}
      </ul>
      {!notice.given && (
        <Button primary busy={recording} onClick={() => void record()}>
          {t(recording ? 'nac.notice.recording' : 'nac.notice.record')}
        </Button>
      )}
      {notice.given && <p className="font-semibold">{t('nac.notice.given')}</p>}
    </article>
  );

  return (
    <div className="mt-3">
      <label className="mb-2 flex flex-wrap items-center gap-2">
        {t('nac.notice.language')}
        <select
          className="rounded border border-slate-500 bg-white px-2 py-1"
          value={language}
          onChange={(e) => setLanguage(e.target.value)}
        >
          {SUPPORTED_LANGUAGES.map((l) => (
            <option key={l.code} value={l.code} lang={l.code}>
              {l.label}
            </option>
          ))}
        </select>
      </label>
      <Loaded query={query} loading={t('nac.notice.loading')} problem={() => t('nac.notice.error')}>
        {written}
      </Loaded>
      {problem && (
        <p role="alert" className="mt-3 border-l-8 border-red-800 bg-red-50 p-3">
          {t(`nac.notice.problem.${problem}`)}
        </p>
      )}
    </div>
  );
}

/** How a worker records that a match was resolved as a duplicate or not (7 CFR 272.18(c)(3)(ii)). */
function ResolveMatch({
  applicationId,
  personId,
  matchId,
  onResolved,
}: {
  applicationId: string;
  personId: string;
  matchId: string;
  onResolved: () => void;
}) {
  const { t } = useTranslation();
  const { user } = useAuth();
  const [resolution, setResolution] = useState<NacResolution | ''>('');
  const [resolvedOn, setResolvedOn] = useState(today);
  const [sending, setSending] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  async function submit() {
    if (!resolution) {
      setProblem('choose');
      return;
    }
    setSending(true);
    setProblem(null);
    try {
      await resolveNacMatch(
        applicationId,
        personId,
        matchId,
        { resolution, resolved_on: resolvedOn },
        user?.access_token as string,
      );
      onResolved();
    } catch (error) {
      setProblem(resolveProblemOf(error));
    } finally {
      setSending(false);
    }
  }

  return (
    <div className="mt-3 border-t border-slate-300 pt-3">
      <fieldset>
        <legend className="mb-1 font-semibold">{t('nac.resolve.label')}</legend>
        <div className="mb-2 flex flex-wrap gap-x-6">
          {(['not_duplicate', 'duplicate'] as const).map((value) => (
            <label key={value} className="flex items-center gap-2 py-1">
              <input
                type="radio"
                name={`resolution-${matchId}`}
                className="size-5"
                checked={resolution === value}
                onChange={() => setResolution(value)}
              />
              {t(`nac.resolve.${value}`)}
            </label>
          ))}
        </div>
      </fieldset>
      <TextField
        id={`resolved-on-${matchId}`}
        type="date"
        label={t('nac.resolve.resolvedOn')}
        value={resolvedOn}
        onChange={setResolvedOn}
      />
      <Button primary busy={sending} onClick={() => void submit()}>
        {t(sending ? 'nac.resolve.submitting' : 'nac.resolve.submit')}
      </Button>
      {problem && (
        <p role="alert" className="mt-3 border-l-8 border-red-800 bg-red-50 p-3">
          {t(`nac.resolve.problem.${problem}`)}
        </p>
      )}
    </div>
  );
}

function Match({
  applicationId,
  personId,
  match,
  language,
  refresh,
}: {
  applicationId: string;
  personId: string;
  match: NacMatch;
  language: string;
  refresh: () => void;
}) {
  const { t } = useTranslation();
  const [showNotice, setShowNotice] = useState(false);
  const [resolving, setResolving] = useState(!match.resolution);
  const canNotice = match.resolution === 'duplicate';

  return (
    <li className="mb-4 border border-slate-400 p-3">
      {match.vulnerable && (
        <p className="mb-2">
          <strong className="rounded bg-amber-800 px-2 py-0.5 text-sm font-bold text-white">
            {t('nac.match.vulnerable')}
          </strong>
        </p>
      )}
      <p>
        {t('nac.match.months', {
          months: match.months.map((m) => monthOf(m, language)).join(', '),
        })}
      </p>
      <p>{t('nac.match.initiated', { date: longDate(match.initiated_on, language) })}</p>
      {match.resolution && (
        <p>
          {t(`nac.match.resolution.${match.resolution}`, {
            date: longDate(match.resolved_on as string, language),
          })}
        </p>
      )}
      {match.notice_given_on && (
        <p>{t('nac.match.noticeGiven', { date: longDate(match.notice_given_on, language) })}</p>
      )}
      {!resolving && <Button onClick={() => setResolving(true)}>{t('nac.resolve.change')}</Button>}
      {resolving && (
        <ResolveMatch
          applicationId={applicationId}
          personId={personId}
          matchId={match.match_id}
          onResolved={() => {
            setResolving(false);
            refresh();
          }}
        />
      )}
      {canNotice && !showNotice && (
        <Button onClick={() => setShowNotice(true)}>{t('nac.notice.open')}</Button>
      )}
      {canNotice && showNotice && (
        <MatchNotice
          applicationId={applicationId}
          personId={personId}
          matchId={match.match_id}
          refresh={refresh}
        />
      )}
    </li>
  );
}

function NacView({
  application,
  nac,
  refresh,
}: {
  application: SnapApplication;
  nac: Nac;
  refresh: () => void;
}) {
  const { t, i18n } = useTranslation();
  const { user } = useAuth();
  const [querying, setQuerying] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const people = application.people.map((p) => ({ ...p, id: p.person_id }));
  const canQuery = nac.people.some((p) => !p.queried_on && p.waiting_for.length === 0);

  async function query() {
    setQuerying(true);
    setProblem(null);
    try {
      await queryNac(application.application_id, user?.access_token as string);
      refresh();
    } catch (error) {
      setProblem(queryProblemOf(error));
    } finally {
      setQuerying(false);
    }
  }

  return (
    <>
      <p className="mb-4">{t('nac.unofficial')}</p>
      {canQuery && (
        <div className="mb-6">
          <Button primary busy={querying} onClick={() => void query()}>
            {t(querying ? 'nac.querying' : 'nac.query')}
          </Button>
          {problem && (
            <p role="alert" className="mt-3 border-l-8 border-red-800 bg-red-50 p-3">
              {t(`nac.problem.${problem}`)}
            </p>
          )}
        </div>
      )}
      <ul>
        {nac.people.map((person) => (
          <li key={person.person_id} className="mb-6 border border-slate-300 p-4">
            <h2 className="mb-2 text-lg font-bold">
              {personLabel({ people }, person.person_id, t)}
            </h2>
            {person.waiting_for.length > 0 && (
              <p>
                {t('nac.waitingFor', {
                  what: person.waiting_for.map((w) => t(`nac.verify.${w}`)).join(', '),
                })}
              </p>
            )}
            {!person.queried_on && person.waiting_for.length === 0 && <p>{t('nac.notQueried')}</p>}
            {person.queried_on && (
              <p>{t('nac.queriedOn', { date: longDate(person.queried_on, i18n.language) })}</p>
            )}
            {person.matches.length === 0 && person.queried_on && <p>{t('nac.noMatches')}</p>}
            {person.matches.length > 0 && (
              <ul className="mt-3">
                {person.matches.map((match) => (
                  <Match
                    key={match.match_id}
                    applicationId={application.application_id}
                    personId={person.person_id}
                    match={match}
                    language={i18n.language}
                    refresh={refresh}
                  />
                ))}
              </ul>
            )}
          </li>
        ))}
      </ul>
    </>
  );
}

function Application({ id }: { id: string }) {
  const { t } = useTranslation();
  const applicationQuery = usePrivateQuery(['application', id], (token) =>
    getSnapApplication(id, token),
  );
  const nacQuery = usePrivateQuery(['nac', id], (token) => getNac(id, token));
  return (
    <Loaded
      query={applicationQuery}
      loading={t('nac.loading')}
      problem={(status) => t(status === 404 || status === 422 ? 'nac.notFound' : 'nac.error')}
    >
      {(application) => (
        <Loaded query={nacQuery} loading={t('nac.loading')} problem={() => t('nac.error')}>
          {(nac) => (
            <NacView application={application} nac={nac} refresh={() => void nacQuery.refetch()} />
          )}
        </Loaded>
      )}
    </Loaded>
  );
}

export function NacPage() {
  const { t } = useTranslation();
  const { applicationId = '' } = useParams();
  return (
    <Page title={t('nac.title')}>
      <Guard
        signedOut={t('nac.signedOut')}
        permission="evidence:record"
        noPermission={t('nac.noPermission')}
      >
        {() => (
          <>
            <p className="mb-4">
              <Link to={`/snap/applications/${applicationId}`} className="underline">
                {t('nac.back')}
              </Link>
            </p>
            <Application id={applicationId} />
          </>
        )}
      </Guard>
    </Page>
  );
}
