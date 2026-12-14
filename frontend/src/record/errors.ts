/** Ties what the API says about a request to the fields of the form: docs/architecture/snap-answers.md. */
import { ApiError, type ApiIssue } from '../lib/api';

/** Why nothing was recorded, as a key under `record.failure`. */
export type Failure = 'signedOut' | 'forbidden' | 'notFound' | 'refused' | 'unconfirmed';

export interface Refusal {
  failure: Failure;
  issues: ApiIssue[];
  /** Whether what is on record may not be what the page shows, so that it has to be read again. */
  outdated: boolean;
}

const OUTDATED = ['record_changed', 'not_for_this_record'];

export function refusalOf(error: unknown): Refusal {
  const { status, issues } = error instanceof ApiError ? error : { status: 0, issues: [] };
  const is = (failure: Failure, outdated = false): Refusal => ({ failure, issues, outdated });
  if (status === 401) return is('signedOut');
  if (status === 403) return is('forbidden');
  if (status === 404) return is('notFound');
  if (status >= 400 && status < 500)
    return is(
      'refused',
      issues.some((i) => OUTDATED.includes(i.type)),
    );
  // No answer, or a 5xx from a server or proxy, proves nothing: it may have been recorded.
  return is('unconfirmed', true);
}

/**
 * The id of the field that an error is about, if it is on the page. `loc` is `body`, then `answers`
 * for an answer, then the name. Inside a list it goes on with a place in it.
 */
export function fieldOf(
  { loc }: ApiIssue,
  isShown: (id: string) => boolean,
  owners: string[],
): string | null {
  const path = loc.slice(loc[1] === 'answers' ? 2 : 1);
  const [name, inner, part] = path;
  const owner = name === 'owners' && typeof inner === 'number' ? owners[inner] : undefined;
  const candidates = [
    owner && `owners.${owner}.${part}`,
    owner && `owners.${owner}`,
    name === 'number' && 'ssn',
    path.join('.'),
    name === 'owners' && `owners.${owners[0]}`,
    name === 'address' && 'address.line1',
    name && String(name),
  ];
  return candidates.find((id): id is string => !!id && isShown(id)) ?? null;
}
