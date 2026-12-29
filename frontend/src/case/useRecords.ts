/** What a worker records about an application or a hearing: read once, and replaced by what the API
 * answers after each thing recorded. */
import { useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';

import { useAuth } from '../auth/useAuth';
import { usePrivateQuery } from '../auth/usePrivateQuery';
import { ApiError } from '../lib/api';

export type Save<T> = (write: (token: string) => Promise<T>, done?: () => void) => Promise<void>;

/** Someone it can concern, when there is more than one. */
export interface Who {
  id: string;
  name: string;
}

/** The key of what went wrong with something a worker recorded, never a text. */
export function problemOf(error: unknown): string {
  const { status, issues, code } =
    error instanceof ApiError ? error : { status: 0, issues: [], code: null };
  if (status === 401) return 'signedOut';
  if (status === 403) return 'forbidden';
  if (status === 404) return 'notFound';
  return issues[0]?.type ?? code ?? 'error';
}

/** ``problem``: the key of what went wrong, never a text. */
export function useRecords<T>(key: string[], read: (token: string) => Promise<T>) {
  const { user } = useAuth();
  const client = useQueryClient();
  const query = usePrivateQuery(key, read);
  const [saving, setSaving] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);

  const save: Save<T> = async (write, done) => {
    setSaving(true);
    setProblem(null);
    setSaved(false);
    try {
      const now = await write(user?.access_token as string);
      client.setQueryData(['private', user?.profile.sub, ...key], now);
      setSaved(true);
      done?.();
    } catch (error) {
      setProblem(problemOf(error));
    }
    setSaving(false);
  };

  return { query, saving, problem, saved, save };
}
