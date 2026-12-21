import { useQuery } from '@tanstack/react-query';
import { useState, type ReactNode } from 'react';

import { useAuth } from '../auth/useAuth';
import { ApiError } from '../lib/api';
import { openDraft, saveDraft, type OpenedDraft } from '../lib/applicationDrafts';
import { createOneApplication, type FiledApplication } from '../lib/oneApplication';
import { createSnapApplication, getIntakeAges } from '../lib/snapApplications';
import type { SnapIntakeAges } from '../lib/snapApplications';
import { useBeforeUnload } from '../record/useBeforeUnload';
import type { Draft, FormKind } from './draft';
import { fromIssue, validateStep } from './errors';
import { toOneRequest, toRequest } from './request';
import { restore, toSave } from './saved';
import { initialState, IntakeContext } from './useIntake';
import type { Failure, Filed, Intake, IntakeState, SaveFailure } from './useIntake';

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

function saveFailureOf(error: unknown): SaveFailure {
  const status = error instanceof ApiError ? error.status : 0;
  if (status === 401) return 'signedOut';
  if (status === 403) return 'forbidden';
  if (status === 409) return 'stale';
  // Filed or thrown away since; or, for a version it never had, no longer there.
  if (status === 410 || status === 404) return 'gone';
  return 'unknown';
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
  const { draft, dirty, submitting, saving, step, reviewed } = state;
  const token = user?.access_token ?? '';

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
    if (submitting || saving) return;
    setState((s) => ({ ...s, submitting: true, errors: [], failure: null }));
    try {
      const filed = await file(draft, ages, token);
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

  /** The form's state taken up from a save, as it was when saved. */
  function resume(opened: OpenedDraft): boolean {
    const restored = restore(form, opened);
    if (!restored) return false;
    const saved = { version: opened.version, savedAt: opened.saved_at };
    setState({ ...initialState(form), ...restored, saved });
    return true;
  }

  async function save(over = false) {
    if (saving || submitting) return;
    setState((s) => ({ ...s, saving: true, saveFailure: null }));
    try {
      const key = draft.submission_key;
      const at = over ? (await openDraft(key, token)).version : (state.saved?.version ?? 0);
      const done = await saveDraft(key, toSave(draft, step, reviewed, at), token);
      setState((s) => ({
        ...s,
        saving: false,
        // Still unsaved if something was typed while it was being saved.
        dirty: s.draft === draft ? false : s.dirty,
        saved: { version: done.version, savedAt: done.saved_at },
      }));
    } catch (error) {
      setState((s) => ({ ...s, saving: false, saveFailure: saveFailureOf(error) }));
    }
  }

  async function reopen() {
    if (saving || submitting) return;
    setState((s) => ({ ...s, saving: true, saveFailure: null }));
    try {
      const opened = await openDraft(draft.submission_key, token);
      if (!resume(opened)) setState((s) => ({ ...s, saving: false, saveFailure: 'unknown' }));
    } catch (error) {
      setState((s) => ({ ...s, saving: false, saveFailure: saveFailureOf(error) }));
    }
  }

  return {
    ...state,
    ages,
    save,
    resume,
    reopen,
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
