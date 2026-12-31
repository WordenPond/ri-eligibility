import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Link, useParams } from 'react-router-dom';

import { Guard } from '../auth/Guard';
import { useAuth } from '../auth/useAuth';
import { usePrivateQuery } from '../auth/usePrivateQuery';
import { Button } from '../components/Button';
import { DemoTag } from '../components/Demo';
import { Loaded } from '../components/Loaded';
import { Page } from '../components/Page';
import { Deliveries } from '../determination/Deliveries';
import { SUPPORTED_LANGUAGES } from '../i18n';
import { ApiError } from '../lib/api';
import {
  getExpirationDeliveries,
  getExpirationNotice,
  getMissedInterviewDeliveries,
  getMigrantReminder,
  getMigrantReminderDeliveries,
  getMissedInterviewNotice,
  getNotice,
  getNoticeDeliveries,
  recordExpirationGiven,
  recordMigrantReminderGiven,
  recordMissedInterviewGiven,
  recordNoticeGiven,
  type DeliveryMethod,
  type Notice,
  type NoticeCopy,
  type NoticeDelivery,
} from '../lib/determinations';
import {
  getHearingNotice,
  getHearingNoticeDeliveries,
  recordHearingNoticeGiven,
  type HearingNoticeKind,
} from '../lib/hearings';
import { SelectField } from '../components/fields';
import { longDate, todayInRhodeIsland } from '../lib/format';

