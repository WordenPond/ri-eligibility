import { ApiError } from '../lib/api';

/** Why nothing was decided, as a key under `decide.problem`. */
export function problemOf(error: unknown): string {
  const { status, issues } = error instanceof ApiError ? error : { status: 0, issues: [] };
  const type = issues[0]?.type;
  if (status === 409 && type) return type;
  if (status === 401) return 'signedOut';
  if (status === 403) return 'forbidden';
  // Any other 4xx was refused. No answer, or a 5xx from a server or proxy, proves nothing.
  return status >= 400 && status < 500 ? 'refused' : 'unknown';
}
