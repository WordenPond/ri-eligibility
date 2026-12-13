import { useTranslation } from 'react-i18next';

import { Guard } from '../auth/Guard';
import { Page } from '../components/Page';

export function AccountPage() {
  const { t } = useTranslation();
  return (
    <Page title={t('account.title')}>
      <Guard signedOut={t('account.signedOut')}>
        {(me) => (
          <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-2">
            <dt className="font-semibold">{t('account.username')}</dt>
            <dd>{me.username ?? t('account.none')}</dd>
            <dt className="font-semibold">{t('account.roles')}</dt>
            <dd>
              <ul>
                {me.roles.map((r) => (
                  <li key={r}>{t(`roles.${r}`, { defaultValue: r })}</li>
                ))}
              </ul>
            </dd>
            <dt className="font-semibold">{t('account.purposes')}</dt>
            <dd>
              <ul>
                {me.purposes.map((p) => (
                  <li key={p}>{t(`purposes.${p}`, { defaultValue: p })}</li>
                ))}
              </ul>
            </dd>
          </dl>
        )}
      </Guard>
    </Page>
  );
}
