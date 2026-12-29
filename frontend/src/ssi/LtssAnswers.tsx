/**
 * What a worker records about an applicant's long-term care after filing (#42):
 * docs/architecture/ltss-application.md#answers-after-filing. What the State's assessment found,
 * and whatever the applicant couldn't say when they applied. Only what is filled in is recorded.
 * Recording decides nothing; the worker decides again. Shown to staff who record evidence only.
 */
import { useQueryClient } from '@tanstack/react-query';
import { useState, type FormEvent } from 'react';
import { useTranslation } from 'react-i18next';

import { useAuth } from '../auth/useAuth';
import { usePrivateQuery } from '../auth/usePrivateQuery';
import { Button } from '../components/Button';
import { SelectField, TextField, YesNoField } from '../components/fields';
import { FieldErrors } from '../components/fieldErrors';
import { Loaded } from '../components/Loaded';
import { problemOf } from '../determination/problem';
import { longDate, money } from '../lib/format';
import {
  answerLtss,
  assessedBy,
  CARE_SETTINGS,
  FIGURES_PROOFS,
  getLtssAnswers,
  LEVELS_OF_CARE,
  TRANSFER_EXEMPTIONS,
  type FiguresProof,
  type LtssAnswers as Answers,
  type LtssAnswersRequest,
} from '../lib/ssiApplications';
import {
  caredFor,
  emptyDraft,
  moneyError,
  newTransfer,
  shareErrors,
  shareRequest,
  transferErrors,
  transfersRequest,
  type FormError,
  type LtssDraft,
  type PartA,
  type SsiDraft,
  type TransferDraft,
  type YesNo,
} from './draft';
import { Share, TransferFields } from './LtssSections';
import { Rows } from './parts';

const answersKey = (id: string) => ['ltss-answers', id];
/** An exemption chosen is one of the list, or this: the one on record doesn't hold. */
const NO_EXEMPTION = 'none';

type Name = (id: string) => string;

/** Focus goes to a field that was just added, once it is there. */
const focus = (id: string) => setTimeout(() => document.getElementById(id)?.focus());

interface Said {
  draft: SsiDraft;
  gave: YesNo;
  exemptions: Record<string, string>;
  proof: string;
}

/** The staff form's own state for an LTSS application holds the answers while they are typed. */
function blank(answers: Answers): Said {
  const draft = emptyDraft('ltss');
  return {
    draft: {
      ...draft,
      has_spouse: answers.spouse ? 'yes' : 'no',
      spouse_applying: answers.spouse === 'applying' ? 'yes' : 'no',
    },
    gave: '',
    exemptions: {},
    proof: '',
  };
}

/** With the setting that will be on record: the patient share's questions depend on it. */
const withSetting = ({ draft }: Said, answers: Answers): SsiDraft => ({
  ...draft,
  ltss: { ...draft.ltss, setting: draft.ltss.setting || answers.setting },
});

/** The answers given, or null if none were. */
function toRequest(said: Said, answers: Answers): LtssAnswersRequest | null {
  const { ltss: care, applicant } = said.draft;
  const other = answers.people.find((p) => p.person_id !== answers.applicant);
  const mine = answers.people.find((p) => p.person_id === answers.applicant);
  const ref = (who: string) => (who === 'applicant' ? mine?.ref : other?.ref) as string;
  const share = care.share === 'yes' && shareRequest(withSetting(said, answers));
  const exemptions = Object.entries(said.exemptions).filter(([, reason]) => reason);
  const body = {
    ...(care.setting && { setting: care.setting }),
    ...(care.level && {
      level_of_care: {
        level: care.level,
        assessed_by: assessedBy(care.level),
        assessed_on: care.assessed_on || null,
      },
    }),
    ...(applicant.part_a && { part_a: applicant.part_a }),
    ...(applicant.part_b && { part_b: applicant.part_b === 'yes' }),
    ...(care.medical_expenses.trim() && {
      medical_expenses: care.medical_expenses.trim().replace(/[$,\s]/g, ''),
    }),
    ...(said.gave && {
      transfers:
        said.gave === 'yes'
          ? transfersRequest(care.transfers).map((t) => ({ ...t, by: ref(t.by) }))
          : [],
    }),
    ...(exemptions.length > 0 && {
      exemptions: exemptions.map(([transfer, reason]) => ({
        transfer,
        exemption: reason === NO_EXEMPTION ? null : reason,
      })),
    }),
    ...(share && {
      share: { ...share, expenses: share.expenses.map((e) => ({ ...e, person: ref(e.person) })) },
    }),
  };
  return Object.keys(body).length ? { ...body, proof: said.proof as FiguresProof } : null;
}

function errorsIn(said: Said, answers: Answers): FormError[] {
  const { ltss: care } = said.draft;
  return [
    ...moneyError('medical_expenses', care.medical_expenses, false),
    ...(said.gave === 'yes'
      ? care.transfers.length
        ? transferErrors(care.transfers, caredFor(said.draft))
        : [{ code: 'required' as const, id: 'transfers' }]
      : []),
    ...(care.share === 'yes' ? shareErrors(withSetting(said, answers)) : []),
    ...(said.proof ? [] : [{ code: 'required' as const, id: 'answers-proof' }]),
  ];
}

