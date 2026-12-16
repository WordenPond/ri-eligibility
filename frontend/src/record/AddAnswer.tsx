/** Records something that no decision asks for and that isn't on record yet. */
import { useState } from 'react';

import { Button } from '../components/Button';
import { SelectField } from '../components/fields';
import {
  HOUSEHOLD_REQUESTS,
  isAboutPerson,
  PERSON_REQUESTS,
  RECORD_REQUESTS,
} from '../lib/snapAnswers';
import type { RequestName } from '../lib/snapAnswers';
import type { Task } from './task';
import type { RecordWords } from './useRecordWords';

export function AddAnswer({
  people,
  words,
  onOpen,
}: {
  people: string[];
  words: RecordWords;
  onOpen: (task: Task, opener: string) => void;
}) {
  const { t } = words;
  const [request, setRequest] = useState('');
  const [person, setPerson] = useState(people.length === 1 ? (people[0] as string) : '');
  // A new income or bill is someone's. A resource names its owners in the form.
  const aboutPerson = isAboutPerson(request) || request === 'income' || request === 'expenses';
  const ready = request && (person || !aboutPerson);
  return (
    <section className="mb-8">
      <h2 className="mb-2 text-xl font-bold">{t('record.add.title')}</h2>
      <p className="mb-4">{t('record.add.text')}</p>
      <SelectField
        id="add-what"
        label={t('record.add.what')}
        value={request}
        onChange={setRequest}
        options={[...PERSON_REQUESTS, ...HOUSEHOLD_REQUESTS, ...RECORD_REQUESTS].map((value) => ({
          value,
          label: RECORD_REQUESTS.includes(value as (typeof RECORD_REQUESTS)[number])
            ? t(`record.add.new.${value}`)
            : words.title(value),
        }))}
      />
      {aboutPerson && (
        <SelectField
          id="add-who"
          label={t('record.add.who')}
          value={person}
          onChange={setPerson}
          options={people.map((value) => ({ value, label: words.person(value) }))}
        />
      )}
      {ready && (
        <Button
          id="add-open"
          onClick={() =>
            onOpen(
              {
                to: {
                  request: request as RequestName,
                  person_id: aboutPerson ? person : null,
                  record_id: null,
                },
                facts: [],
              },
              'add-open',
            )
          }
        >
          {t('record.add.open')}
        </Button>
      )}
    </section>
  );
}
