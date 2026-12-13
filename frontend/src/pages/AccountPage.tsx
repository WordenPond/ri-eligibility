import { useTranslation } from 'react-i18next';

import { useAuth } from '../auth/useAuth';
import { useMe } from '../auth/useMe';

export function AccountPage() {
  const { t } = useTranslation();
  const { status, signIn } = useAuth();
  const me = useMe();

  let body;
  if (status === 'loading' || (status === 'signedIn' && me.isPending)) {
    body = <p role="status">{t('account.loading')}</p>;
  } else if (status === 'signedOut') {
    body = (
      <>
        <p className="mb-4">{t('account.signedOut')}</p>
        <button
          type="button"
          className="rounded bg-blue-800 px-4 py-2 text-white"
          onClick={() => signIn('/account')}
        >
          {t('auth.signIn')}
        </button>
      </>
    );
  } else if (!me.data) {
    body = <p role="alert">{t('account.error')}</p>;
  } else {
    const data = me.data;
    body = (
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-2">
        <dt className="font-semibold">{t('account.username')}</dt>
        <dd>{data.username ?? t('account.none')}</dd>
        <dt className="font-semibold">{t('account.roles')}</dt>
        <dd>
          <ul>
            {data.roles.map((r) => (
              <li key={r}>{t(`roles.${r}`, { defaultValue: r })}</li>
            ))}
          </ul>
        </dd>
        <dt className="font-semibold">{t('account.purposes')}</dt>
        <dd>
          <ul>
            {data.purposes.map((p) => (
              <li key={p}>{t(`purposes.${p}`, { defaultValue: p })}</li>
            ))}
          </ul>
        </dd>
      </dl>
    );
  }

  return (
    <section aria-labelledby="account-heading">
      <h1 id="account-heading" className="mb-4 text-2xl font-bold">
        {t('account.title')}
      </h1>
      {body}
    </section>
  );
}
