import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { useLocation } from 'react-router-dom';

import { Button } from '../components/Button';
import type { Me } from '../lib/api';
import { useAuth } from './useAuth';
import { useMe } from './useMe';

/**
 * Shows a page to a signed-in user who holds its permission, and tells anyone else why they can't
 * see it. The API checks the permission again on every request.
 */
export function Guard({
  signedOut,
  permission,
  noPermission,
  children,
}: {
  signedOut: string;
  permission?: string;
  noPermission?: string;
  children: (me: Me) => ReactNode;
}) {
  const { t } = useTranslation();
  const { pathname } = useLocation();
  const { status, signIn } = useAuth();
  const me = useMe();

  if (status === 'loading' || (status === 'signedIn' && me.isPending))
    return <p role="status">{t('account.loading')}</p>;
  if (status === 'signedOut')
    return (
      <>
        <p className="mb-4">{signedOut}</p>
        <Button primary onClick={() => signIn(pathname)}>
          {t('auth.signIn')}
        </Button>
      </>
    );
  if (!me.data) return <p role="alert">{t('account.error')}</p>;
  if (permission && !me.data.permissions.includes(permission))
    return <p role="alert">{noPermission}</p>;
  return children(me.data);
}
