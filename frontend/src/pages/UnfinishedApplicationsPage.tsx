/** Applications saved to finish later (#42): docs/architecture/application-drafts.md. Staff see
 * everyone's; an assister sees those they saved (#20), and one whose link a colleague gave them
 * (`/apply/unfinished/:key`), which they may finish or throw away. */
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useNavigate, useParams } from 'react-router-dom';

import { Guard } from '../auth/Guard';
import { useAuth } from '../auth/useAuth';
import { usePrivateQuery } from '../auth/usePrivateQuery';
import { Button } from '../components/Button';
import { Loaded } from '../components/Loaded';
import { Page } from '../components/Page';
import { ApiError } from '../lib/api';
import {
  discardDraft,
  listDrafts,
  openDraft,
  type DraftForm,
  type DraftSummary,
  type OpenedDraft,
} from '../lib/applicationDrafts';
import { longDate, moment } from '../lib/format';
import { useIntakeOf } from '../intake/useIntake';

const FORM_PATH: Record<DraftForm, string> = { one: '/apply', snap: '/snap/apply' };

/** What is said after an action, as a key under `unfinished.done`. */
type Done = 'discarded' | 'gone' | 'unreadable' | 'failed' | 'copied';
/** A row waiting for a yes: opening over unsaved answers, or throwing it away. */
type Asking = { key: string; what: 'replace' | 'discard' };

function useNamesOf() {
  const { t } = useTranslation();
  return (draft: DraftSummary) =>
    draft.names
      .map((n) => [n.given_name, n.family_name].filter(Boolean).join(' '))
      .filter(Boolean)
      .join(', ') || t('unfinished.noName');
}

function Row({
  draft,
  asking,
  onAsk,
  onDone,
}: {
  draft: DraftSummary;
  asking: Asking['what'] | null;
  onAsk: (what: Asking['what'] | null) => void;
  onDone: (done: Done) => void;
}) {
  const { t, i18n } = useTranslation();
  const { user } = useAuth();
  const navigate = useNavigate();
  const names = useNamesOf()(draft);
  const intake = useIntakeOf(draft.form);
  const [busy, setBusy] = useState(false);
  const token = user?.access_token ?? '';
  const holding = intake.draft.submission_key === draft.submission_key;

  const failed = (error: unknown) => {
    const status = error instanceof ApiError ? error.status : 0;
    onDone(status === 410 || status === 404 ? 'gone' : 'failed');
  };

  async function finish(sure = false) {
    if (holding) return navigate(FORM_PATH[draft.form]);
    // Opening this one would replace answers typed in that form and not saved.
    if (intake.dirty && !sure) return onAsk('replace');
    setBusy(true);
    try {
      const opened = await openDraft(draft.submission_key, token);
      if (intake.resume(opened)) return navigate(FORM_PATH[draft.form]);
      onDone('unreadable');
    } catch (error) {
      failed(error);
    }
    setBusy(false);
  }

  async function copy() {
    const link = `${window.location.origin}/apply/unfinished/${draft.submission_key}`;
    try {
      await navigator.clipboard.writeText(link);
      onDone('copied');
    } catch {
      onDone('failed');
    }
  }

  async function discard() {
    setBusy(true);
    try {
      await discardDraft(draft.submission_key, token);
      if (holding) intake.reset();
      onDone('discarded');
    } catch (error) {
      failed(error);
    }
    setBusy(false);
  }

  const when = moment(draft.saved_at, i18n.language);
  return (
    <tr className="border-b border-slate-200 align-top">
      <th scope="row" className="py-2 pr-4 text-left font-normal">
        {names}
      </th>
      <td className="py-2 pr-4">{t(`unfinished.forms.${draft.form}`)}</td>
      <td className="py-2 pr-4">
        {draft.application_date
          ? longDate(draft.application_date, i18n.language)
          : t('unfinished.noDate')}
      </td>
      <td className="py-2 pr-4">
        {t(draft.saved_by_you ? 'unfinished.savedByYou' : 'unfinished.savedByOther', { when })}
      </td>
      <td className="py-2">
        {asking ? (
          <div role="group" aria-label={names}>
            <p className="mb-2">
              {t(`unfinished.ask.${asking}`, { form: t(`unfinished.forms.${draft.form}`) })}
            </p>
            <div className="flex flex-wrap gap-2">
              <Button
                primary
                busy={busy}
                onClick={() => void (asking === 'discard' ? discard() : finish(true))}
              >
                {t(`unfinished.yes.${asking}`)}
              </Button>
              <Button busy={busy} onClick={() => onAsk(null)}>
                {t(`unfinished.no.${asking}`)}
              </Button>
            </div>
          </div>
        ) : (
          <div className="flex flex-wrap gap-2">
            <Button primary busy={busy} onClick={() => void finish()}>
              {t('unfinished.finish')}
            </Button>
            <Button busy={busy} onClick={() => onAsk('discard')}>
              {t('unfinished.discard')}
            </Button>
            <Button busy={busy} onClick={() => void copy()}>
              {t('unfinished.copy')}
            </Button>
          </div>
        )}
      </td>
    </tr>
  );
}

