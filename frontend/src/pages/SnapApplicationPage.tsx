import { useEffect, useRef } from 'react';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router-dom';

import { Guard } from '../auth/Guard';
import { Button } from '../components/Button';
import { Page } from '../components/Page';
import { IntakeForm } from '../intake/IntakeForm';
import { useIntake } from '../intake/useIntake';

function Submitted({
  applicationId,
  mayDecide,
  onReset,
}: {
  applicationId: string;
  mayDecide: boolean;
  onReset: () => void;
}) {
  const { t } = useTranslation();
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => heading.current?.focus(), []);
  return (
    <>
      <h2 ref={heading} tabIndex={-1} className="mb-4 text-xl font-bold">
        {t('intake.submitted.title')}
      </h2>
      <p className="mb-4">
        {t('intake.submitted.number')} <strong>{applicationId}</strong>
      </p>
      <p className="mb-4">{t('intake.submitted.next')}</p>
      {mayDecide && (
        <p className="mb-4">
          <Link to={`/snap/applications/${applicationId}`} className="underline">
            {t('intake.submitted.decide')}
          </Link>
        </p>
      )}
      <Button onClick={onReset}>{t('intake.submitted.another')}</Button>
    </>
  );
}

export function SnapApplicationPage() {
  const { t } = useTranslation();
  const { filed, reset } = useIntake();
  const applicationId = filed?.[0]?.applicationId;
  return (
    <Page title={t('intake.title')}>
      <Guard
        signedOut={t('intake.signedOut')}
        permission="person:write"
        noPermission={t('intake.noPermission')}
      >
        {(me) =>
          applicationId ? (
            <Submitted
              applicationId={applicationId}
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
