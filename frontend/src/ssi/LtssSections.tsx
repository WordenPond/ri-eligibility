/**
 * What an application for long-term services and supports asks beyond the others
 * (docs/architecture/ltss-application.md): the applicant's Medicare and care, then their medical
 * expenses, the assets given away, the months before the application and the patient share. Each
 * field's id is its place in the request, as in the rest of the form.
 */
import { useTranslation } from 'react-i18next';

import { CheckField, RadioField, SelectField, TextField, YesNoField } from '../components/fields';
import { monthOf } from '../lib/format';
import {
  CARE_SETTINGS,
  HEALTH_INSURANCE,
  HOME_COSTS,
  LEVELS_OF_CARE,
  monthsAround,
  SPECIAL_NEEDS,
  TRANSFER_EXEMPTIONS,
} from '../lib/ssiApplications';
import {
  asksHome,
  atHome,
  newCost,
  newTransfer,
  spouseAtHome,
  type CostDraft,
  type Living,
  type LtssDraft,
  type PersonDraft,
  type SsiDraft,
  type TransferDraft,
} from './draft';
import { Rows, Section, type Change } from './parts';
import { rowWords } from './words';

type Options = { value: string; label: string }[];

/** The applicant's Part A and Part B, which may be left open, and where and how they need care. */
export function LtssBefore({
  draft,
  setApplicant,
  setCare,
}: {
  draft: SsiDraft;
  setApplicant: Change<PersonDraft>;
  setCare: Change<LtssDraft>;
}) {
  const { t } = useTranslation();
  const care = draft.ltss;
  const applicant = draft.applicant;
  const field = (name: string) => t(`ltss.apply.fields.${name}`);
  const open = t('msp.apply.openHint');
  return (
    <>
      <Section title={t('ltss.apply.medicare.title')}>
        <RadioField
          id="medicare-part_a"
          label={t('msp.apply.fields.medicare.part_a')}
          hint={open}
          required={false}
          value={applicant.part_a}
          onChange={(v) => setApplicant({ part_a: v as PersonDraft['part_a'] })}
          options={(['premium_free', 'bought', 'none'] as const).map((value) => ({
            value,
            label: t(`msp.apply.partA.${value}`),
          }))}
        />
        <YesNoField
          id="medicare-part_b"
          label={t('msp.apply.fields.medicare.part_b')}
          hint={open}
          required={false}
          value={applicant.part_b}
          onChange={(v) => setApplicant({ part_b: v })}
        />
      </Section>
      <Section title={t('ltss.apply.care.title')}>
        <RadioField
          id="setting"
          label={field('setting')}
          value={care.setting}
          onChange={(v) => setCare({ setting: v as LtssDraft['setting'] })}
          options={CARE_SETTINGS.map((value) => ({
            value,
            label: t(`ltss.apply.care.settings.${value}`),
          }))}
        />
        <YesNoField
          id="level_of_care"
          label={field('assessed')}
          hint={t('ltss.apply.care.assessedHint')}
          value={care.assessed}
          onChange={(v) => setCare({ assessed: v })}
        />
        {care.assessed === 'yes' && (
          <>
            <SelectField
              id="level_of_care-level"
              label={field('level')}
              value={care.level}
              onChange={(v) => setCare({ level: v as LtssDraft['level'] })}
              options={LEVELS_OF_CARE.map((value) => ({
                value,
                label: t(`ltss.apply.care.levels.${value}`),
              }))}
            />
            <TextField
              id="level_of_care-assessed_on"
              type="date"
              label={field('assessed_on')}
              required={false}
              value={care.assessed_on}
              onChange={(v) => setCare({ assessed_on: v })}
            />
          </>
        )}
      </Section>
    </>
  );
}

export function TransferFields({
  item,
  i,
  whoOptions,
  set,
}: {
  item: TransferDraft;
  i: number;
  whoOptions: Options;
  set: Change<TransferDraft>;
}) {
  const { t } = useTranslation();
  const id = (name: string) => `transfers-${i}-${name}`;
  const label = (name: string) => t(`ltss.apply.fields.transfers.${name}`);
  const amount = (name: 'equity_value' | 'received' | 'returned', hint?: string) => (
    <TextField
      id={id(name)}
      label={label(name)}
      hint={hint}
      required={name === 'equity_value'}
      value={item[name]}
      onChange={(v) => set({ [name]: v })}
      inputMode="decimal"
    />
  );
  return (
    <>
      <SelectField
        id={id('by')}
        label={label('by')}
        value={item.by}
        onChange={(v) => set({ by: v as TransferDraft['by'] })}
        options={whoOptions}
      />
      <TextField
        id={id('transferred_on')}
        type="date"
        label={label('transferred_on')}
        value={item.transferred_on}
        onChange={(v) => set({ transferred_on: v })}
      />
      {amount('equity_value', t('ltss.apply.transfers.valueHint'))}
      {amount('received')}
      {amount('returned')}
      <SelectField
        id={id('exemption')}
        label={label('exemption')}
        hint={t('ltss.apply.transfers.exemptionHint')}
        required={false}
        value={item.exemption}
        onChange={(v) => set({ exemption: v })}
        options={TRANSFER_EXEMPTIONS.map((value) => ({
          value,
          label: t(`ltss.apply.transfers.exemptions.${value}`),
        }))}
      />
    </>
  );
}

