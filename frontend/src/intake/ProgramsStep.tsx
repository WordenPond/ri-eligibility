import { useTranslation } from 'react-i18next';

import { CheckField, YesNoField } from '../components/fields';
import { MEDICAID_KINDS, type MedicaidKind } from '../lib/oneApplication';
import { anyoneApplies, type Programs } from './draft';
import { programId, SNAP_ID } from './errors';
import { personLabel } from './labels';
import { useIntake } from './useIntake';

const toggled = <T,>(list: T[], item: T, on: boolean): T[] =>
  on ? [...list, item] : list.filter((other) => other !== item);

/** Which programs are applied for: SNAP by the household, and Medicaid by each person. What the
 * programs are is said, and none is suggested: that is the household's choice. */
export function ProgramsStep() {
  const { t } = useTranslation();
  const { draft, setDraft } = useIntake();
  const { programs } = draft;
  const set = (change: Partial<Programs>) =>
    setDraft({ ...draft, programs: { ...programs, ...change } });
  const choose = (ref: string, kind: MedicaidKind, on: boolean) =>
    set({
      people: { ...programs.people, [ref]: toggled(programs.people[ref] ?? [], kind, on) },
    });
  return (
    <>
      <YesNoField
        id={SNAP_ID}
        label={t('apply.programs.snap')}
        hint={t('apply.programs.snapHint')}
        value={programs.snap}
        onChange={(snap) => set({ snap })}
      />
      <h3 className="mb-2 text-lg font-semibold">{t('apply.programs.medicaid')}</h3>
      <dl className="mb-4">
        {MEDICAID_KINDS.map((kind) => (
          <div key={kind} className="mb-2">
            <dt className="font-semibold">{t(`apply.kinds.${kind}`)}</dt>
            <dd>{t(`apply.programs.about.${kind}`)}</dd>
          </div>
        ))}
      </dl>
      <p className="mb-4">{t('apply.programs.ltss')}</p>
      {draft.people.map(({ id }) => (
        <fieldset key={id} className="mb-4 rounded border border-slate-400 p-4">
          <legend className="px-1 text-lg font-semibold">
            {t('apply.programs.asksFor', { name: personLabel(draft, id, t) })}
          </legend>
          {MEDICAID_KINDS.map((kind) => (
            <CheckField
              key={kind}
              id={programId(id, kind)}
              label={t(`apply.kinds.${kind}`)}
              checked={(programs.people[id] ?? []).includes(kind)}
              onChange={(on) => choose(id, kind, on)}
            />
          ))}
        </fieldset>
      ))}
      {anyoneApplies(draft, 'magi') && (
        <fieldset className="mb-6 rounded border border-slate-400 p-4">
          <legend className="px-1 text-lg font-semibold">{t('apply.programs.pregnant')}</legend>
          <p className="mb-2 text-sm text-slate-700">{t('apply.programs.pregnantHint')}</p>
          {draft.people.map(({ id }) => (
            <CheckField
              key={id}
              id={programId(id, 'pregnant')}
              label={personLabel(draft, id, t)}
              checked={programs.pregnant.includes(id)}
              onChange={(on) => set({ pregnant: toggled(programs.pregnant, id, on) })}
            />
          ))}
        </fieldset>
      )}
    </>
  );
}
