/** Applying online (#20, #42): docs/architecture/apply-online.md. A signed-in applicant fills in the
 * one application for several programs themself, signs it, and files it. They may save one to
 * finish later; nobody else sees it. */
import { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router-dom';

import { Guard } from '../auth/Guard';
import { useAuth } from '../auth/useAuth';
import { usePrivateQuery } from '../auth/usePrivateQuery';
import { Button } from '../components/Button';
import { Page } from '../components/Page';
import { IntakeForm } from '../intake/IntakeForm';
import { FormContext, useIntake } from '../intake/useIntake';
import { ApiError } from '../lib/api';
import { moment } from '../lib/format';
import { asOpened, discardOwnDraft, openOwnDraft, type OwnDraft } from '../lib/onlineApplication';

export const APPLY_ONLINE_PATH = '/my-records/apply';

function Filed() {
  const { t } = useTranslation();
  const { filed, linked, reset } = useIntake();
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => heading.current?.focus(), []);
  return (
    <>
      <h2 ref={heading} tabIndex={-1} className="mb-4 text-xl font-bold">
        {t('applyOnline.filed.title')}
      </h2>
      <p className="mb-4">{t('applyOnline.filed.next')}</p>
      <ul className="mb-4 list-disc pl-6">
        {(filed ?? []).map(({ kind, applicationId }) => (
          <li key={applicationId}>
            {t('applyOnline.filed.item', {
              program: t(`apply.kinds.${kind}`),
              number: applicationId,
            })}
          </li>
        ))}
      </ul>
      {linked ? (
        <p className="mb-6">
          <Link to="/my-records" className="underline">
            {t('applyOnline.filed.follow')}
          </Link>
        </p>
      ) : (
        <p className="mb-6">{t('applyOnline.filed.notLinked')}</p>
      )}
      <Button onClick={reset}>{t('applyOnline.filed.another')}</Button>
    </>
  );
}

/** The application saved to finish later, if there is one: take it up, or throw it away. */
function Saved({ found, onGone }: { found: OwnDraft; onGone: () => void }) {
  const { t, i18n } = useTranslation();
  const { user } = useAuth();
  const { resume } = useIntake();
  const [busy, setBusy] = useState(false);
  const [said, setSaid] = useState<string | null>(null);

  function take() {
    if (!resume(asOpened(found))) setSaid('applyOnline.draft.unreadable');
  }

  async function discard() {
    setBusy(true);
    try {
      await discardOwnDraft(found.submission_key, user?.access_token ?? '');
      onGone();
    } catch (error) {
      const gone = error instanceof ApiError && [404, 410].includes(error.status);
      if (gone) onGone();
      else setSaid('applyOnline.draft.failed');
    }
    setBusy(false);
  }

  return (
    <section aria-labelledby="saved-heading" className="mb-6">
      <h2 id="saved-heading" className="mb-2 text-xl font-bold">
        {t('applyOnline.draft.title')}
      </h2>
      <p className="mb-4">
        {t('applyOnline.draft.savedAt', { when: moment(found.saved_at, i18n.language) })}
      </p>
      <div className="flex flex-wrap gap-4">
        <Button primary busy={busy} onClick={take}>
          {t('applyOnline.draft.continue')}
        </Button>
        <Button busy={busy} onClick={() => void discard()}>
          {t('applyOnline.draft.discard')}
        </Button>
      </div>
      {said && (
        <p role="alert" className="mt-4">
          {t(said)}
        </p>
      )}
    </section>
  );
}

function Start() {
  const { t } = useTranslation();
  const { dirty, saved } = useIntake();
  const found = usePrivateQuery(['my-application-draft'], openOwnDraft);
  const missing = found.error instanceof ApiError && found.error.status === 404;
  // Something typed or saved here already is what the form shows.
  const fresh = !dirty && !saved;
  if (fresh && found.isPending) return <p role="status">{t('applyOnline.draft.loading')}</p>;
  if (fresh && found.isError && !missing) return <p role="alert">{t('applyOnline.draft.error')}</p>;
  // Once thrown away, the last answer is a 404: the draft read before it is gone.
  const kept = found.isSuccess ? found.data : null;
  if (fresh && kept) return <Saved found={kept} onGone={() => void found.refetch()} />;
  return (
    <>
      <p className="mb-2">{t('applyOnline.intro')}</p>
      <p className="mb-6">{t('applyOnline.private')}</p>
      <IntakeForm />
    </>
  );
}

function Contents() {
  const { t } = useTranslation();
  const { filed } = useIntake();
  return (
    <Page title={t('applyOnline.title')}>
      <Guard
        signedOut={t('applyOnline.signedOut')}
        permission="own_application:file"
        noPermission={t('applyOnline.noPermission')}
      >
        {() => (filed ? <Filed /> : <Start />)}
      </Guard>
    </Page>
  );
}

export function ApplyOnlinePage() {
  return (
    <FormContext.Provider value="online">
      <Contents />
    </FormContext.Provider>
  );
}