function CostFields({
  item,
  i,
  whoOptions,
  set,
}: {
  item: CostDraft;
  i: number;
  whoOptions: Options;
  set: Change<CostDraft>;
}) {
  const { t } = useTranslation();
  const id = (name: string) => `share-expenses-${i}-${name}`;
  const label = (name: string) => t(`ltss.apply.fields.expenses.${name}`);
  // Health insurance counts only as the applicant's own.
  const types = item.person === 'applicant' ? [...HOME_COSTS, HEALTH_INSURANCE] : HOME_COSTS;
  return (
    <>
      <SelectField
        id={id('person')}
        label={label('person')}
        value={item.person}
        onChange={(v) => set({ person: v as CostDraft['person'] })}
        options={whoOptions}
      />
      <SelectField
        id={id('type')}
        label={label('type')}
        value={item.type}
        onChange={(v) => set({ type: v })}
        options={types.map((value) => ({ value, label: t(`intake.expenseTypes.${value}`) }))}
      />
      <TextField
        id={id('amount')}
        label={label('amount')}
        value={item.amount}
        onChange={(v) => set({ amount: v })}
        inputMode="decimal"
      />
    </>
  );
}

/** The first days of the months before the month of application, latest first. */
function monthsBefore(applied: string): string[] {
  if (!/^\d{4}-\d\d-\d\d$/.test(applied)) return [];
  return monthsAround('ltss', applied, applied)
    .filter((first) => first < applied.slice(0, 8) + '01')
    .reverse();
}

export function Share({
  draft,
  whoOptions,
  setCare,
  focus,
}: {
  draft: SsiDraft;
  whoOptions: Options;
  setCare: Change<LtssDraft>;
  focus: (id: string) => void;
}) {
  const { t } = useTranslation();
  const care = draft.ltss;
  const field = (name: string) => t(`ltss.apply.fields.${name}`);
  const home = atHome(care);
  const setCost = (i: number) => (next: Partial<CostDraft>) =>
    setCare({ costs: care.costs.map((row, n) => (n === i ? { ...row, ...next } : row)) });
  return (
    <>
      <YesNoField
        id="share-ssi_1619b"
        label={field('ssi_1619b')}
        hint={t('ltss.apply.share.ssiHint')}
        value={care.ssi_1619b}
        onChange={(v) => setCare({ ssi_1619b: v })}
      />
      <YesNoField
        id="share-dependent_family"
        label={field('dependent_family')}
        hint={t('ltss.apply.share.familyHint')}
        value={care.dependent_family}
        onChange={(v) => setCare({ dependent_family: v })}
      />
      {home && (
        <RadioField
          id="share-living"
          label={field('living')}
          value={care.living}
          onChange={(v) => setCare({ living: v as Living })}
          options={(['own', 'anothers', 'assisted_living'] as const).map((value) => ({
            value,
            label: t(`ltss.apply.share.livings.${value}`),
          }))}
        />
      )}
      {home && care.living === 'assisted_living' && (
        <YesNoField
          id="share-double_room"
          label={field('double_room')}
          required={false}
          value={care.double_room}
          onChange={(v) => setCare({ double_room: v })}
        />
      )}
      {!home && care.setting && (
        <fieldset className="mb-4">
          <legend className="mb-2 font-semibold">{t('ltss.apply.share.facility')}</legend>
          <TextField
            id="share-facility-name"
            label={field('facility_name')}
            required={false}
            value={care.facility_name}
            onChange={(v) => setCare({ facility_name: v })}
            maxLength={100}
          />
          <TextField
            id="share-facility-admitted_on"
            type="date"
            label={field('admitted_on')}
            required={false}
            value={care.admitted_on}
            onChange={(v) => setCare({ admitted_on: v })}
          />
          <TextField
            id="share-facility-npi"
            label={field('facility_npi')}
            hint={t('ltss.apply.fields.facility_npiHint')}
            required={false}
            value={care.facility_npi}
            onChange={(v) => setCare({ facility_npi: v })}
            maxLength={10}
            inputMode="numeric"
          />
        </fieldset>
      )}
      <fieldset className="mb-4">
        <legend className="mb-2 font-semibold">{t('ltss.apply.share.expenses.title')}</legend>
        <p className="mb-4">{t('ltss.apply.share.expenses.intro')}</p>
        <Rows
          section="share-expenses"
          words={rowWords('expenses', 'ltss.apply.share.expenses.none')}
          rows={care.costs}
          onAdd={() => {
            setCare({ costs: [...care.costs, newCost()] });
            focus(`share-expenses-${care.costs.length}-person`);
          }}
          onRemove={(i) => {
            setCare({ costs: care.costs.filter((_, n) => n !== i) });
            focus('add-share-expenses');
          }}
        >
          {(item, i) => <CostFields item={item} i={i} whoOptions={whoOptions} set={setCost(i)} />}
        </Rows>
      </fieldset>
      {spouseAtHome(draft) && (
        <TextField
          id="share-spousal_allowance_ordered"
          label={field('spousal_allowance_ordered')}
          required={false}
          value={care.spousal_allowance_ordered}
          onChange={(v) => setCare({ spousal_allowance_ordered: v })}
          inputMode="decimal"
        />
      )}
      <fieldset className="mb-4">
        <legend className="mb-1 font-semibold">{t('ltss.apply.share.special.title')}</legend>
        <p className="mb-2 text-sm text-slate-700">{t('ltss.apply.share.special.hint')}</p>
        {SPECIAL_NEEDS.map((need) => (
          <TextField
            key={need}
            id={`share-special-${need}`}
            label={t(`ltss.apply.fields.special.${need}`)}
            required={false}
            value={care.special[need]}
            onChange={(v) => setCare({ special: { ...care.special, [need]: v } })}
            inputMode="decimal"
          />
        ))}
      </fieldset>
      {asksHome(draft) && (
        <fieldset className="mb-4">
          <legend className="mb-1 font-semibold">{t('ltss.apply.share.home.title')}</legend>
          <p className="mb-2 text-sm text-slate-700">{t('ltss.apply.share.home.hint')}</p>
          <YesNoField
            id="share-home-return_certified"
            label={field('return_certified')}
            required={false}
            value={care.return_certified}
            onChange={(v) => setCare({ return_certified: v })}
          />
          <YesNoField
            id="share-home-someone_at_home"
            label={field('someone_at_home')}
            required={false}
            value={care.someone_at_home}
            onChange={(v) => setCare({ someone_at_home: v })}
          />
        </fieldset>
      )}
    </>
  );
}

