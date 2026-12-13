/** DEMO MODE, where draft policy figures may be used: docs/architecture/demo-mode.md. */
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';

import { getHealth } from '../lib/api';

/** Goes before a figure that nobody has reviewed, and before whatever was worked out with one. */
export function DemoTag({ language }: { language?: string }) {
  const { t } = useTranslation();
  return (
    <>
      <strong className="rounded bg-purple-900 px-2 py-0.5 text-sm font-bold whitespace-nowrap text-white">
        {t('demo.label', { lng: language })}
      </strong>{' '}
    </>
  );
}

/** On every page of a system in DEMO MODE, also before anyone signs in. */
export function DemoBanner() {
  const { t } = useTranslation();
  const health = useQuery({ queryKey: ['health'], queryFn: getHealth, retry: false });
  if (!health.data?.demo_mode) return null;
  return (
    <aside aria-label={t('demo.label')} className="bg-purple-900 text-white">
      <p className="mx-auto max-w-5xl px-4 py-2">
        <strong>{t('demo.label')}.</strong> {t('demo.banner')}
      </p>
    </aside>
  );
}
