import { useTranslation } from 'react-i18next';

import { SUPPORTED_LANGUAGES } from '../i18n';
import type { NoticeCopy, NoticeDelivery } from '../lib/determinations';
import { longDate } from '../lib/format';

const languageLabel = (code: string) =>
  SUPPORTED_LANGUAGES.find((l) => l.code === code)?.label ?? code;

/** When, how and in which language a household was given a notice (#130). */
export function Deliveries({
  deliveries,
  copies = [],
}: {
  deliveries: NoticeDelivery[];
  /** Who got a copy (#42), to name them; one no longer listed is a representative still. */
  copies?: NoticeCopy[];
}) {
  const { t, i18n } = useTranslation();
  if (deliveries.length === 0) return <p>{t('notice.given.none')}</p>;
  return (
    <ul className="list-disc pl-6">
      {deliveries.map((d) => (
        <li key={d.id}>
          {t('notice.given.line', {
            method: t(`notice.given.method.${d.method}`),
            date: longDate(d.given_on, i18n.language),
            language: languageLabel(d.language),
          })}
          {d.representative &&
            ` ${t('notice.copies.given', {
              name:
                copies.find((c) => c.representative === d.representative)?.name ??
                t('notice.copies.someone'),
            })}`}
        </li>
      ))}
    </ul>
  );
}