/** Medical expenses, assets given away, the months before the application and the share. */
export function LtssAfter({
  draft,
  whoOptions,
  setCare,
  focus,
}: {
  draft: SsiDraft;
  whoOptions: Options;
  setCare: Change<LtssDraft>;
  focus: (id: string) => void;
}) {
  const { t, i18n } = useTranslation();
  const care = draft.ltss;
  const field = (name: string) => t(`ltss.apply.fields.${name}`);
  const setTransfer = (i: number) => (next: Partial<TransferDraft>) =>
    setCare({ transfers: care.transfers.map((row, n) => (n === i ? { ...row, ...next } : row)) });
  return (
    <>
      <Section title={t('ltss.apply.medical.title')}>
        <TextField
          id="medical_expenses"
          label={field('medical_expenses')}
          hint={t('ltss.apply.medical.hint')}
          required={false}
          value={care.medical_expenses}
          onChange={(v) => setCare({ medical_expenses: v })}
          inputMode="decimal"
        />
      </Section>
      <Section title={t('ltss.apply.transfers.title')}>
        <p className="mb-4">{t('ltss.apply.transfers.intro')}</p>
        <CheckField
          id="transfers"
          label={t('ltss.apply.transfers.open')}
          checked={care.transfers_open}
          onChange={(transfers_open) => setCare({ transfers_open })}
        />
        {!care.transfers_open && (
          <Rows
            section="transfers"
            words={(tr) => ({
              row: (n) => tr('ltss.apply.transfers.row', { n }),
              add: tr('ltss.apply.transfers.add'),
              none: tr('ltss.apply.transfers.none'),
            })}
            rows={care.transfers}
            onAdd={() => {
              setCare({ transfers: [...care.transfers, newTransfer()] });
              focus(`transfers-${care.transfers.length}-by`);
            }}
            onRemove={(i) => {
              setCare({ transfers: care.transfers.filter((_, n) => n !== i) });
              focus('add-transfers');
            }}
          >
            {(item, i) => (
              <TransferFields item={item} i={i} whoOptions={whoOptions} set={setTransfer(i)} />
            )}
          </Rows>
        )}
      </Section>
      <Section title={t('ltss.apply.retro.title')}>
        <SelectField
          id="retroactive_from"
          label={field('retroactive_from')}
          hint={t('ltss.apply.retro.hint')}
          required={false}
          blank={t('ltss.apply.retro.none')}
          value={care.retroactive_from}
          onChange={(v) => setCare({ retroactive_from: v })}
          options={monthsBefore(draft.application_date).map((first) => ({
            value: first,
            label: monthOf(first, i18n.language),
          }))}
        />
      </Section>
      <Section title={t('ltss.apply.share.title')}>
        <YesNoField
          id="share"
          label={field('share')}
          hint={t('ltss.apply.share.hint')}
          value={care.share}
          onChange={(v) => setCare({ share: v })}
        />
        {care.share === 'yes' && (
          <Share draft={draft} whoOptions={whoOptions} setCare={setCare} focus={focus} />
        )}
      </Section>
    </>
  );
}
