import { useMemo, useRef } from 'react';
import { useTranslation } from 'react-i18next';

import { Button } from '../components/Button';
import { DemoTag } from '../components/Demo';
import type { Source, TraceFigure, TraceInput, TraceStep } from '../lib/determinations';
import { longDate, money, monthOf } from '../lib/format';
import { ENGLISH_NOTES, explain, parseName, type Status, type Step } from './explain';
import { slug, type Words } from './useWords';

const LOOK: Record<Status, { icon: string; color: string }> = {
  pass: { icon: '✓', color: 'text-green-800' },
  fail: { icon: '✗', color: 'text-red-800' },
  unknown: { icon: '?', color: 'text-amber-800' },
  pending_verification: { icon: '…', color: 'text-amber-800' },
  established: { icon: '=', color: 'text-slate-700' },
  beside: { icon: '–', color: 'text-slate-700' },
  left_out: { icon: '–', color: 'text-slate-700' },
  counted: { icon: '–', color: 'text-slate-700' },
};

/** Our words for something the API names or, if there are none yet, its own name in English. */
function ApiText({ name, english, month }: { name: string; english: string; month?: string }) {
  const { t, i18n } = useTranslation();
  return i18n.exists(name) ? t(name, { month }) : <span lang="en">{english}</span>;
}

/** In a new tab, because leaving the page signs the user out. */
function Law({ source, url }: Source) {
  return (
    <a href={url} target="_blank" rel="noreferrer" lang="en" className="underline">
      {source}
    </a>
  );
}

function Values({ values, about, words }: { values: TraceInput[]; about: string | null } & Props) {
  return (
    <ul className="list-disc pl-6">
      {values.map((v) => {
        const { name, person } = parseName(v.name);
        return (
          <li key={v.name}>
            {person && person !== about && `${words.person(person)}: `}
            {words.field(name)}:{' '}
            {ENGLISH_NOTES.includes(name) ? (
              <span lang="en">{words.value(v.value, name)}</span>
            ) : (
              words.value(v.value, name)
            )}
            {words.standing(v)}
          </li>
        );
      })}
    </ul>
  );
}

const isDraft = (figure: TraceFigure) => figure.provenance === 'llm-draft';

function Figure({ figure, words }: { figure: TraceFigure } & Props) {
  const { value, unit } = figure;
  const amount = unit.startsWith('usd') ? money : String;
  return (
    <li>
      {isDraft(figure) && <DemoTag />}
      <ApiText name={`explain.figures.${slug(figure.parameter_id)}`} english={figure.description} />
      {typeof value === 'string' && unit !== 'text' && `: ${amount(value)}`} (
      {words.t('explain.since', { date: longDate(figure.start, words.language) })}).{' '}
      <Law {...figure.citation} />
    </li>
  );
}

interface Props {
  words: Words;
}

function StepItem({
  step,
  about,
  depth,
  words,
}: { step: Step; about: string | null; depth: number } & Props) {
  const { t } = words;
  const { icon, color } = LOOK[step.status];
  const heading = (
    <>
      <span className={`font-semibold ${color}`}>
        <span aria-hidden="true">{icon} </span>
        {t(`explain.status.${step.status}`)}:
      </span>{' '}
      {step.person && step.person !== about && `${words.person(step.person)}: `}
      <ApiText
        name={`explain.steps.${slug(step.label)}`}
        english={step.label}
        month={step.month ? monthOf(step.month, words.language) : undefined}
      />
      {step.detail && ` (${words.detail(step.detail)})`}
      {step.deciding && !step.steps.length && (
        <strong>. {t(step.status === 'fail' ? 'explain.decided' : 'explain.open')}</strong>
      )}
    </>
  );
  const body = (
    <div className="text-sm">
      {step.values.length > 0 && <Values values={step.values} about={step.person} words={words} />}
      {step.reason && (
        <p>
          {t('explain.reasonCode')} {step.reason}
        </p>
      )}
    </div>
  );
  const edge = step.deciding ? 'border-l-4 border-rigov-navy-700' : 'border-l border-slate-400';

  if (!step.rule && !step.steps.length)
    return (
      <li className={`mb-1 pl-2 ${edge}`}>
        {heading}
        {body}
      </li>
    );
  return (
    <li className={`mb-1 pl-2 ${edge}`}>
      <details open={depth < 2 || step.deciding}>
        <summary className="cursor-pointer">{heading}</summary>
        {body}
        {step.rule && (
          <div className="text-sm">
            <p>
              {t('explain.rule')} <Law {...step.rule.citation} />
            </p>
            {step.figures.length > 0 && (
              <details>
                <summary className="cursor-pointer">
                  {step.figures.some(isDraft) && <DemoTag />}
                  {t('explain.figuresUsed', { n: step.figures.length })}
                </summary>
                <ul className="list-disc pl-6">
                  {step.figures.map((f) => (
                    <Figure key={f.parameter_id} figure={f} words={words} />
                  ))}
                </ul>
              </details>
            )}
          </div>
        )}
        {step.steps.length > 0 && (
          <ul className="mt-1">
            {step.steps.map((s, n) => (
              <StepItem key={n} step={s} about={step.person} depth={depth + 1} words={words} />
            ))}
          </ul>
        )}
      </details>
    </li>
  );
}

/**
 * The trace as nested lists that open and close. Lists and buttons rather than an ARIA tree, so it
 * works with the ordinary keys of every screen reader.
 */
export function Explanation({ trace, words }: { trace: TraceStep } & Props) {
  const { t } = words;
  const tree = useRef<HTMLUListElement>(null);
  const step = useMemo(() => explain(trace), [trace]);
  const setAll = (open: boolean) =>
    tree.current?.querySelectorAll('details').forEach((d) => {
      d.open = open;
    });
  return (
    <section aria-labelledby="explanation" className="mt-8 border-t border-slate-300 pt-4">
      <h2 id="explanation" className="mb-2 text-xl font-bold">
        {t('explain.title')}
      </h2>
      <p className="mb-2">{t('explain.intro')}</p>
      {step.deciding && <p className="mb-2">{t('explain.marked')}</p>}
      <div className="mb-4 flex flex-wrap gap-4">
        <Button onClick={() => setAll(true)}>{t('explain.openAll')}</Button>
        <Button onClick={() => setAll(false)}>{t('explain.closeAll')}</Button>
      </div>
      <ul ref={tree}>
        <StepItem step={step} about={null} depth={0} words={words} />
      </ul>
    </section>
  );
}
