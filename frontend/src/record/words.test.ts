/** Every question, choice, source and error has words: a missing key would show up as its name. */
import { describe, expect, it } from 'vitest';

import i18n from '../i18n';
import { OTHER_KINDS, PROOF_ACTIONS, PROOFS, RECORD_REQUESTS } from '../lib/snapAnswers';
import { QUESTIONS } from './questions';

const contract = {
  // docs/architecture/snap-answers.md#errors
  errors: [
    'nothing_answered',
    'answer_needed',
    'answers_conflict',
    'proof_needed',
    'verify_separately',
    'date_in_future',
    'date_format',
    'birth_after_application',
    'birth_too_early',
    'change_not_after_application',
    'first_of_month',
    'too_many_hours',
    'share_range',
    'ssn_invalid',
    'not_recordable_yet',
    'record_changed',
    'proof_on_record',
    'being_changed',
    'not_for_this_record',
    'ssn_in_use',
    'person_merged',
    'too_many_numbers',
  ],
};

describe.each(['en', 'es'])('in %s', (lng) => {
  const has = (key: string) => expect(i18n.exists(key, { lng, fallbackLng: lng }), key).toBe(true);

  it.each(Object.entries(QUESTIONS))('%s has words for its questions', (request, questions) => {
    has(`record.kinds.${request}`);
    for (const q of questions) {
      has(`record.ask.${request}.${q.name}`);
      if ('values' in q) for (const value of q.values) has(`${q.words}.${value}`);
    }
  });

  it('has words for kinds, proof, actions and errors', () => {
    for (const kind of [...OTHER_KINDS, ...RECORD_REQUESTS]) has(`record.kinds.${kind}`);
    for (const source of PROOFS) has(`record.sources.${source}`);
    for (const type of contract.errors) has(`record.refused.${type}`);
    for (const action of PROOF_ACTIONS) {
      has(`record.actions.${action}`);
      for (const part of ['title', 'text', 'submit']) has(`record.proof.${action}.${part}`);
      for (const part of ['source', 'date']) has(`record.about.${action}.${part}`);
    }
  });
});
