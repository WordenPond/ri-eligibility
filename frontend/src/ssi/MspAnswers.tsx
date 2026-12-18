/**
 * Answers recorded on a Medicare Savings Program application after it was filed
 * (docs/architecture/msp-application.md#answers-after-filing): each person's Medicare, and the
 * income and resources of an Extra Help lead that came without them. Recording decides nothing;
 * the worker decides again. Shown to staff who record evidence only. Held in the page's memory.
 */
import { useQueryClient } from '@tanstack/react-query';
import { useState, type FormEvent } from 'react';
import { useTranslation } from 'react-i18next';

import { useAuth } from '../auth/useAuth';
import { usePrivateQuery } from '../auth/usePrivateQuery';
import { Button } from '../components/Button';
import { Loaded } from '../components/Loaded';
import { SelectField } from '../components/fields';
import { problemOf } from '../determination/problem';
import {
  answerFigures,
  answerMedicare,
  FIGURES_PROOFS,
  getMspAnswers,
  MEDICARE_PROOFS,
  type MedicareAnswersRequest,
  type MspAnswers as Answers,
  type MspPersonAnswers,
} from '../lib/ssiApplications';
import {
  incomeErrors,
  incomeRequest,
  newIncome,
  newResource,
  resourceErrors,
  resourceRequest,
  type IncomeDraft,
  type ResourceDraft,
  type Who,
} from './draft';
import { IncomeFields, ResourceFields } from './figures';
import { Rows, Section } from './parts';
import { rowWords } from './words';

const answersKey = (id: string) => ['msp-answers', id];

type Name = (id: string) => string;
type YesNoBlank = '' | 'yes' | 'no';

const shown = (value: boolean | null) => (value === null ? 'open' : value ? 'yes' : 'no');
const asBool = (answer: YesNoBlank) => (answer ? answer === 'yes' : undefined);

/** Saves through `save`, then reads the answers again; says what happened. */
function useSave(applicationId: string, onSaved?: () => void) {
  const { user } = useAuth();
  const client = useQueryClient();
  const [state, setState] = useState<{ saving: boolean; problem: string | null; saved: boolean }>({
    saving: false,
    problem: null,
    saved: false,
  });
  async function save(write: (token: string) => Promise<Answers>) {
    setState({ saving: true, problem: null, saved: false });
    try {
      const now = await write(user?.access_token as string);
      client.setQueryData(['private', user?.profile.sub, ...answersKey(applicationId)], now);
      setState({ saving: false, problem: null, saved: true });
      onSaved?.();
    } catch (error) {
      setState({ saving: false, problem: problemOf(error), saved: false });
    }
  }
  return { ...state, save };
}

function Outcome({ problem, saved }: { problem: string | null; saved: boolean }) {
  const { t } = useTranslation();
  if (problem)
    return (
      <p role="alert" className="mb-4 border-l-8 border-red-800 bg-red-50 p-4">
        {t([`msp.answers.problem.${problem}`, 'msp.answers.problem.refused'])}
      </p>
    );
  return saved ? (
    <p role="status" className="mb-4">
      {t('msp.answers.saved')}
    </p>
  ) : null;
}

