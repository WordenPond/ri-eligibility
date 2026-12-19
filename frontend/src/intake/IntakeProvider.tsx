import { useQuery } from '@tanstack/react-query';
import { useState, type ReactNode } from 'react';

import { useAuth } from '../auth/useAuth';
import { ApiError } from '../lib/api';
import { createOneApplication, type FiledApplication } from '../lib/oneApplication';
import { createSnapApplication, getIntakeAges } from '../lib/snapApplications';
import type { SnapIntakeAges } from '../lib/snapApplications';
import { useBeforeUnload } from '../record/useBeforeUnload';
import type { Draft, FormKind } from './draft';
import { fromIssue, validateStep } from './errors';
import { toOneRequest, toRequest } from './request';
import { initialState, IntakeContext } from './useIntake';
import type { Failure, Filed, Intake, IntakeState } from './useIntake';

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

/** What an application waits on, in words that are still there once the draft is gone. */
function waitingOn(draft: Draft, { waiting }: FiledApplication): Filed['waiting'] {
  return waiting.map(({ loc: [, section, index, name] }) => {
    const list = section === 'resources' ? 'resources' : 'income';
    const type = draft[list][Number(index)]?.type ?? 'other';
    const words = list === 'income' ? 'incomeTypes' : 'resourceTypes';
    return { what: `intake.${words}.${type}`, why: `apply.submitted.why.${name}` };
  });
}

async function file(draft: Draft, ages: SnapIntakeAges | null, token: string): Promise<Filed[]> {
  if (draft.form === 'snap') {
    const created = await createSnapApplication(toRequest(draft, ages), token);
    return [{ kind: 'snap', applicationId: created.application_id, waiting: [] }];
  }
  const created = await createOneApplication(toOneRequest(draft, ages), token);
  return created.applications.map((a) => ({
    kind: a.kind,
    applicationId: a.application_id,
    waiting: waitingOn(draft, a),
  }));
}

/**
 * Holds the applications being entered, in memory only: one of each form. It sits above the routes so that the
 * browser's Back button doesn't lose it, and is keyed by user (see App) so that signing out, or
 * the idle lock, erases it. The request isn't a TanStack mutation because its cache would keep
 * a copy of the household after submission.
 */
export function IntakeProvider({ children }: { children: ReactNode }) {
  const forms = { snap: useForm('snap'), one: useForm('one') };
  return <IntakeContext.Provider value={forms}>{children}</IntakeContext.Provider>;
}

function useForm(form: FormKind): Intake {
  const { user } = useAuth();
  const [state, setState] = useState<IntakeState>(() => initialState(form));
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

  useBeforeUnload(dirty);

  async function submit() {
    if (submitting) return;
    setState((s) => ({ ...s, submitting: true, errors: [], failure: null }));
    try {
      const filed = await file(draft, ages, user?.access_token ?? '');
      setState({ ...initialState(form), filed });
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

  return {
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
    reset: () => setState(initialState(form)),
  };
}