function OnRecord({ answers, name }: { answers: Answers; name: Name }) {
  const { t, i18n } = useTranslation();
  const open = t('msp.answers.value.open');
  const level = answers.level_of_care && t(`ltss.apply.care.levels.${answers.level_of_care}`);
  const rows: [string, string][] = [
    ['setting', t(`ltss.apply.care.settings.${answers.setting}`)],
    [
      'level',
      level
        ? `${level}. ${t(`ltss.answers.${answers.level_verified ? 'verified' : 'unverified'}`)}`
        : open,
    ],
    ['part_a', answers.part_a ? t(`msp.apply.partA.${answers.part_a}`) : open],
    [
      'part_b',
      answers.part_b === null ? open : t(`msp.answers.value.${answers.part_b ? 'yes' : 'no'}`),
    ],
    ['medical', answers.medical_expenses === null ? open : money(answers.medical_expenses)],
    [
      'transfers',
      answers.transfers === null
        ? open
        : answers.transfers
            .map((g) => {
              const said = { who: name(g.by), value: money(g.equity_value) };
              return t('ltss.answers.gift', {
                ...said,
                date: longDate(g.transferred_on, i18n.language),
              });
            })
            .join('; ') || t('ltss.answers.nothingGiven'),
    ],
    ['share', answers.share_answered ? t('ltss.answers.answered') : open],
  ];
  return (
    <dl className="mb-4">
      {rows.map(([what, value]) => (
        <div key={what} className="mb-1">
          <dt className="font-semibold">{t(`ltss.answers.onRecord.${what}`)}</dt>
          <dd>{value}</dd>
        </div>
      ))}
    </dl>
  );
}

