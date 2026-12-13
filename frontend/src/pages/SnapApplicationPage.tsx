import { useEffect, useRef } from 'react';
import { useTranslation } from 'react-i18next';

import { useAuth } from '../auth/useAuth';
import { useMe } from '../auth/useMe';
import { Button } from '../intake/fields';
import { IntakeForm } from '../intake/IntakeForm';
import { useIntake } from '../intake/useIntake';

function Submitted({ applicationId, onReset }: { applicationId: string; onReset: () => void }) {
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
      <Button onClick={onReset}>{t('intake.submitted.another')}</Button>
    </>
  );
}

export function SnapApplicationPage() {
  const { t } = useTranslation();
  const { status, signIn } = useAuth();
  const me = useMe();
  const { applicationId, reset } = useIntake();

  let body;
  if (status === 'loading' || (status === 'signedIn' && me.isPending)) {
    body = <p role="status">{t('account.loading')}</p>;
  } else if (status === 'signedOut') {
    body = (
      <>
        <p className="mb-4">{t('intake.signedOut')}</p>
        <Button primary onClick={() => signIn('/snap/apply')}>
          {t('auth.signIn')}
        </Button>
      </>
    );
  } else if (!me.data) {
    body = <p role="alert">{t('account.error')}</p>;
  } else if (!me.data.permissions.includes('person:write')) {
    body = <p role="alert">{t('intake.noPermission')}</p>;
  } else if (applicationId) {
    body = <Submitted applicationId={applicationId} onReset={reset} />;
  } else {
    body = (
      <>
        <p className="mb-2">{t('intake.unofficial')}</p>
        <p className="mb-6">{t('intake.notSaved')}</p>
        <IntakeForm />
      </>
    );
  }

  return (
    <section aria-labelledby="intake-heading">
      <h1 id="intake-heading" className="mb-4 text-2xl font-bold">
        {t('intake.title')}
      </h1>
      {body}
    </section>
  );
}