function Person({
  applicationId,
  person,
  index,
  name,
}: {
  applicationId: string;
  person: MspPersonAnswers;
  index: number;
  name: Name;
}) {
  const { t } = useTranslation();
  const [partA, setPartA] = useState<'' | NonNullable<MspPersonAnswers['part_a']>>('');
  const [partB, setPartB] = useState<YesNoBlank>('');
  const [drugsOnly, setDrugsOnly] = useState<YesNoBlank>('');
  const [mayBuy, setMayBuy] = useState<YesNoBlank>('');
  const [proof, setProof] = useState('');
  const [missing, setMissing] = useState(false);
  const { saving, problem, saved, save } = useSave(applicationId);
  const id = (field: string) => `medicare-${index}-${field}`;
  const yesNo = [
    { value: 'yes', label: t('intake.yes') },
    { value: 'no', label: t('intake.no') },
  ];
  const withoutA = (partA || person.part_a) === 'none';
  const withB = partB === 'yes' || (partB === '' && person.part_b === true);

  function submit(event: FormEvent) {
    event.preventDefault();
    const body: MedicareAnswersRequest = {
      proof: proof as MedicareAnswersRequest['proof'],
      ...(partA && { part_a: partA }),
      ...(partB && { part_b: partB === 'yes' }),
      ...(withB && drugsOnly && { part_b_immunosuppressive_only: asBool(drugsOnly) }),
      ...(withoutA && mayBuy && { may_buy_part_a_after_work: asBool(mayBuy) }),
    };
    if (!proof || Object.keys(body).length === 1) {
      setMissing(true);
      return;
    }
    setMissing(false);
    void save((token) => answerMedicare(applicationId, person.person_id, body, token));
  }

  const value = (field: 'part_b' | 'part_b_immunosuppressive_only' | 'may_buy_part_a_after_work') =>
    t(`msp.answers.value.${shown(person[field])}`);
  return (
    <form onSubmit={submit} noValidate className="mb-6 border-l-4 border-slate-300 pl-4">
      <h3 className="mb-2 font-semibold">{name(person.person_id)}</h3>
      <dl className="mb-4">
        <dt className="font-semibold">{t('msp.answers.onRecord.part_a')}</dt>
        <dd className="mb-1">
          {t(person.part_a ? `msp.apply.partA.${person.part_a}` : 'msp.answers.value.open')}
        </dd>
        <dt className="font-semibold">{t('msp.answers.onRecord.part_b')}</dt>
        <dd className="mb-1">{value('part_b')}</dd>
        <dt className="font-semibold">{t('msp.answers.onRecord.part_b_immunosuppressive_only')}</dt>
        <dd className="mb-1">{value('part_b_immunosuppressive_only')}</dd>
        <dt className="font-semibold">{t('msp.answers.onRecord.may_buy_part_a_after_work')}</dt>
        <dd className="mb-1">{value('may_buy_part_a_after_work')}</dd>
      </dl>
      <SelectField
        id={id('part_a')}
        label={t('msp.apply.fields.medicare.part_a')}
        value={partA}
        onChange={(v) => setPartA(v as typeof partA)}
        required={false}
        blank={t('msp.answers.keep')}
        options={(['premium_free', 'bought', 'none'] as const).map((v) => ({
          value: v,
          label: t(`msp.apply.partA.${v}`),
        }))}
      />
      <SelectField
        id={id('part_b')}
        label={t('msp.apply.fields.medicare.part_b')}
        value={partB}
        onChange={(v) => setPartB(v as YesNoBlank)}
        required={false}
        blank={t('msp.answers.keep')}
        options={yesNo}
      />
      {withB && (
        <SelectField
          id={id('part_b_immunosuppressive_only')}
          label={t('msp.apply.fields.medicare.part_b_immunosuppressive_only')}
          value={drugsOnly}
          onChange={(v) => setDrugsOnly(v as YesNoBlank)}
          required={false}
          blank={t('msp.answers.keep')}
          options={yesNo}
        />
      )}
      {withoutA && (
        <SelectField
          id={id('may_buy_part_a_after_work')}
          label={t('msp.apply.fields.medicare.may_buy_part_a_after_work')}
          value={mayBuy}
          onChange={(v) => setMayBuy(v as YesNoBlank)}
          required={false}
          blank={t('msp.answers.keep')}
          options={yesNo}
        />
      )}
      <SelectField
        id={id('proof')}
        label={t('msp.answers.proof.label')}
        value={proof}
        onChange={setProof}
        options={MEDICARE_PROOFS.map((v) => ({ value: v, label: t(`msp.answers.proof.${v}`) }))}
      />
      {missing && (
        <p role="alert" className="mb-4 border-l-8 border-red-800 bg-red-50 p-4">
          {t('msp.answers.missing')}
        </p>
      )}
      <Outcome problem={problem} saved={saved} />
      <Button type="submit" busy={saving}>
        {t('msp.answers.save', { name: name(person.person_id) })}
      </Button>
    </form>
  );
}

