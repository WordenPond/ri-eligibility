import { Link } from 'react-router-dom';

import { useMe } from '../auth/useMe';
import { usePrivateQuery } from '../auth/usePrivateQuery';
import type { Determination } from '../lib/determinations';
import { getRecords } from '../lib/snapAnswers';
import { stillToAsk } from '../record/draft';
import { notIncluded } from './explain';
import type { Words } from './useWords';

function Reminder({
  applicationId,
  people,
  words: { t, person },
}: {
  applicationId: string;
  people: string[];
  words: Words;
}) {
  const query = usePrivateQuery(['records', applicationId], (token) =>
    getRecords(applicationId, token),
  );
  if (query.isPending) return null;
  // The records are as they are now, so a question that was answered since is not asked for again.
  const toAsk = query.isError
    ? people
    : people.filter((id) =>
        query.data.records.some(
          (r) =>
            r.kind === 'living-situation' &&
            r.person_id === id &&
            r.counts &&
            stillToAsk(r.kind, {}, r.answers),
        ),
      );
  if (toAsk.length === 0) return null;
  return (
    <section className="mb-6 border-l-8 border-amber-700 bg-amber-50 p-4">
      <h2 className="mb-2 text-xl font-bold">{t('record.include.title')}</h2>
      {toAsk.map((id) => (
        <p key={id} className="mb-2">
          {t(`record.include.${query.isError ? 'notChecked' : 'notAsked'}`, { name: person(id) })}
        </p>
      ))}
      <Link to={`/snap/applications/${applicationId}/answers`} className="underline">
        {t('record.link')}
      </Link>
    </section>
  );
}

/**
 * Says that the household was not asked whether it wants to include a foster child or a boarder. A
 * decision can't say so itself (#160), so this reads the records, but only if somebody was left out
 * and for those who can record the answer.
 */
export function AskToInclude({
  determination,
  words,
}: {
  determination: Determination;
  words: Words;
}) {
  const mayRecord = useMe().data?.permissions.includes('evidence:record');
  const people = notIncluded(determination.trace);
  if (!mayRecord || people.length === 0) return null;
  return <Reminder applicationId={determination.application_id} people={people} words={words} />;
}
