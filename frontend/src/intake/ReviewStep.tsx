import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import { longDate, money } from '../lib/format';
import { GROUPINGS, groupsOf, parseMoney, type Step } from './draft';
import { groupSentence, personLabel, relationshipSentence } from './labels';
import { useIntake } from './useIntake';

export function ReviewStep({ onChange }: { onChange: (step: Step) => void }) {
  const { t, i18n } = useTranslation();
  const { draft } = useIntake();
  const name = (ref: string) => personLabel(draft, ref, t);
  const amount = (text: string) => money(parseMoney(text) as string);
  const date = (iso: string) => longDate(iso, i18n.language);

  const section = (step: Step, body: ReactNode) => (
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

  return (
    <>
      {section(
        'people',
        <>
          <p>{t('intake.review.applicationDate', { date: date(draft.application_date) })}</p>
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
        'relationships',
        list(
          draft.relationships.map((r) => ({ key: r.id, text: relationshipSentence(draft, r, t) })),
          t('intake.none.relationships'),
        ),
      )}
      {section(
        'living',
        list(
          GROUPINGS.flatMap((g) =>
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
            text: t(`intake.review.${r.frequency === 'hourly' ? 'hourlyIncome' : 'income'}`, {
              person: name(r.person),
              type: t(`intake.incomeTypes.${r.type}`),
              amount: amount(r.amount),
              frequency: t(`intake.frequencies.${r.frequency}`),
              hours: r.hours_per_week.trim(),
            }),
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
            text: t('intake.review.resource', {
              person: name(r.owner),
              type: t(`intake.resourceTypes.${r.type}`),
              value: amount(r.value),
            }),
          })),
          t('intake.none.resources'),
        ),
      )}
      <p className="mb-4">{t('intake.review.beforeSubmit')}</p>
    </>
  );
}
