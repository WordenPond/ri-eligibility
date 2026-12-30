import { useTranslation } from 'react-i18next';

import { SelectField, TextField, YesNoField } from '../components/fields';
import { CITIZENSHIP_STATUSES } from '../lib/snapApplications';
import type { Change } from './parts';
import { isNoncitizen, isResident, PRIOR_STATUSES, type StatusDraft } from './status';

/** The questions of `status.ts`. `id` gives each field's id from its name. */
export function StatusFields({
  id,
  said,
  set,
}: {
  id: (name: string) => string;
  said: StatusDraft;
  set: Change<StatusDraft>;
}) {
  const { t } = useTranslation();
  const options = (values: readonly string[]) =>
    values.map((value) => ({ value, label: t(`intake.citizenship.${value}`) }));
  const label = (name: string) => t(`ssi.apply.fields.people.${name}`);
  return (
    <>
      <SelectField
        id={id('citizenship_status')}
        label={label('citizenship_status')}
        value={said.citizenship_status}
        onChange={(v) => set({ citizenship_status: v })}
        options={options(CITIZENSHIP_STATUSES)}
      />
      {isNoncitizen(said.citizenship_status) && (
        <>
          <TextField
            id={id('status_since')}
            type="date"
            label={label('status_since')}
            hint={t('ssi.apply.status.sinceHint')}
            required={false}
            value={said.status_since}
            onChange={(v) => set({ status_since: v })}
          />
          {isResident(said.citizenship_status) && (
            <SelectField
              id={id('prior_status')}
              label={label('prior_status')}
              hint={t('ssi.apply.status.priorHint')}
              required={false}
              value={said.prior_status}
              onChange={(v) => set({ prior_status: v })}
              options={options(PRIOR_STATUSES)}
            />
          )}
          <YesNoField
            id={id('military_connection')}
            label={label('military_connection')}
            hint={t('apply.ask.military_connectionHint')}
            value={said.military_connection}
            onChange={(v) => set({ military_connection: v })}
          />
        </>
      )}
    </>
  );
}
