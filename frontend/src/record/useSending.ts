import { useEffect, useRef, useState } from 'react';

import { useAuth } from '../auth/useAuth';
import type { ApiIssue } from '../lib/api';
import type { SnapRecord } from '../lib/snapAnswers';
import type { Problem } from './draft';
import { refusalOf, type Failure } from './errors';

/** What is wrong, in no language yet: the page can change language while it shows. */
export interface Wrong {
  problems: Problem[];
  failure: Failure | null;
  issues: ApiIssue[];
}
const NOTHING: Wrong = { problems: [], failure: null, issues: [] };

/**
 * Sends one form. Not a TanStack mutation, because its cache would keep a copy of the answers.
 * When the page may be out of date, what is on record is read again and the form stays as it was.
 */
export function useSending(
  refresh: () => Promise<unknown>,
  onDone: (records: SnapRecord[]) => void,
) {
  const { user } = useAuth();
  const [wrong, setWrong] = useState<Wrong>(NOTHING);
  const [sending, setSending] = useState(false);

  const open = useRef(false);
  useEffect(() => {
    open.current = true;
    return () => {
      open.current = false;
    };
  }, []);

  async function send(request: (token: string) => Promise<{ records: SnapRecord[] }>) {
    setSending(true);
    setWrong(NOTHING);
    try {
      const { records } = await request(user?.access_token as string);
      if (open.current) onDone(records);
    } catch (error) {
      const { failure, issues, outdated } = refusalOf(error);
      if (!open.current) return;
      if (outdated) await refresh();
      setWrong({ problems: [], failure, issues });
      setSending(false);
    }
  }

  const refuse = (problems: Problem[]) => setWrong({ ...NOTHING, problems });
  return { wrong, sending, send, refuse };
}
