import { useEffect, useRef } from 'react';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router-dom';

import { Guard } from '../auth/Guard';
import { Button } from '../components/Button';
import { Page } from '../components/Page';
import { IntakeForm } from '../intake/IntakeForm';
import { FormContext, useIntake, type Filed } from '../intake/useIntake';
import { PROGRAMS } from '../lib/ssiApplications';

/** Where a program's applications are decided. MAGI Medicaid has no page for it yet (#48). */
const PATHS: Record<Filed['kind'], string | null> = {
  snap: '/snap/applications',
  magi: null,
  ead: PROGRAMS.ead.path,
  msp: PROGRAMS.msp.path,
};

function Submitted({
  filed,
  mayDecide,
  onReset,
}: {
  filed: Filed[];
  mayDecide: boolean;
  onReset: () => void;
}) {
  const { t } = useTranslation();
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => heading.current?.focus(), []);
  return (
    <>
      <h2 ref={heading} tabIndex={-1} className="mb-4 text-xl font-bold">
        {t('apply.submitted.title')}
      </h2>
      <p className="mb-4">{t('apply.submitted.next')}</p>
      <ul className="mb-6">
        {filed.map(({ kind, applicationId, waiting }) => (
          <li key={applicationId} className="mb-4 border-l-4 border-slate-300 pl-4">
            <h3 className="font-semibold">{t(`apply.kinds.${kind}`)}</h3>
            <p>
              {t('intake.submitted.number')} <strong>{applicationId}</strong>
            </p>
            {waiting.length > 0 && (
              <>
                <p className="mt-2">{t('apply.submitted.waiting')}</p>
                <ul className="list-disc pl-6">
                  {waiting.map(({ what, why }, n) => (
                    <li key={n}>
                      {t(what)}: {t(why)}
                    </li>
                  ))}
                </ul>
              </>
            )}
            {mayDecide && PATHS[kind] && (
              <p className="mt-2">
                <Link to={`${PATHS[kind]}/${applicationId}`} className="underline">
                  {t('apply.submitted.open', { program: t(`apply.kinds.${kind}`) })}
                </Link>
              </p>
            )}
            {mayDecide && !PATHS[kind] && <p className="mt-2">{t('apply.submitted.noPage')}</p>}
          </li>
        ))}
      </ul>
      <Button onClick={onReset}>{t('intake.submitted.another')}</Button>
    </>
  );
}

function Contents() {
  const { t } = useTranslation();
  const { filed, reset } = useIntake();
  return (
    <Page title={t('apply.title')}>
      <Guard
        signedOut={t('apply.signedOut')}
        permission="person:write"
        noPermission={t('intake.noPermission')}
      >
        {(me) =>
          filed ? (
            <Submitted
              filed={filed}
              mayDecide={me.permissions.includes('determination:create')}
              onReset={reset}
            />
          ) : (
            <>
              <p className="mb-2">{t('intake.unofficial')}</p>
              <p className="mb-6">{t('intake.notSaved')}</p>
              <IntakeForm />
            </>
          )
        }
      </Guard>
    </Page>
  );
}

/** One application for several programs (#42): docs/architecture/one-application.md. */
export function OneApplicationPage() {
  return (
    <FormContext.Provider value="one">
      <Contents />
    </FormContext.Provider>
  );
}
