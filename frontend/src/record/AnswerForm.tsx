/** The form for any request that records an answer, built from the table of questions. */
import { useRef, useState } from 'react';

import { Button } from '../components/Button';
import { RadioField, TextField } from '../components/fields';
import { useFocusRequest } from '../components/useFocusRequest';
import type { SnapApplication } from '../lib/snapApplications';
import {
  recordAnswer,
  RECORD_REQUESTS,
  type AnswerWith,
  type SnapRecord,
} from '../lib/snapAnswers';
import {
  ABOUT_ONE_THING,
  asksForProof,
  build,
  emptyDraft,
  hasMoreToProve,
  isDirty,
  isOwner,
  isSettled,
  matchesOf,
  stillToAsk,
  NO_CHANGES,
  questionsOf,
  refusedOfApplicant,
  UNKNOWN,
  type Draft,
} from './draft';
import { FormFrame } from './FormFrame';
import { ProofChoice } from './ProofChoice';
import { QuestionField, type FieldContext } from './QuestionField';
import { asksAbout, ownersOf, QUESTIONS, type Question } from './questions';
import { recordFor } from './records';
import { SourceField } from './SourceField';
import { useBeforeUnload } from './useBeforeUnload';
import type { RecordWords } from './useRecordWords';
import { useSending } from './useSending';

