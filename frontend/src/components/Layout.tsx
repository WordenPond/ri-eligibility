import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router-dom';

import { useMe } from '../auth/useMe';
import { SUPPORTED_LANGUAGES } from '../i18n';
import { AUDIT_READ } from '../lib/accessHistory';
import { AuthControls, AuthNotice } from './AuthControls';
import { DemoBanner } from './Demo';

/** Only for those who may see them: each page says why to anyone else. */
function OversightLinks() {
  const { t } = useTranslation();
  const permissions = useMe().data?.permissions ?? [];
  return (
    <>
      {permissions.includes('worker_activity:read') && (
        <Link to="/supervisor" className="underline">
          {t('nav.supervisor')}
        </Link>
      )}
      {permissions.includes('report:run') && (
        <Link to="/reports" className="underline">
          {t('nav.reports')}
        </Link>
      )}
      {permissions.includes(AUDIT_READ) && (
        <Link to="/access-history" className="underline">
          {t('nav.accessHistory')}
        </Link>
      )}
    </>
  );
}

/** Only for policy administrators, who set up the managed care plans (#51). */
function PlansLink() {
  const { t } = useTranslation();
  if (!useMe().data?.permissions.includes('policy:manage')) return null;
  return (
    <Link to="/admin/managed-care-plans" className="underline">
      {t('nav.plans')}
    </Link>
  );
}

export function Layout({ children }: { children: ReactNode }) {
  const { t, i18n } = useTranslation();
  return (
    <div className="flex min-h-screen flex-col bg-white">
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:absolute focus:left-2 focus:top-2 focus:bg-white focus:p-2"
      >
        {t('app.skipToContent')}
      </a>
      <header className="rigov-header rigov-dark text-white">
        <div className="mx-auto flex max-w-5xl flex-wrap items-center justify-between gap-4 p-4">
          <p className="font-heading text-lg font-semibold">{t('app.name')}</p>
          <nav aria-label={t('nav.label')} className="flex flex-wrap gap-4 text-sm">
            <Link to="/" className="underline">
              {t('nav.status')}
            </Link>
            <Link to="/tasks" className="underline">
              {t('nav.tasks')}
            </Link>
            <OversightLinks />
            <Link to="/apply" className="underline">
              {t('nav.applyAll')}
            </Link>
            <Link to="/snap/apply" className="underline">
              {t('nav.apply')}
            </Link>
            <Link to="/apply/unfinished" className="underline">
              {t('nav.unfinished')}
            </Link>
            <Link to="/snap/applications" className="underline">
              {t('nav.decide')}
            </Link>
            <Link to="/magi/applications" className="underline">
              {t('nav.magi')}
            </Link>
            <Link to="/msp/applications" className="underline">
              {t('nav.msp')}
            </Link>
            <Link to="/ead/applications" className="underline">
              {t('nav.ead')}
            </Link>
            <Link to="/ltss/applications" className="underline">
              {t('nav.ltss')}
            </Link>
            <Link to="/my-records" className="underline">
              {t('nav.myRecords')}
            </Link>
            <Link to="/admin/organizations" className="underline">
              {t('nav.organizations')}
            </Link>
            <PlansLink />
          </nav>
          <div className="flex flex-wrap items-center gap-4">
            <AuthControls />
            <label className="flex items-center gap-2 text-sm">
              {t('app.language')}
              <select
                className="rounded border border-white bg-white px-2 py-1 text-rigov-ink"
                value={i18n.resolvedLanguage}
                onChange={(e) => void i18n.changeLanguage(e.target.value)}
              >
                {SUPPORTED_LANGUAGES.map((l) => (
                  <option key={l.code} value={l.code} lang={l.code}>
                    {l.label}
                  </option>
                ))}
              </select>
            </label>
          </div>
        </div>
      </header>
      <DemoBanner />
      <main id="main" className="mx-auto w-full max-w-5xl flex-1 p-4">
        <AuthNotice />
        {children}
      </main>
      <footer className="rigov-dark border-t border-rigov-footer-rule bg-rigov-navy-850">
        <p className="mx-auto max-w-5xl p-4 text-sm text-rigov-footer-text">
          {t('app.disclaimer')}
        </p>
      </footer>
    </div>
  );
}
