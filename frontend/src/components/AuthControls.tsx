import { useTranslation } from 'react-i18next';
import { Link } from 'react-router-dom';

import { useAuth } from '../auth/useAuth';

export function AuthControls() {
  const { t } = useTranslation();
  const { status, user, signIn, signOut } = useAuth();
  if (status === 'loading') return null;
  if (status === 'signedOut') {
    return (
      <button
        type="button"
        className="rounded border border-current px-3 py-1 text-sm"
        onClick={() => signIn()}
      >
        {t('auth.signIn')}
      </button>
    );
  }
  return (
    <div className="flex items-center gap-3 text-sm">
      <Link to="/account" className="underline">
        {t('auth.signedInAs', { name: user?.profile.preferred_username ?? t('account.none') })}
      </Link>
      <button
        type="button"
        className="rounded border border-current px-3 py-1"
        onClick={() => signOut()}
      >
        {t('auth.signOut')}
      </button>
    </div>
  );
}

const NOTICES = {
  idle: 'auth.idleSignedOut',
  failed: 'auth.failed',
  secondFactor: 'auth.secondFactor',
} as const;

export function AuthNotice() {
  const { t } = useTranslation();
  const { notice } = useAuth();
  if (!notice) return null;
  return (
    <p role="status" className="mb-4 rounded border border-amber-600 bg-amber-50 p-3">
      {t(NOTICES[notice])}
    </p>
  );
}
