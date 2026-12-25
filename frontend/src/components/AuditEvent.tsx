import { useTranslation } from 'react-i18next';

interface What {
  action: string;
  resource_type: string;
  resource_ids: string[];
  data_classes: string[];
}

/** What an event of the audit log was: the action, on how many records of which kind (by the
 * log's own name for it), and the kinds of data in them. */
export function EventWhat({ event }: { event: What }) {
  const { t } = useTranslation();
  const classes = event.data_classes
    .map((c) => t(`supervisor.events.classes.${c}`, { defaultValue: c }))
    .join(', ');
  return (
    <>
      {t(`supervisor.events.actions.${event.action}`, { defaultValue: event.action })}{' '}
      {t('supervisor.events.on', { count: event.resource_ids.length })}{' '}
      <code>{event.resource_type}</code>
      {classes && (
        <>
          <br />
          <span className="text-sm">{t('supervisor.events.classesOf', { classes })}</span>
        </>
      )}
    </>
  );
}

/** Why: the purpose of use, and the reason given for emergency access. */
export function EventWhy({ event }: { event: { purpose: string; reason: string | null } }) {
  const { t } = useTranslation();
  return (
    <>
      {t(`purposes.${event.purpose}`, { defaultValue: event.purpose })}
      {event.reason && (
        <>
          <br />
          <span className="text-sm">{t('supervisor.events.reason', { reason: event.reason })}</span>
        </>
      )}
    </>
  );
}

export function EventOutcome({ outcome }: { outcome: string }) {
  const { t } = useTranslation();
  return <>{t(`supervisor.events.outcomes.${outcome}`, { defaultValue: outcome })}</>;
}
