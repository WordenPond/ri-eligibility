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
  getNotice,
  getNoticeDeliveries,
  recordNoticeGiven,
  type DeliveryMethod,
  type Notice,
} from '../lib/determinations';
import { longDate } from '../lib/format';

function NoticeText({ notice }: { notice: Notice }) {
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

/** Why a notice could not be recorded as given: the key of the words that say so. */
function problemOf(error: unknown): string {
  if (!(error instanceof ApiError)) return 'error';
  if (error.status === 401) return 'signedOut';
  if (error.status === 403) return 'forbidden';
  if (error.status === 422) return 'tooLate';
  if (error.status !== 409) return 'error';
  const type = error.issues[0]?.type;
  return type === 'decided_again' || type === 'already_being_decided' ? type : 'noNotice';
}

/** Records that the notice on screen was given, in the language being read, and how. */
function RecordGiven({
  id,
  language,
  onRecorded,
}: {
  id: string;
  language: string;
  onRecorded: () => void;
}) {
  const { t } = useTranslation();
  const { user } = useAuth();
  const [method, setMethod] = useState<DeliveryMethod>('in_person');
  const [saving, setSaving] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  async function record() {
    setSaving(true);
    setProblem(null);
    try {
      await recordNoticeGiven(id, { language, method }, user?.access_token as string);
      onRecorded();
    } catch (error) {
      setProblem(problemOf(error));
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
        <Button primary busy={saving} onClick={() => void record()}>
          {t('notice.given.record')}
        </Button>
      </div>
      {problem && (
        <p role="alert" className="mt-4 border-l-8 border-red-800 bg-red-50 p-4">
          {t(`notice.given.problem.${problem}`)}
        </p>
      )}
    </div>
  );
}

function ReadNotice({ id, canRecord }: { id: string; canRecord: boolean }) {
  const { t, i18n } = useTranslation();
  const [language, setLanguage] = useState(i18n.language);
  const notice = usePrivateQuery(['notice', id, language], (token) =>
    getNotice(id, language, token),
  );
  const deliveries = usePrivateQuery(['noticeGiven', id], (token) =>
    getNoticeDeliveries(id, token),
  );
  const problem = (status: number, type?: string) => {
    if (status === 409) return t([`notice.problem.${type}`, 'notice.problem.other']);
    return t(status === 404 || status === 422 ? 'result.notFound' : 'notice.error');
  };
  return (
    <>
      <p className="mb-4">
        <Link to={`/determinations/${id}`} className="underline">
          {t('notice.back')}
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
            <NoticeText notice={loaded} />
            {(loaded.kind === 'reduction' || loaded.kind === 'termination') &&
              deliveries.data?.length === 0 && (
                <p className="mt-4 border-l-8 border-amber-700 bg-amber-50 p-4">
                  {t(`notice.waits.${loaded.kind}`, {
                    date: longDate(loaded.effective_on as string, i18n.language),
                  })}
                </p>
              )}
            {canRecord && (
              <RecordGiven
                id={id}
                language={loaded.language}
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
          {(list) => <Deliveries deliveries={list} />}
        </Loaded>
      </section>
    </>
  );
}

export function NoticePage() {
  const { t } = useTranslation();
  const { determinationId = '' } = useParams();
  return (
    <Page title={t('notice.title')}>
      <Guard
        signedOut={t('result.signedOut')}
        permission="determination:read"
        noPermission={t('result.noPermission')}
      >
        {(me) => (
          <ReadNotice id={determinationId} canRecord={me.permissions.includes('notice:record')} />
        )}
      </Guard>
    </Page>
  );
}