/** The one a colleague handed over by its link: what the list shows of it, without the content. */
function useHanded(key: string | undefined) {
  return usePrivateQuery(['application-draft', key ?? ''], async (token) => {
    if (!key) return null;
    try {
      const opened: Partial<OpenedDraft> = await openDraft(key, token);
      delete opened.content; // what was typed stays in the form, never in this cache
      return opened as DraftSummary;
    } catch (error) {
      if (error instanceof ApiError && (error.status === 404 || error.status === 410)) return null;
      throw error;
    }
  });
}

function List() {
  const { t } = useTranslation();
  const { key } = useParams();
  const query = usePrivateQuery(['application-drafts'], listDrafts);
  const handed = useHanded(key);
  const gone = key !== undefined && handed.isSuccess && handed.data === null;
  const [asking, setAsking] = useState<Asking | null>(null);
  const [done, setDone] = useState<Done | null>(null);

  return (
    <>
      <p role="status" className="mb-4">
        {done ? t(`unfinished.done.${done}`) : gone && t('unfinished.done.gone')}
      </p>
      <Loaded query={query} loading={t('unfinished.loading')} problem={() => t('unfinished.error')}>
        {({ drafts: listed }) => {
          const extra = handed.data;
          const drafts =
            extra && !listed.some((d) => d.submission_key === extra.submission_key)
              ? [extra, ...listed]
              : listed;
          return drafts.length === 0 ? (
            <p>{t('unfinished.none')}</p>
          ) : (
            <table className="w-full border-collapse text-left">
              <thead>
                <tr className="border-b border-slate-400">
                  {(['people', 'form', 'date', 'saved', 'actions'] as const).map((h) => (
                    <th key={h} scope="col" className="py-2 pr-4">
                      {t(`unfinished.headings.${h}`)}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {drafts.map((draft) => (
                  <Row
                    key={draft.submission_key}
                    draft={draft}
                    asking={asking?.key === draft.submission_key ? asking.what : null}
                    onAsk={(what) => setAsking(what && { key: draft.submission_key, what })}
                    onDone={(result) => {
                      setAsking(null);
                      setDone(result);
                      if (result === 'unreadable' || result === 'copied') return;
                      void query.refetch();
                      if (key) void handed.refetch();
                    }}
                  />
                ))}
              </tbody>
            </table>
          );
        }}
      </Loaded>
    </>
  );
}

export function UnfinishedApplicationsPage() {
  const { t } = useTranslation();
  return (
    <Page title={t('unfinished.title')}>
      <Guard
        signedOut={t('unfinished.signedOut')}
        permission="person:write"
        noPermission={t('intake.noPermission')}
      >
        {() => (
          <>
            <p className="mb-4">{t('unfinished.intro')}</p>
            <List />
          </>
        )}
      </Guard>
    </Page>
  );
}