function Figures({
  applicationId,
  answers,
  name,
  onSaved,
}: {
  applicationId: string;
  answers: Answers;
  name: Name;
  /** Called once they are recorded: this form then goes away. */
  onSaved: () => void;
}) {
  const { t } = useTranslation();
  const [income, setIncome] = useState<IncomeDraft[]>([]);
  const [resources, setResources] = useState<ResourceDraft[]>([]);
  const [proof, setProof] = useState('');
  const [missing, setMissing] = useState(false);
  const { saving, problem, save } = useSave(applicationId, onSaved);
  const who = answers.people.map((p) => p.ref as Who);
  const whoOptions = answers.people.map((p) => ({ value: p.ref, label: name(p.person_id) }));
  const ownerOptions = [
    ...whoOptions,
    ...(who.includes('spouse') ? [{ value: 'both', label: t('ssi.apply.resources.both') }] : []),
  ];

  function submit(event: FormEvent) {
    event.preventDefault();
    if (!proof || incomeErrors(income, who).length || resourceErrors(resources, who).length) {
      setMissing(true);
      return;
    }
    setMissing(false);
    const body = {
      income: incomeRequest(income),
      resources: resourceRequest(resources),
      proof: proof as (typeof FIGURES_PROOFS)[number],
    };
    void save((token) => answerFigures(applicationId, body, token));
  }

  const setRow =
    <T,>(rows: T[], set: (rows: T[]) => void, i: number) =>
    (change: Partial<T>) =>
      set(rows.map((row, n) => (n === i ? { ...row, ...change } : row)));
  return (
    <form onSubmit={submit} noValidate>
      <Section title={t('msp.answers.figures.title')}>
        <p className="mb-4">{t('msp.answers.figures.intro')}</p>
        <h3 className="mb-2 font-semibold">{t('ssi.apply.income.title')}</h3>
        <Rows
          section="income"
          words={rowWords('income')}
          rows={income}
          onAdd={() => setIncome([...income, newIncome()])}
          onRemove={(i) => setIncome(income.filter((_, n) => n !== i))}
        >
          {(item, i) => (
            <IncomeFields
              item={item}
              i={i}
              whoOptions={whoOptions}
              set={setRow(income, setIncome, i)}
            />
          )}
        </Rows>
        <h3 className="mt-6 mb-2 font-semibold">{t('ssi.apply.resources.title')}</h3>
        <Rows
          section="resources"
          words={rowWords('resources')}
          rows={resources}
          onAdd={() => setResources([...resources, newResource()])}
          onRemove={(i) => setResources(resources.filter((_, n) => n !== i))}
        >
          {(item, i) => (
            <ResourceFields
              item={item}
              i={i}
              ownerOptions={ownerOptions}
              set={setRow(resources, setResources, i)}
            />
          )}
        </Rows>
        <div className="mt-6">
          <SelectField
            id="figures-proof"
            label={t('msp.answers.proof.label')}
            value={proof}
            onChange={setProof}
            options={FIGURES_PROOFS.map((v) => ({ value: v, label: t(`msp.answers.proof.${v}`) }))}
          />
        </div>
        {missing && (
          <p role="alert" className="mb-4 border-l-8 border-red-800 bg-red-50 p-4">
            {t('msp.answers.figures.missing')}
          </p>
        )}
        <Outcome problem={problem} saved={false} />
        <Button type="submit" busy={saving}>
          {t('msp.answers.figures.save')}
        </Button>
      </Section>
    </form>
  );
}

/** What a decision asks for that a worker can answer, for each person on the application. */
export function MspAnswers({ applicationId, name }: { applicationId: string; name: Name }) {
  const { t } = useTranslation();
  const [figuresSaved, setFiguresSaved] = useState(false);
  const query = usePrivateQuery(answersKey(applicationId), (token) =>
    getMspAnswers(applicationId, token),
  );
  return (
    <section className="mb-8" aria-labelledby="msp-answers">
      <h2 id="msp-answers" className="mb-2 text-xl font-bold">
        {t('msp.answers.title')}
      </h2>
      <p className="mb-4">{t('msp.answers.intro')}</p>
      <Loaded
        query={query}
        loading={t('msp.answers.loading')}
        problem={() => t('msp.answers.error')}
      >
        {(answers) => (
          <>
            {figuresSaved && (
              <p role="status" className="mb-4">
                {t('msp.answers.figures.saved')}
              </p>
            )}
            {!answers.figures_reported && (
              <Figures
                applicationId={applicationId}
                answers={answers}
                name={name}
                onSaved={() => setFiguresSaved(true)}
              />
            )}
            {answers.people.map((person, index) => (
              <Person
                key={person.person_id}
                applicationId={applicationId}
                person={person}
                index={index}
                name={name}
              />
            ))}
          </>
        )}
      </Loaded>
    </section>
  );
}
