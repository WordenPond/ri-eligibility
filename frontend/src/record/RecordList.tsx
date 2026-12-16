/** Everything on record for an application, by person, with what can be done with each record. */
import { Button } from '../components/Button';
import { RECORD_REQUESTS, type ProofAction, type SnapRecord } from '../lib/snapAnswers';
import { isSettled, stillToAsk } from './draft';
import { RecordLines } from './RecordLines';
import { correctionOf } from './records';
import type { Task } from './task';
import type { RecordWords } from './useRecordWords';

type ItemRequest = (typeof RECORD_REQUESTS)[number];
const isItem = (kind: string): kind is ItemRequest => RECORD_REQUESTS.some((r) => r === kind);

export function RecordList({
  records,
  people,
  words,
  onOpen,
}: {
  records: SnapRecord[];
  people: string[];
  words: RecordWords;
  onOpen: (task: Task, opener: string) => void;
}) {
  const { t } = words;
  const groups = [...people, null].map((person) => ({
    person,
    own: records.filter(
      (r) => (people.includes(r.person_id ?? '') ? r.person_id : null) === person,
    ),
  }));
  return groups
    .filter(({ own }) => own.length > 0)
    .map(({ person, own }) => (
      <section key={person} className="mb-6">
        <h3 className="mb-2 text-lg font-semibold">
          {person ? words.person(person) : t('result.wholeHousehold')}
        </h3>
        <ul>
          {own.map((record) => {
            const title = words.headline(record);
            const correction = correctionOf(record);
            const isMatch =
              record.kind === 'disqualifications' &&
              !isSettled(record) &&
              (record.answers.disqualifications as string[]).length > 0;
            return (
              <li key={record.record_id} className="mb-3 rounded border border-slate-300 p-3">
                <h4 className="font-semibold">{title}</h4>
                <RecordLines record={record} records={records} words={words} />
                {isMatch && <p className="mt-1">{t('record.matchIsLead')}</p>}
                {record.kind === 'living-situation' &&
                  stillToAsk(record.kind, {}, record.answers) && (
                    <p className="mt-1">{t('record.askToInclude')}</p>
                  )}
                {record.verification === 'discrepant' && (
                  <p className="mt-1">{t('record.askThem')}</p>
                )}
                {record.verification === 'pending' && record.kind === 'immigration-status' && (
                  <p className="mt-1">{t('record.uscisChecking')}</p>
                )}
                <div className="mt-2 flex flex-wrap gap-2">
                  {record.actions.map((action) => {
                    const id = `${action}-${record.record_id}`;
                    const task: Task | null =
                      action !== 'answer'
                        ? { action: action as ProofAction, recordId: record.record_id }
                        : correction && { to: correction, facts: [] };
                    return (
                      task && (
                        <Button key={action} id={id} onClick={() => onOpen(task, id)}>
                          {t(
                            action === 'answer' && record.kind === 'resources'
                              ? 'record.actions.answerAndProve'
                              : `record.actions.${action}`,
                          )}
                          <span className="sr-only">: {title}</span>
                        </Button>
                      )
                    );
                  })}
                  {isItem(record.kind) && record.valid_to === null && (
                    <Button
                      id={`end-${record.record_id}`}
                      onClick={() =>
                        onOpen(
                          { end: record.kind as ItemRequest, recordId: record.record_id },
                          `end-${record.record_id}`,
                        )
                      }
                    >
                      {t('record.actions.end')}
                      <span className="sr-only">: {title}</span>
                    </Button>
                  )}
                </div>
              </li>
            );
          })}
        </ul>
      </section>
    ));
}
