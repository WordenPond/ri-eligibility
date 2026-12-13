import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Link, useParams } from 'react-router-dom';

import { Guard } from '../auth/Guard';
import { usePrivateQuery } from '../auth/usePrivateQuery';
import { DemoTag } from '../components/Demo';
import { Loaded } from '../components/Loaded';
import { Page } from '../components/Page';
import { SUPPORTED_LANGUAGES } from '../i18n';
import { getNotice, type Notice } from '../lib/determinations';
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

function ReadNotice({ id }: { id: string }) {
  const { t, i18n } = useTranslation();
  const [language, setLanguage] = useState(i18n.language);
  const query = usePrivateQuery(['notice', id, language], (token) =>
    getNotice(id, language, token),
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
      <Loaded query={query} loading={t('notice.loading')} problem={problem}>
        {(notice) => <NoticeText notice={notice} />}
      </Loaded>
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
        {() => <ReadNotice id={determinationId} />}
      </Guard>
    </Page>
  );
}
