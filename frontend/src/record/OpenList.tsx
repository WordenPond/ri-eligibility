/** What a decision still waits for, in the API's order, with where each answer is recorded. */
import { Link } from 'react-router-dom';

import { Button } from '../components/Button';
import { DemoTag } from '../components/Demo';
import { onRecord, parseName } from '../determination/explain';
import type { Words } from '../determination/useWords';
import type { Determination, OpenFact } from '../lib/determinations';
import { moment } from '../lib/format';
import type { AnswerWith, SnapRecord } from '../lib/snapAnswers';
import { factsFor, itemId, OPEN_LISTS } from './items';
import { correctionOf, progressOf, takeBackOf } from './records';
import type { Task } from './task';
import type { RecordWords } from './useRecordWords';

/** Proof of a resource goes with its answers: value, what is owed and owners. Others have an action. */
const labelFor = ({ request }: AnswerWith, needed: boolean) =>
  needed ? 'record' : request === 'resources' ? 'answerAndProve' : 'answer';

function Item({
  fact,
  id,
  needed,
  determination,
  records,
  words,
  recordWords,
  onOpen,
}: {
  fact: OpenFact;
  id: string;
  needed: boolean;
  determination: Determination;
  records: SnapRecord[];
  words: Words;
  recordWords: RecordWords;
  onOpen: (task: Task, opener: string) => void;
}) {
  const { t } = words;
  const name = words.fact(fact.fact);
  const known = onRecord(determination.trace, fact);
  const progress = progressOf(fact, needed, records);
  const record = records.find((r) => r.record_id === fact.fact_id);
  // What could be done when it was decided, as far as the record still allows it.
  const actions = fact.record_actions.filter((a) => a !== 'answer' && record?.actions.includes(a));
  const takeBack = needed ? null : takeBackOf(fact, records);
  const waits = takeBack && recordWords.label(takeBack.request, takeBack.name);
  const correction = record && correctionOf(record);
  const about = <span className="sr-only">: {name}</span>;
  return (
    <li id={id} tabIndex={-1} className="mb-3 rounded border border-slate-300 p-3">
      <p>
        {name}
        {known && ` (${words.value(known.value, parseName(known.name).name)})`}
      </p>
      {progress && <p className="font-semibold">{t(`record.progress.${progress}`)}</p>}
      {takeBack && <p>{t('record.canTakeBack', { question: waits })}</p>}
      {fact.not_recordable_yet ? (
        <p>{t('record.notYetPossible')}</p>
      ) : (
        <div className="mt-2 flex flex-wrap gap-2">
          {actions.map((action) => (
            <Button
              key={action}
              id={`${id}-${action}`}
              onClick={() =>
                onOpen({ action, recordId: fact.fact_id as string } as Task, `${id}-${action}`)
              }
            >
              {t(`record.actions.${action}`)}
              {about}
            </Button>
          ))}
          {fact.answer_with.map((to, i) => (
            <Button
              key={to.request}
              id={`${id}-${to.request}`}
              onClick={() =>
                onOpen({ to, facts: factsFor(to, determination) }, `${id}-${to.request}`)
              }
            >
              {i === 0
                ? t(`record.actions.${labelFor(to, needed)}`)
                : t('record.actions.instead', { title: recordWords.title(to.request) })}
              {about}
            </Button>
          ))}
          {takeBack && correction && (
            <Button
              id={`${id}-take-back`}
              onClick={() =>
                onOpen(
                  { to: correction, facts: takeBack.facts, takeBack: takeBack.name },
                  `${id}-take-back`,
                )
              }
            >
              {t('record.actions.take-back', { question: waits })}
            </Button>
          )}
        </div>
      )}
    </li>
  );
}

export function OpenList({
  determination,
  records,
  words,
  recordWords,
  onOpen,
}: {
  determination: Determination;
  records: SnapRecord[];
  words: Words;
  recordWords: RecordWords;
  onOpen: (task: Task, opener: string) => void;
}) {
  const { t } = words;
  const { outcome, demo, facts_needed, facts_to_verify } = determination;
  const lists = OPEN_LISTS.map((key) => ({
    key,
    facts: key === 'needed' ? facts_needed : facts_to_verify,
    title: t(`result.${key}.title`),
  })).filter(({ facts }) => facts.length > 0);
  return (
    <section className="mb-8">
      <h2 className="mb-2 text-xl font-bold">{t('record.open.title')}</h2>
      <p className="mb-2">
        {demo && <DemoTag />}
        {t('record.open.of', {
          date: moment(determination.created_at, words.language),
          outcome: t(`result.outcome.${outcome}.title`),
        })}{' '}
        <Link to={`/determinations/${determination.determination_id}`} className="underline">
          {t('record.open.see')}
        </Link>
      </p>
      <p className="mb-4">{t(lists.length > 0 ? 'record.open.text' : 'record.open.none')}</p>
      {lists.map(({ key, facts, title }) => (
        <div key={key} className="mb-4">
          <h3 className="mb-2 text-lg font-semibold">{title}</h3>
          {key === 'verify' && <p className="mb-2">{t('record.helpWithProof')}</p>}
          {[...new Set(facts.map((f) => f.person))].map((person) => (
            <div key={person} className="mb-2">
              <h4 className="mb-1 font-semibold">
                {person ? words.person(person) : t('result.wholeHousehold')}
              </h4>
              <ul>
                {facts.map(
                  (fact, i) =>
                    fact.person === person && (
                      <Item
                        key={i}
                        id={itemId(key, i)}
                        fact={fact}
                        needed={key === 'needed'}
                        determination={determination}
                        records={records}
                        words={words}
                        recordWords={recordWords}
                        onOpen={onOpen}
                      />
                    ),
                )}
              </ul>
            </div>
          ))}
        </div>
      ))}
    </section>
  );
}