export function NoticeText({ notice }: { notice: Notice }) {
  return (
    <article lang={notice.language} className="border border-slate-400 p-4">
      <div className="mb-4 border-l-8 border-amber-700 bg-amber-50 p-4 font-semibold">
        {notice.disclaimers.map((text) => (
          <p key={text}>{text}</p>
        ))}
      </div>
      <p>{longDate(notice.dated, notice.language)}</p>
      <p className="mb-4">{notice.addressee}</p>
      <h2 className="mb-4 text-xl font-bold">
        {notice.demo && <DemoTag language={notice.language} />}
        {notice.title}
      </h2>
      {notice.sections.map((section) => (
        <section key={section.id} className="mb-4">
          <h3 className="mb-1 text-lg font-semibold">{section.heading}</h3>
          {section.passages.map(({ text, items, lines }) => (
            <div key={text} className="mb-2">
              <p>{text}</p>
              {items.length > 0 && (
                <ul className="list-disc pl-6">
                  {items.map((item) => (
                    <li key={item}>{item}</li>
                  ))}
                </ul>
              )}
              {lines.length > 0 && (
                <dl className="grid max-w-xl grid-cols-[1fr_auto] gap-x-6 pl-6">
                  {lines.map(({ label, value }) => (
                    <div key={label} className="contents">
                      <dt>{label}</dt>
                      <dd className="text-right">{value}</dd>
                    </div>
                  ))}
                </dl>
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
    </article>
  );
}

/** Where a notice comes from and goes: a decision's own, or the notice that a SNAP household's
 * certification period ends (#45), which is the application's. */
interface NoticeSource {
  key: string;
  back: { to: string; label: string };
  /** `copyFor`: the authorized representative whose copy it is (#42); none for the household's. */
  notice: (language: string, token: string, copyFor?: string) => Promise<Notice>;
  deliveries: (token: string) => Promise<NoticeDelivery[]>;
  record: (
    body: { language: string; method: DeliveryMethod; given_on: string; representative?: string },
    token: string,
  ) => Promise<unknown>;
  /** What a 422 on recording means: too late for a decision's notice, outside the window for
   * the notice of expiration. */
  refused: string;
}

/** Why a notice could not be recorded as given: the key of the words that say so. */
function problemOf(error: unknown, refused: string): string {
  if (!(error instanceof ApiError)) return 'error';
  if (error.status === 401) return 'signedOut';
  if (error.status === 403) return 'forbidden';
  if (error.status === 422) return refused;
  if (error.status !== 409) return 'error';
  const type = error.issues[0]?.type;
  return type === 'decided_again' || type === 'already_being_decided' ? type : 'noNotice';
}

/** Records that the notice on screen was given, in the language being read, and how. */
function RecordGiven({
  source,
  language,
  copyFor,
  onRecorded,
}: {
  source: NoticeSource;
  language: string;
  copyFor: string;
  onRecorded: () => void;
}) {
  const { t, i18n } = useTranslation();
  const { user } = useAuth();
  const today = todayInRhodeIsland();
  const [method, setMethod] = useState<DeliveryMethod>('in_person');
  // The day it was handed over or mailed, which can be before the day it is typed in: a change
  // takes effect counted from it (42 CFR 431.211; 7 CFR 273.13(a)).
  const [givenOn, setGivenOn] = useState(today);
  const [saving, setSaving] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [recorded, setRecorded] = useState<string | null>(null);

  async function record() {
    setRecorded(null);
    if (!givenOn || givenOn > today) {
      setProblem('givenOn');
      return;
    }
    setSaving(true);
    setProblem(null);
    try {
      const whom = copyFor ? { representative: copyFor } : {};
      await source.record(
        { language, method, given_on: givenOn, ...whom },
        user?.access_token as string,
      );
      setRecorded(givenOn);
      onRecorded();
    } catch (error) {
      setProblem(problemOf(error, source.refused));
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="mt-4">
      <div className="flex flex-wrap items-end gap-3">
        <label className="flex flex-col gap-1">
          <span className="font-semibold">{t('notice.given.methodLabel')}</span>
          <select
            className="rounded border border-slate-500 bg-white px-2 py-1"
            value={method}
            onChange={(e) => setMethod(e.target.value as DeliveryMethod)}
          >
            <option value="in_person">{t('notice.given.method.in_person')}</option>
            <option value="by_mail">{t('notice.given.method.by_mail')}</option>
          </select>
        </label>
        <label className="flex flex-col gap-1">
          <span className="font-semibold">{t('notice.given.onLabel')}</span>
          <input
            type="date"
            className="rounded border border-slate-500 bg-white px-2 py-1"
            value={givenOn}
            max={today}
            required
            aria-invalid={problem === 'givenOn' || undefined}
            onChange={(e) => setGivenOn(e.target.value)}
          />
        </label>
        <Button primary busy={saving} onClick={() => void record()}>
          {t(copyFor ? 'notice.copies.record' : 'notice.given.record')}
        </Button>
      </div>
      {recorded && (
        <p role="status" className="mt-4">
          {t('notice.given.recorded', { date: longDate(recorded, i18n.language) })}
        </p>
      )}
      {problem && (
        <p role="alert" className="mt-4 border-l-8 border-red-800 bg-red-50 p-4">
          {t(`notice.given.problem.${problem}`)}
        </p>
      )}
    </div>
  );
}

/** Whose notice is on screen: the household's own, or the copy for one of the authorized
 * representatives who get one (#42). A change waits for every one of them. */
function Copies({
  copies,
  copyFor,
  onChange,
  deliveries,
  waits,
}: {
  copies: NoticeCopy[];
  copyFor: string;
  onChange: (representative: string) => void;
  deliveries: NoticeDelivery[];
  waits: boolean;
}) {
  const { t } = useTranslation();
  if (copies.length === 0) return null;
  const named = (c: NoticeCopy) => [c.name, c.organization].filter(Boolean).join(', ');
  const given = new Set(deliveries.map((d) => d.representative ?? ''));
  const owed = copies.filter((c) => !given.has(c.representative));
  return (
    <div className="mb-4">
      <p className="mb-2">{t('notice.copies.intro', { count: copies.length })}</p>
      <SelectField
        id="notice-copy-for"
        label={t('notice.copies.label')}
        value={copyFor}
        onChange={onChange}
        blank={t('notice.copies.household')}
        required={false}
        options={copies.map((c) => ({ value: c.representative, label: named(c) }))}
      />
      {waits && owed.length > 0 && (
        <p className="border-l-8 border-amber-700 bg-amber-50 p-4">
          {t('notice.copies.owed', { names: owed.map(named).join('; ') })}
        </p>
      )}
    </div>
  );
}

function ReadNotice({ source, canRecord }: { source: NoticeSource; canRecord: boolean }) {
  const { t, i18n } = useTranslation();
  const [language, setLanguage] = useState(i18n.language);
  const [copyFor, setCopyFor] = useState('');
  const notice = usePrivateQuery(['notice', source.key, language, copyFor], (token) =>
    source.notice(language, token, copyFor || undefined),
  );
  const deliveries = usePrivateQuery(['noticeGiven', source.key], (token) =>
    source.deliveries(token),
  );
  const problem = (status: number, type?: string) => {
    if (status === 409) return t([`notice.problem.${type}`, 'notice.problem.other']);
    return t(status === 404 || status === 422 ? 'result.notFound' : 'notice.error');
  };
  return (
    <>
      <p className="mb-4">
        <Link to={source.back.to} className="underline">
          {source.back.label}
        </Link>
      </p>
      <label className="mb-4 flex flex-wrap items-center gap-2">
        {t('notice.language')}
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
      <Loaded query={notice} loading={t('notice.loading')} problem={problem}>
        {(loaded) => (
          <>
            <Copies
              copies={loaded.copies ?? []}
              copyFor={copyFor}
              onChange={setCopyFor}
              deliveries={deliveries.data ?? []}
              waits={loaded.waits}
            />
            <NoticeText notice={loaded} />
            {loaded.waits && deliveries.data?.length === 0 && (
              <p className="mt-4 border-l-8 border-amber-700 bg-amber-50 p-4">
                {t(`notice.waits.${loaded.kind}`, {
                  date: longDate(loaded.effective_on as string, i18n.language),
                })}
              </p>
            )}
            {canRecord && (
              <RecordGiven
                source={source}
                language={loaded.language}
                copyFor={copyFor}
                onRecorded={() => void deliveries.refetch()}
              />
            )}
          </>
        )}
      </Loaded>
      <section className="mt-6">
        <h3 className="mb-2 text-lg font-semibold">{t('notice.given.title')}</h3>
        <Loaded
          query={deliveries}
          loading={t('notice.given.loading')}
          problem={() => t('notice.given.loadError')}
        >
          {(list) => <Deliveries deliveries={list} copies={notice.data?.copies ?? []} />}
        </Loaded>
      </section>
    </>
  );
}

function NoticeFrom({ title, source }: { title: string; source: NoticeSource }) {
  const { t } = useTranslation();
  return (
    <Page title={title}>
      <Guard
        signedOut={t('result.signedOut')}
        permission="determination:read"
        noPermission={t('result.noPermission')}
      >
        {(me) => (
          <ReadNotice source={source} canRecord={me.permissions.includes('notice:record')} />
        )}
      </Guard>
    </Page>
  );
}

/** The notice of a decision. */
export function NoticePage() {
  const { t } = useTranslation();
  const { determinationId: id = '' } = useParams();
  const source: NoticeSource = {
    key: `determination-${id}`,
    back: { to: `/determinations/${id}`, label: t('notice.back') },
    notice: (language, token, copyFor) => getNotice(id, language, token, copyFor),
    deliveries: (token) => getNoticeDeliveries(id, token),
    record: (body, token) => recordNoticeGiven(id, body, token),
    refused: 'tooLate',
  };
  return <NoticeFrom title={t('notice.title')} source={source} />;
}

/** The notice that a SNAP household's certification period ends (#45; 7 CFR 273.14(b)(1)). */
export function ExpirationNoticePage() {
  const { t } = useTranslation();
  const { applicationId: id = '' } = useParams();
  const source: NoticeSource = {
    key: `expiration-${id}`,
    back: { to: `/snap/applications/${id}`, label: t('notice.expiration.back') },
    notice: (language, token) => getExpirationNotice(id, language, token),
    deliveries: (token) => getExpirationDeliveries(id, token),
    record: (body, token) => recordExpirationGiven(id, body, token),
    refused: 'outsideWindow',
  };
  return <NoticeFrom title={t('notice.expiration.title')} source={source} />;
}

/** The notice of missed interview (#45; 7 CFR 273.2(e)(3), 273.14(b)(3)(iii)). */
export function MissedInterviewNoticePage() {
  const { t } = useTranslation();
  const { applicationId: id = '' } = useParams();
  const source: NoticeSource = {
    key: `missed-interview-${id}`,
    back: { to: `/snap/applications/${id}`, label: t('notice.missedInterview.back') },
    notice: (language, token) => getMissedInterviewNotice(id, language, token),
    deliveries: (token) => getMissedInterviewDeliveries(id, token),
    record: (body, token) => recordMissedInterviewGiven(id, body, token),
    refused: 'beforeMissed',
  };
  return <NoticeFrom title={t('notice.missedInterview.title')} source={source} />;
}

/** The reminder letter of a migrant or seasonal farmworker household (#45; RICR 1.13.1(A)(1)(e)). */
export function MigrantReminderPage() {
  const { t } = useTranslation();
  const { applicationId: id = '' } = useParams();
  const source: NoticeSource = {
    key: `migrant-reminder-${id}`,
    back: { to: `/snap/applications/${id}`, label: t('notice.migrantReminder.back') },
    notice: (language, token) => getMigrantReminder(id, language, token),
    deliveries: (token) => getMigrantReminderDeliveries(id, token),
    record: (body, token) => recordMigrantReminderGiven(id, body, token),
    refused: 'outsideReminderMonth',
  };
  return <NoticeFrom title={t('notice.migrantReminder.title')} source={source} />;
}

/** The notice of the day set for a fair hearing, or of how it ended (#47). */
export function HearingNoticePage({ kind }: { kind: HearingNoticeKind }) {
  const { t } = useTranslation();
  const { hearingId: id = '' } = useParams();
  const source: NoticeSource = {
    key: `hearing-${kind}-${id}`,
    back: { to: `/hearings/${id}`, label: t('hearing.notices.back') },
    notice: (language, token, copyFor) => getHearingNotice(id, kind, language, token, copyFor),
    deliveries: (token) => getHearingNoticeDeliveries(id, kind, token),
    record: (body, token) => recordHearingNoticeGiven(id, { kind, ...body }, token),
    refused: 'error',
  };
  return <NoticeFrom title={t(`hearing.notices.${kind}.page`)} source={source} />;
}
