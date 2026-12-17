import { useTranslation } from 'react-i18next';
import { Link } from 'react-router-dom';

/** To a person's case view, from wherever they are listed. */
export function CaseLink({ personId, name }: { personId: string; name: string }) {
  const { t } = useTranslation();
  return (
    <>
      {' '}
      <Link to={`/people/${personId}`} className="underline">
        {t('person.link', { name })}
      </Link>
    </>
  );
}
