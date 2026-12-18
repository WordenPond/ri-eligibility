/** The rows of income and resources the application forms ask for, shared by the form that
 * records an application and the one that records the figures of an application filed without
 * them. Each field's id is its place in the request (`income-0-amount`). */
import { useTranslation } from 'react-i18next';

import { SelectField, TextField } from '../components/fields';
import { RESOURCE_TYPES } from '../lib/snapApplications';
import { SSI_FREQUENCIES, SSI_INCOME_TYPES } from '../lib/ssiApplications';
import type { IncomeDraft, ResourceDraft, Who } from './draft';
import type { Change } from './parts';

/** One row of income: whose, what, how much and how often. */
export function IncomeFields({
  item,
  i,
  whoOptions,
  set,
}: {
  item: IncomeDraft;
  i: number;
  whoOptions: { value: string; label: string }[];
  set: Change<IncomeDraft>;
}) {
  const { t } = useTranslation();
  const id = (name: string) => `income-${i}-${name}`;
  const label = (name: string) => t(`ssi.apply.fields.income.${name}`);
  const hourly = item.frequency === 'hourly';
  return (
    <>
      <SelectField
        id={id('person')}
        label={label('person')}
        value={item.person}
        onChange={(v) => set({ person: v as Who })}
        options={whoOptions}
      />
      <SelectField
        id={id('type')}
        label={label('type')}
        hint={t('ssi.apply.income.typeHint')}
        value={item.type}
        onChange={(v) => set({ type: v })}
        options={SSI_INCOME_TYPES.map((value) => ({
          value,
          label: t(`intake.incomeTypes.${value}`),
        }))}
      />
      <SelectField
        id={id('frequency')}
        label={label('frequency')}
        value={item.frequency}
        onChange={(v) => set({ frequency: v })}
        options={SSI_FREQUENCIES.map((value) => ({
          value,
          label: t(`intake.frequencies.${value}`),
        }))}
      />
      <TextField
        id={id('amount')}
        label={hourly ? t('intake.fields.income.hourly_rate') : label('amount')}
        hint={t(hourly ? 'intake.income.rateHint' : 'ssi.apply.income.amountHint')}
        value={item.amount}
        onChange={(v) => set({ amount: v })}
        inputMode="decimal"
      />
      {hourly && (
        <TextField
          id={id('hours_per_week')}
          label={label('hours_per_week')}
          hint={t('intake.income.hoursHint')}
          value={item.hours_per_week}
          onChange={(v) => set({ hours_per_week: v })}
          inputMode="decimal"
        />
      )}
      {item.type === 'self_employment' && (
        <TextField
          id={id('business_expenses')}
          label={label('business_expenses')}
          hint={t('ssi.apply.income.businessHint')}
          required={false}
          value={item.business_expenses}
          onChange={(v) => set({ business_expenses: v })}
          inputMode="decimal"
        />
      )}
    </>
  );
}

/** One resource: who owns it, what it is and its value after debts. */
export function ResourceFields({
  item,
  i,
  ownerOptions,
  set,
}: {
  item: ResourceDraft;
  i: number;
  ownerOptions: { value: string; label: string }[];
  set: Change<ResourceDraft>;
}) {
  const { t } = useTranslation();
  const id = (name: string) => `resources-${i}-${name}`;
  const label = (name: string) => t(`ssi.apply.fields.resources.${name}`);
  return (
    <>
      <SelectField
        id={id('owners')}
        label={label('owners')}
        value={item.owner}
        onChange={(v) => set({ owner: v as ResourceDraft['owner'] })}
        options={ownerOptions}
      />
      <SelectField
        id={id('type')}
        label={label('type')}
        value={item.type}
        onChange={(v) => set({ type: v })}
        options={RESOURCE_TYPES.map((value) => ({
          value,
          label: t(`intake.resourceTypes.${value}`),
        }))}
      />
      <TextField
        id={id('value')}
        label={label('value')}
        hint={t('ssi.apply.resources.valueHint')}
        value={item.value}
        onChange={(v) => set({ value: v })}
        inputMode="decimal"
      />
    </>
  );
}
