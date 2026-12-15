import { useQuery } from '@tanstack/react-query';
import { useEffect, useState, type ReactNode } from 'react';

import { useAuth } from '../auth/useAuth';
import { ApiError } from '../lib/api';
import { createSnapApplication, getIntakeAges } from '../lib/snapApplications';
import { fromIssue, validateStep } from './errors';
import { toRequest } from './request';
import { initialState, IntakeContext, type Failure, type IntakeState } from './useIntake';

function failureOf(error: unknown): Failure {
  const status = error instanceof ApiError ? error.status : 0;
  if (status === 401) return 'signedOut';
  if (status === 403) return 'forbidden';
  // The same draft key reused for different answers: it was already recorded (#127).
  if (status === 409) return 'conflict';
  // Any other 4xx was refused. No answer, or a 5xx from a server or proxy, proves nothing — but a
  // retry sends the same key, so it cannot record a second application.
  return status >= 400 && status < 500 ? 'rejected' : 'unknown';
}

/**
 * Holds the application being entered, in memory only. It sits above the routes so that the
 * browser's Back button doesn't lose it, and is keyed by user (see App) so that signing out, or
 * the idle lock, erases it. The request isn't a TanStack mutation because its cache would keep
 * a copy of the household after submission.
 */
export function IntakeProvider({ children }: { children: ReactNode }) {
  const { user } = useAuth();
  const [state, setState] = useState<IntakeState>(initialState);
  const { draft, dirty, submitting } = state;

  const on = draft.application_date;
  const dateIsRight = !validateStep(draft, 'people', null).some((e) => e.id === 'application_date');
  const found = useQuery({
    queryKey: ['intake-ages', on],
    queryFn: () => getIntakeAges(on, user?.access_token as string),
    enabled: !!user && dirty && dateIsRight,
    retry: false,
    staleTime: Infinity,
  });
  const ages = found.data?.ages ?? null;

  useEffect(() => {
    if (!dirty) return;
    const warn = (e: BeforeUnloadEvent) => e.preventDefault();
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [dirty]);

  async function submit() {
    if (submitting) return;
    setState((s) => ({ ...s, submitting: true, errors: [], failure: null }));
    try {
      const created = await createSnapApplication(toRequest(draft, ages), user?.access_token ?? '');
      setState({ ...initialState(), applicationId: created.application_id });
    } catch (error) {
      const issues = error instanceof ApiError ? error.issues : [];
      setState((s) => ({
        ...s,
        submitting: false,
        failure: failureOf(error),
        errors: issues.map((i) => fromIssue(draft, i, ages)),
      }));
    }
  }

  return (
    <IntakeContext.Provider
      value={{
        ...state,
        ages,
        setDraft: (next) => setState((s) => ({ ...s, draft: next, dirty: true })),
        goTo: (step, errors = []) =>
          setState((s) => ({
            ...s,
            step,
            errors,
            failure: null,
            reviewed: s.reviewed || step === 'review',
          })),
        submit,
        reset: () => setState(initialState()),
      }}
    >
      {children}
    </IntakeContext.Provider>
  );
}
