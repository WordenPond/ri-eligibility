/** Save the application to finish later (#42): docs/architecture/application-drafts.md. Anyone who
 * enters applications can finish it, from the list of unfinished applications. What became of a
 * save is said on the form's one status line, so a screen reader announces it. */
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router-dom';

import { Button } from '../components/Button';
import { moment } from '../lib/format';
import { useIntake, useOnline } from './useIntake';

export const UNFINISHED_PATH = '/apply/unfinished';

/** The button, beside Back and Next. */
export function SaveButton() {
  const { t } = useTranslation();
  const { save, saving, submitting } = useIntake();
  return (
    <Button busy={saving || submitting} onClick={() => void save()}>
      {t('intake.saveLater.button')}
    </Button>
  );
}

/** Why the latest save failed, and what can be done about it. */
export function SaveFailureAlert() {
  const { t } = useTranslation();
  const { saving, saveFailure, save, reopen } = useIntake();
  if (!saveFailure) return null;
  return (
    <div role="alert" className="mt-4 rounded border-2 border-red-800 p-4">
      <p>{t(`intake.saveFailure.${saveFailure}`)}</p>
      {saveFailure === 'stale' && (
        <div className="mt-2 flex flex-wrap gap-4">
          <Button busy={saving} onClick={() => void save(true)}>
            {t('intake.saveLater.over')}
          </Button>
          <Button busy={saving} onClick={() => void reopen()}>
            {t('intake.saveLater.reopen')}
          </Button>
        </div>
      )}
    </div>
  );
}

/** What became of the latest save, for the form's status line. */
export function SaveNote() {
  const { t, i18n } = useTranslation();
  const { saved, saving, dirty, saveFailure } = useIntake();
  const online = useOnline();
  if (saving) return t('intake.saveLater.saving');
  if (saveFailure || !saved) return null;
  const when = moment(saved.savedAt, i18n.language);
  // An applicant's own is opened again from the page they apply on, and nobody else sees it.
  if (online) return t(dirty ? 'intake.saveLater.changed' : 'applyOnline.saved', { when });
  return (
    <>
      {t(dirty ? 'intake.saveLater.changed' : 'intake.saveLater.saved', { when })}{' '}
      <Link to={UNFINISHED_PATH} className="underline">
        {t('intake.saveLater.list')}
      </Link>
    </>
  );
}