export function AnswerForm({
  application,
  to,
  facts,
  takeBack,
  records,
  words,
  refresh,
  onDone,
  onCancel,
  onInstead,
  people = application.people.map((p) => p.person_id),
}: {
  application: SnapApplication;
  to: AnswerWith;
  /** The open facts that this request can answer. Their questions come first. */
  facts: string[];
  /** The answer that the form is meant to take back. */
  takeBack: string | undefined;
  records: SnapRecord[];
  words: RecordWords;
  refresh: () => Promise<unknown>;
  onDone: (records: SnapRecord[]) => void;
  onCancel: () => void;
  onInstead: (to: AnswerWith) => void;
  /** Everyone the application is about, with those who joined later (#182). */
  people?: string[];
}) {
  const { t } = words;
  const { request } = to;
  const [draft, setDraft] = useState<Draft>(() => {
    const given = recordFor(to, {}, records)?.answers;
    // Two people have to be named either way, so a record that is being corrected names them.
    const isPair = request === 'relationships' && given;
    return {
      ...emptyDraft(),
      ...(isPair && { a: given.a as string, b: given.b as string }),
      ...(takeBack && { [takeBack]: UNKNOWN }),
    };
  });
  const [showRest, setShowRest] = useState(false);
  const number = useRef<HTMLInputElement>(null);
  const { wrong, sending, send, refuse } = useSending(refresh, onDone);
  useBeforeUnload(isDirty(draft));
  const focusOn = useFocusRequest();

  const record = recordFor(to, draft, records);
  const answers = record?.answers ?? {};
  const set = (id: string, value: string) => setDraft((d) => ({ ...d, [id]: value }));
  const person = to.person_id;
  const context: FieldContext = { request, person, draft, set, answers, people, words };

  const questions = questionsOf(request, draft, answers);
  const asked = questions.filter((q) => asksAbout(q, facts));
  // A question that another one brings up belongs with it, and so does one that has to be answered.
  const first = questions.filter(
    (q) => asked.includes(q) || (asked.length > 0 && (q.when || q.needed)),
  );
  const rest = first.length > 0 ? questions.filter((q) => !first.includes(q)) : [];
  const shown = first.length > 0 ? first : questions;

  const asksProof = asksForProof(request, draft);
  const matches = matchesOf(draft, record);
  const isMatches = request === 'disqualifications';
  const hasNoAccess = people.some((id) => draft[`owners.${id}.can_access`] === 'no');
  const proved = asksProof && (draft.proof === 'yes' || draft.proof === 'all');

  /** Only a choice of the worker has decisions wait for one more proof. */
  function submit(wait = false) {
    const ssn = number.current?.value;
    const built = build({
      request,
      draft,
      record,
      people,
      applied: application.application_date,
      person: to.person_id,
      ...(ssn !== undefined && { ssn }),
    });
    if ('problems' in built) return refuse(built.problems);
    if (number.current) number.current.value = '';
    const body = wait ? { ...built.body, wait_for_proof: true as const } : built.body;
    void send((token) => recordAnswer(application.application_id, to, body, token));
  }

  function labelOf(id: string): string | undefined {
    const [name = ''] = id.split('.');
    if (id === 'ssn' || id === 'status' || id === 'number')
      if (request === 'ssn') return words.label('ssn', id);
    if (QUESTIONS[request].some((q) => q.name === name)) return words.label(request, name, person);
    return t(`record.about.${id}`);
  }
  const field = (q: Question) => (
    <QuestionField key={q.name} question={q} context={context} number={number} />
  );

  const adds = to.record_id === null && RECORD_REQUESTS.some((r) => r === request);
  const title = adds ? t(`record.add.new.${request}`) : words.title(request, person);
  const eatsAlone =
    person === words.applicant &&
    request === 'eats-together' &&
    refusedOfApplicant(request, answers) === 'yes';
  return (
    <FormFrame
      title={person ? t('record.titleFor', { title, name: words.person(person) }) : title}
      wrong={wrong}
      sending={sending}
      words={words}
      labelOf={labelOf}
      owners={people.filter((id) => isOwner(draft, ownersOf(answers.owners), id))}
      submit={t('record.save')}
      onSubmit={() => submit()}
      onCancel={onCancel}
      wayOut={
        draft.proof === 'no' &&
        wrong.issues.some((i) => i.type === 'proof_on_record') && (
          <ProofChoice
            words={words}
            applicationId={application.application_id}
            onProve={() => {
              set('proof', 'yes');
              focusOn('source');
            }}
            onWait={() => submit(true)}
          />
        )
      }
    >
      <p className="mb-4">{t('record.openIsNotNo')}</p>
      {words.i18n.exists(`record.intro.${request}`) && (
        <p className="mb-4">{t(`record.intro.${request}`)}</p>
      )}
      {request === 'immigration-history' && (
        <div className="mb-4">
          <Button
            onClick={() =>
              onInstead({ request: 'immigration-status', person_id: person, record_id: null })
            }
          >
            {t('record.someOnly')}
          </Button>
        </div>
      )}
      {eatsAlone && people.length > 1 && (
        <div className="mb-4">
          <p className="mb-2">{t('record.eatsWithApplicant')}</p>
          <div className="flex flex-wrap gap-2">
            {people
              .filter((id) => id !== person)
              .map((id) => (
                <Button
                  key={id}
                  onClick={() => onInstead({ request, person_id: id, record_id: null })}
                >
                  {t('record.recordFor', { name: words.person(id) })}
                </Button>
              ))}
          </div>
        </div>
      )}
      {takeBack && <p className="mb-4 bg-slate-100 p-3">{t('record.takesBack')}</p>}
      {record?.verification === 'discrepant' && (
        <p className="mb-4 border-l-8 border-amber-700 bg-amber-50 p-3">{t('record.settle')}</p>
      )}
      {shown.map(field)}
      {wrong.failure && request === 'ssn' && draft.number === 'yes' && (
        <p className="mb-4 font-semibold">{t('record.ssnAgain')}</p>
      )}
      {rest.length > 0 && (
        <details
          open={showRest}
          onToggle={(e) => setShowRest(e.currentTarget.open)}
          className="mb-6 rounded border border-slate-400 p-4"
        >
          <summary className="cursor-pointer font-semibold">
            {t('record.rest', { n: rest.length })}
          </summary>
          <p className="my-2">{t('record.restHint')}</p>
          {rest.map(field)}
        </details>
      )}

      {asksProof && (
        <RadioField
          id="proof"
          label={t('record.about.proof')}
          hint={t(request === 'resources' ? 'record.proofHintAll' : 'record.proofHint')}
          value={draft.proof ?? ''}
          onChange={(value) => set('proof', value)}
          options={[
            { value: 'yes', label: t('intake.yes') },
            ...(hasMoreToProve(request, record)
              ? [{ value: 'all', label: t('record.proofOfAll') }]
              : []),
            { value: 'no', label: t('record.notYet') },
          ]}
        />
      )}
      <div aria-live="polite">
        {asksProof && draft.proof === 'no' && (
          <p className="mb-4 bg-slate-100 p-3">{t('record.helpWithProof')}</p>
        )}
        {asksProof &&
          draft.proof === 'no' &&
          isSettled(record) &&
          (ABOUT_ONE_THING.includes(request) ? (
            <p className="mb-4 border-l-8 border-amber-700 bg-amber-50 p-3">
              {t('record.losesProof')}
            </p>
          ) : (
            <p className="mb-4 bg-slate-100 p-3">{t('record.keepsProof')}</p>
          ))}
        {request === 'resources' && draft.proof === 'no' && hasNoAccess && (
          <p className="mb-4 bg-slate-100 p-3">{t('record.accessNeedsProof')}</p>
        )}
        {stillToAsk(request, draft, answers) && (
          <p className="mb-4 border-l-8 border-amber-700 bg-amber-50 p-3">
            {t('record.askToInclude')}
          </p>
        )}
        {isMatches && matches.added && (
          <p className="mb-4 border-l-8 border-amber-700 bg-amber-50 p-3">
            {t(matches.verified ? 'record.matchOnVerified' : 'record.matchIsLead')}
          </p>
        )}
      </div>
      {(proved || isMatches) && (
        <SourceField
          id="source"
          label={t(isMatches ? 'record.about.checkedWith' : 'record.about.source')}
          value={draft.source ?? ''}
          onChange={(value) => set('source', value)}
          words={words}
        />
      )}
      <TextField
        id="reported_on"
        type="date"
        label={t(proved || isMatches ? 'record.about.seen' : 'record.about.reported_on')}
        value={draft.reported_on ?? ''}
        onChange={(value) => set('reported_on', value)}
      />
      {(!NO_CHANGES.includes(request) || !record) && (
        <TextField
          id="changed_on"
          type="date"
          label={t('record.about.changed_on')}
          hint={t('record.changedHint', { date: words.date(application.application_date) })}
          value={draft.changed_on ?? ''}
          onChange={(value) => set('changed_on', value)}
          required={false}
        />
      )}
    </FormFrame>
  );
}