function Form({
  applicationId,
  answers,
  name,
}: {
  applicationId: string;
  answers: Answers;
  name: Name;
}) {
  const { t, i18n } = useTranslation();
  const { user } = useAuth();
  const client = useQueryClient();
  const [said, setSaid] = useState(() => blank(answers));
  const [errors, setErrors] = useState<FormError[]>([]);
  const [saving, setSaving] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const { draft, gave, exemptions, proof } = said;
  const care = draft.ltss;
  const set = (change: Partial<Said>) => setSaid((s) => ({ ...s, ...change }));
  const setCare = (change: Partial<LtssDraft>) =>
    setSaid((s) => ({
      ...s,
      draft: { ...s.draft, ltss: { ...s.draft.ltss, ...change } },
    }));
  const setApplicant = (change: Partial<SsiDraft['applicant']>) =>
    setSaid((s) => ({
      ...s,
      draft: { ...s.draft, applicant: { ...s.draft.applicant, ...change } },
    }));
  const setTransfer = (i: number) => (next: Partial<TransferDraft>) =>
    setCare({ transfers: care.transfers.map((row, n) => (n === i ? { ...row, ...next } : row)) });

  const other = answers.people.find((p) => p.person_id !== answers.applicant)?.person_id;
  const whoOptions = caredFor(draft).map((who) => ({
    value: who,
    label: name(who === 'applicant' ? answers.applicant : (other as string)),
  }));
  const keep = { required: false, blank: t('msp.answers.keep') };
  const given = answers.transfers ?? [];

  async function submit(event: FormEvent) {
    event.preventDefault();
    const wrong = errorsIn(said, answers);
    const body = toRequest(said, answers);
    setErrors(wrong);
    setSaved(false);
    setProblem(wrong.length || !body ? 'missing' : null);
    if (wrong.length || !body) return;
    setSaving(true);
    try {
      const now = await answerLtss(applicationId, body, user?.access_token as string);
      client.setQueryData(['private', user?.profile.sub, ...answersKey(applicationId)], now);
      setSaid(blank(now));
      setSaved(true);
    } catch (error) {
      setProblem(problemOf(error));
    }
    setSaving(false);
  }

  return (
    <form onSubmit={(event) => void submit(event)} noValidate>
      <FieldErrors.Provider
        value={errors.map(({ code, id }) => ({
          id: id as string,
          text: t(`intake.errors.${code}`),
        }))}
      >
        <SelectField
          id="answers-setting"
          label={t('ltss.apply.fields.setting')}
          {...keep}
          value={care.setting}
          onChange={(v) => setCare({ setting: v as LtssDraft['setting'] })}
          options={CARE_SETTINGS.map((value) => ({
            value,
            label: t(`ltss.apply.care.settings.${value}`),
          }))}
        />
        <SelectField
          id="answers-level"
          label={t('ltss.apply.fields.level')}
          hint={t('ltss.answers.levelHint')}
          {...keep}
          value={care.level}
          onChange={(v) => setCare({ level: v as LtssDraft['level'] })}
          options={LEVELS_OF_CARE.map((value) => ({
            value,
            label: t(`ltss.apply.care.levels.${value}`),
          }))}
        />
        {care.level && (
          <TextField
            id="answers-assessed_on"
            type="date"
            label={t('ltss.apply.fields.assessed_on')}
            required={false}
            value={care.assessed_on}
            onChange={(v) => setCare({ assessed_on: v })}
          />
        )}
        <SelectField
          id="answers-part_a"
          label={t('msp.apply.fields.medicare.part_a')}
          {...keep}
          value={draft.applicant.part_a}
          onChange={(v) => setApplicant({ part_a: v as PartA })}
          options={(['premium_free', 'bought', 'none'] as const).map((value) => ({
            value,
            label: t(`msp.apply.partA.${value}`),
          }))}
        />
        <SelectField
          id="answers-part_b"
          label={t('msp.apply.fields.medicare.part_b')}
          {...keep}
          value={draft.applicant.part_b}
          onChange={(v) => setApplicant({ part_b: v as YesNo })}
          options={['yes', 'no'].map((value) => ({ value, label: t(`intake.${value}`) }))}
        />
        {answers.medical_expenses === null && (
          <TextField
            id="medical_expenses"
            label={t('ltss.apply.fields.medical_expenses')}
            hint={t('ltss.apply.medical.hint')}
            required={false}
            value={care.medical_expenses}
            onChange={(v) => setCare({ medical_expenses: v })}
            inputMode="decimal"
          />
        )}
        {given.map((g) => (
          <SelectField
            key={g.id}
            id={`exemption-${g.id}`}
            label={t('ltss.answers.exemption', {
              who: name(g.by),
              value: money(g.equity_value),
              date: longDate(g.transferred_on, i18n.language),
            })}
            hint={
              g.exemption
                ? t(`ltss.answers.${g.exemption_verified ? 'exemptionNow' : 'exemptionUnproved'}`, {
                    reason: t(`ltss.apply.transfers.exemptions.${g.exemption}`),
                  })
                : t('ltss.apply.transfers.exemptionHint')
            }
            {...keep}
            value={exemptions[g.id] ?? ''}
            onChange={(v) => set({ exemptions: { ...exemptions, [g.id]: v } })}
            options={[
              ...TRANSFER_EXEMPTIONS.map((value) => ({
                value: value as string,
                label: t(`ltss.apply.transfers.exemptions.${value}`),
              })),
              ...(g.exemption
                ? [{ value: NO_EXEMPTION, label: t('ltss.answers.noExemption') }]
                : []),
            ]}
          />
        ))}
        <SelectField
          id="transfers"
          label={t(`ltss.answers.${given.length ? 'gaveMore' : 'gave'}`)}
          {...keep}
          value={gave}
          onChange={(v) => {
            set({ gave: v as YesNo });
            if (v === 'yes' && !care.transfers.length) setCare({ transfers: [newTransfer()] });
          }}
          options={(given.length ? ['yes'] : ['yes', 'no']).map((value) => ({
            value,
            label: t(`intake.${value}`),
          }))}
        />
        {gave === 'yes' && (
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
        <div className="mt-4">
          <YesNoField
            id="share"
            label={t('ltss.apply.fields.share')}
            hint={t('ltss.answers.shareHint')}
            required={false}
            value={care.share}
            onChange={(v) => setCare({ share: v })}
          />
        </div>
        {care.share === 'yes' && (
          <Share
            draft={withSetting(said, answers)}
            whoOptions={whoOptions}
            setCare={setCare}
            focus={focus}
          />
        )}
        <SelectField
          id="answers-proof"
          label={t('msp.answers.proof.label')}
          value={proof}
          onChange={(v) => set({ proof: v })}
          options={FIGURES_PROOFS.map((v) => ({ value: v, label: t(`msp.answers.proof.${v}`) }))}
        />
      </FieldErrors.Provider>
      {problem && (
        <p role="alert" className="mb-4 border-l-8 border-red-800 bg-red-50 p-4">
          {t([
            `ltss.answers.problem.${problem}`,
            `msp.answers.problem.${problem}`,
            'msp.answers.problem.refused',
          ])}
        </p>
      )}
      {saved && (
        <p role="status" className="mb-4">
          {t('msp.answers.saved')}
        </p>
      )}
      <Button type="submit" busy={saving}>
        {t('ltss.answers.save')}
      </Button>
    </form>
  );
}

/** What a decision asks for that a worker can answer about the applicant's care. */
export function LtssAnswers({ applicationId, name }: { applicationId: string; name: Name }) {
  const { t } = useTranslation();
  const query = usePrivateQuery(answersKey(applicationId), (token) =>
    getLtssAnswers(applicationId, token),
  );
  return (
    <section className="mb-8" aria-labelledby="ltss-answers">
      <h2 id="ltss-answers" className="mb-2 text-xl font-bold">
        {t('ltss.answers.title')}
      </h2>
      <p className="mb-4">{t('ltss.answers.intro')}</p>
      <Loaded
        query={query}
        loading={t('msp.answers.loading')}
        problem={() => t('msp.answers.error')}
      >
        {(answers) => (
          <>
            <OnRecord answers={answers} name={name} />
            <Form applicationId={applicationId} answers={answers} name={name} />
          </>
        )}
      </Loaded>
    </section>
  );
}
