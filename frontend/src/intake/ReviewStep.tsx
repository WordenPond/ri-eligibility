import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import { longDate, money, monthOf } from '../lib/format';
import { POWERS } from '../lib/representatives';
import { applies, asksSnap, groupingsOf, groupsOf, isPregnant, parseMoney, stepsOf } from './draft';
import type { Answers, Step } from './draft';
import { careQuestions, costsOf, costWords, transfersOf } from './care';
import { asksBusiness } from './request';
import { groupSentence, personLabel, relationshipSentence } from './labels';
import { chosen } from './question';
import { householdQuestions, personQuestions, UNKNOWN, type Question } from './questions';
import { CheckField, TextField } from '../components/fields';
import { SIGNATURE_ATTESTED, SIGNATURE_NAME } from './errors';
import { SignedFields } from '../case/SignedFields';
import { useIntake, useOnline } from './useIntake';
import { useSigner } from './useSigner';
import { fitsUse } from '../lib/snapApplications';

export function ReviewStep({ onChange }: { onChange: (step: Step) => void }) {
  const { t, i18n } = useTranslation();
  const { draft, ages } = useIntake();
  const online = useOnline();
  const name = (ref: string) => personLabel(draft, ref, t);
  const amount = (text: string) => money(parseMoney(text) as string);
  const date = (iso: string) => longDate(iso, i18n.language);

  const steps = stepsOf(draft);
  const section = (step: Step, body: ReactNode) =>
    steps.includes(step) && (
      <section aria-labelledby={`review-${step}`} className="mb-6 border-t border-slate-300 pt-4">
        <div className="mb-2 flex items-baseline justify-between gap-4">
          <h3 id={`review-${step}`} className="text-lg font-semibold">
            {t(`intake.steps.${step}`)}
          </h3>
          <button type="button" className="underline" onClick={() => onChange(step)}>
            {t('intake.review.change', { section: t(`intake.steps.${step}`) })}
          </button>
        </div>
        {body}
      </section>
    );
  const list = (items: { key: string; text: string }[], none: string) =>
    items.length ? (
      <ul className="list-disc pl-6">
        {items.map((i) => (
          <li key={i.key}>{i.text}</li>
        ))}
      </ul>
    ) : (
      <p>{none}</p>
    );

  const answer = ({ name: field, kind, words, empty }: Question, answers: Answers) => {
    const given = (answers[field] ?? '').trim();
    if (!given && empty) return t(empty);
    if (!given || given === UNKNOWN) return t('intake.review.open');
    if (kind === 'yesNo') return t(`intake.${given}`);
    if (kind === 'choice') return t(`${words}.${given}`);
    if (kind === 'many')
      return chosen(given)
        .map((v) => t(`${words}.${v}`))
        .join('; ');
    if (kind === 'person') return name(given);
    if (kind === 'date' || kind === 'dueDate') return date(given);
    if (kind === 'money') return amount(given);
    if (kind === 'month') return monthOf(given, i18n.language);
    if (kind === 'ssn') return t('apply.review.numberGiven'); // never shown again
    return kind === 'state' ? given.toUpperCase() : given;
  };
  // An address without an apartment is complete: that isn't something nobody knows. Nor is a
  // voluntary question nobody answered.
  const shown = (questions: Question[], answers: Answers) =>
    questions.filter((q) => (q.name !== 'line2' && !q.voluntary) || answers[q.name]?.trim());
  const answered = (questions: Question[], answers: Answers = {}) => (
    <dl>
      {shown(questions, answers).map((q) => (
        <div key={q.name} className="mb-1">
          <dt className="inline">{t(q.label)}</dt>{' '}
          <dd className="inline font-semibold">{answer(q, answers)}</dd>
        </div>
      ))}
    </dl>
  );

  return (
    <>
      {section(
        'people',
        <>
          <p>
            {online
              ? t('applyOnline.review.date')
              : t('intake.review.applicationDate', { date: date(draft.application_date) })}
          </p>
          <p className="mb-2">{t('intake.review.applicant', { name: name(draft.applicant) })}</p>
          {list(
            draft.people.map((p) => ({
              key: p.id,
              text: t('intake.review.person', {
                name: name(p.id),
                date: date(p.birth_date),
                status: t(`intake.citizenship.${p.citizenship_status}`),
                disability: t(`intake.review.disabled.${p.disabled}`),
              }),
            })),
            '',
          )}
        </>,
      )}
      {section(
        'programs',
        <>
          <p>
            {t('apply.programs.snap')} <strong>{t(`intake.${draft.programs.snap || 'no'}`)}</strong>
          </p>
          {list(
            draft.people.map(({ id }) => {
              const kinds = draft.programs.people[id] ?? [];
              const asked = kinds.map((kind) => t(`apply.kinds.${kind}`)).join('; ');
              const line = t('apply.review.asksFor', {
                name: name(id),
                programs: asked || t('apply.review.noMedicaid'),
              });
              return {
                key: id,
                text: isPregnant(draft, id) ? `${line} ${t('apply.review.pregnant')}` : line,
              };
            }),
            '',
          )}
        </>,
      )}
      {section(
        'relationships',
        list(
          draft.relationships.map((r) => ({ key: r.id, text: relationshipSentence(draft, r, t) })),
          t('intake.none.relationships'),
        ),
      )}
      {section(
        'living',
        list(
          groupingsOf(draft).flatMap((g) =>
            groupsOf(draft, g).map((group) => ({
              key: `${g}-${group.join()}`,
              text: groupSentence(draft, g, group, t),
            })),
          ),
          '',
        ),
      )}
      {section(
        'income',
        list(
          draft.income.map((r) => ({
            key: r.id,
            text: [
              t(`intake.review.${r.frequency === 'hourly' ? 'hourlyIncome' : 'income'}`, {
                person: name(r.person),
                type:
                  r.type === 'foster_care'
                    ? t('intake.review.fosterCare', { person: name(r.for_person) })
                    : t(`intake.incomeTypes.${r.type}`),
                amount: amount(r.amount),
                frequency: t(`intake.frequencies.${r.frequency}`),
                hours: r.hours_per_week.trim(),
              }),
              ...(asksBusiness(r) && r.business_expenses.trim()
                ? [t('apply.review.business', { amount: amount(r.business_expenses) })]
                : []),
            ].join('. '),
          })),
          t('intake.none.income'),
        ),
      )}
      {section(
        'expenses',
        list(
          draft.expenses.map((r) => ({
            key: r.id,
            text: t('intake.review.expense', {
              person: name(r.paid_by),
              type: t(`intake.expenseTypes.${r.type}`),
              amount: amount(r.amount),
              frequency: t(`intake.frequencies.${r.frequency}`),
            }),
          })),
          t('intake.none.expenses'),
        ),
      )}
      {section(
        'resources',
        list(
          draft.resources.map((r) => ({
            key: r.id,
            text: [
              t('intake.review.resource', {
                person: [r.owner, r.owner2].filter(Boolean).map(name).join(', '),
                type: t(`intake.resourceTypes.${r.type}`),
                value: amount(r.value),
              }),
              ...(r.owed.trim() ? [t('apply.review.owed', { amount: amount(r.owed) })] : []),
              ...(asksSnap(draft) && r.use && fitsUse(r.type, r.use)
                ? [t(`record.uses.${r.use}`)]
                : []),
              ...(asksSnap(draft) && r.licensed && r.type === 'vehicle'
                ? [t(`intake.resources.licensed.${r.licensed}`)]
                : []),
            ].join('. '),
          })),
          t('intake.none.resources'),
        ),
      )}
      {section(
        'care',
        draft.people
          .filter(({ id }) => applies(draft, id, 'ltss'))
          .map(({ id }) => (
            <div key={id} className="mb-3">
              <h4 className="font-semibold underline">{name(id)}</h4>
              {answered(careQuestions(draft, id), draft.care[id])}
            </div>
          )),
      )}
      {section(
        'transfers',
        list(
          draft.people
            .flatMap(({ id }) => transfersOf(draft, id))
            .map((r) => ({
              key: r.id,
              text: [
                t('apply.care.review.transfer', {
                  person: name(r.by),
                  date: date(r.transferred_on),
                  value: amount(r.equity_value),
                }),
                ...(['received', 'returned'] as const)
                  .filter((n) => r[n].trim())
                  .map((n) => t(`apply.care.review.${n}`, { amount: amount(r[n]) })),
                ...(r.exemption ? [t(`ltss.apply.transfers.exemptions.${r.exemption}`)] : []),
              ].join('. '),
            })),
          t('intake.none.transfers'),
        ),
      )}
      {section(
        'costs',
        list(
          draft.people
            .flatMap(({ id }) => costsOf(draft, id))
            .map((r) => ({
              key: r.id,
              text: t('apply.care.review.cost', {
                person: name(r.person),
                type: t(costWords(r.type)),
                amount: amount(r.amount),
              }),
            })),
          t('intake.none.costs'),
        ),
      )}
      {section('household', answered(householdQuestions(draft, ages), draft.household))}
      {section(
        'about',
        draft.people.map(({ id }) => (
          <div key={id} className="mb-3">
            <h4 className="font-semibold underline">{name(id)}</h4>
            {answered(personQuestions(draft, id, ages), draft.about[id])}
          </div>
        )),
      )}
      {section(
        'representatives',
        list(
          draft.representatives.map((r) => ({
            key: r.id,
            text: [
              t('apply.review.representative', {
                person: name(r.person),
                name: [r.name.trim(), r.organization.trim()].filter(Boolean).join(', '),
                program: t(`intake.representativePrograms.${r.program}`),
                basis: t(`intake.representativeBases.${r.basis}`),
                date: date(r.signed_on),
              }),
              ...(r.program
                ? POWERS[r.program]
                    .filter((power) => r[power])
                    .map((power) => t(`intake.fields.representatives.${power}`))
                : []),
            ].join('. '),
          })),
          t('intake.none.representatives'),
        ),
      )}
      {online ? (
        <Sign />
      ) : (
        <>
          <WhoSigned />
          <p className="mb-4">{t('intake.review.beforeSubmit')}</p>
        </>
      )}
    </>
  );
}

