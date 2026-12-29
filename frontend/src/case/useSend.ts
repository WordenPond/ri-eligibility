/** Sends one thing a worker records where the API answers with nothing to show of the records. */
import { useState } from 'react';

import { useAuth } from '../auth/useAuth';
import { problemOf } from './useRecords';

export interface Sending {
  busy: boolean;
  /** The key of what went wrong, never a text. */
  problem: string | null;
  saved: boolean;
}

const IDLE: Sending = { busy: false, problem: null, saved: false };

export function useSend() {
  const { user } = useAuth();
  const [state, setState] = useState<Sending>(IDLE);

  async function send<T>(write: (token: string) => Promise<T>, done?: (result: T) => void) {
    setState({ ...IDLE, busy: true });
    try {
      const result = await write(user?.access_token as string);
      setState({ ...IDLE, saved: true });
      done?.(result);
    } catch (error) {
      setState({ ...IDLE, problem: problemOf(error) });
    }
  }

  return { ...state, send };
}
