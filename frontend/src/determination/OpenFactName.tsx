import { Link } from 'react-router-dom';

import { useMe } from '../auth/useMe';
import type { Determination, OpenFact } from '../lib/determinations';
import { pathOfItem } from '../record/items';
import type { Words } from './useWords';

/** An open fact, as a link to where it is recorded for those who may record it. There is no link
 * for one that makes no difference, because the decision doesn't ask for it. */
export function OpenFactName({
  fact,
  determination,
  words,
}: {
  fact: OpenFact;
  determination: Determination;
  words: Words;
}) {
  const mayRecord = useMe().data?.permissions.includes('evidence:record');
  const name = words.fact(fact.fact);
  if (!mayRecord || fact.not_recordable_yet) return name;
  const list = determination.facts_needed.includes(fact) ? 'needed' : 'verify';
  const index = determination[list === 'needed' ? 'facts_needed' : 'facts_to_verify'].indexOf(fact);
  if (index < 0) return name;
  return (
    <Link to={pathOfItem(determination.determination_id, list, index)} className="underline">
      {name}
    </Link>
  );
}