/** Who signed what a worker is entering, if anyone has yet (signed-forms.md). */
function WhoSigned() {
  const { t } = useTranslation();
  const { draft, setDraft } = useIntake();
  const applicant = draft.people.find((p) => p.id === draft.applicant);
  const named = [...new Set(draft.representatives.map((r) => r.name.trim()))];
  return (
    <section aria-labelledby="signed-heading" className="mb-6 border-t border-slate-300 pt-4">
      <h3 id="signed-heading" className="mb-2 text-lg font-semibold">
        {t('signedForms.whoTitle')}
      </h3>
      <p className="mb-4">{t('signedForms.whoIntro')}</p>
      <SignedFields
        said={draft.signed}
        onChange={(signed) => setDraft({ ...draft, signed })}
        snap={asksSnap(draft)}
        names={{
          applicant: `${applicant?.given_name ?? ''} ${applicant?.family_name ?? ''}`.trim(),
          ...(named.length === 1 && { representative: named[0] }),
        }}
      />
    </section>
  );
}

/** The applicant, or their representative, signs what they file online: they agree to the
 * attestation and type their name
 * (7 CFR 273.2(c)(1); 42 CFR 435.907(f)). The words agreed to are the version the API records. */
function Sign() {
  const { t } = useTranslation();
  const { signing, setSigning } = useIntake();
  const forSomeone = useSigner().signer === 'representative';
  const words = forSomeone ? 'applyOnline.sign.representative' : 'applyOnline.sign';
  return (
    <section aria-labelledby="sign-heading" className="mb-6 border-t border-slate-300 pt-4">
      <h3 id="sign-heading" className="mb-2 text-lg font-semibold">
        {t(`${words}.title`)}
      </h3>
      <p className="mb-2">{t(`${words}.attestation`)}</p>
      <p className="mb-4">{t('applyOnline.sign.notADecision')}</p>
      <CheckField
        id={SIGNATURE_ATTESTED}
        label={t('applyOnline.sign.agree')}
        checked={signing.attested}
        onChange={(attested) => setSigning({ ...signing, attested })}
      />
      <TextField
        id={SIGNATURE_NAME}
        label={t('applyOnline.sign.name')}
        hint={t(`${words}.nameHint`)}
        value={signing.name}
        maxLength={200}
        onChange={(name) => setSigning({ ...signing, name })}
      />
    </section>
  );
}
