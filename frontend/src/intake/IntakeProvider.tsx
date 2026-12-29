import { useQuery } from '@tanstack/react-query';
import { useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import { useAuth } from '../auth/useAuth';
import { ApiError } from '../lib/api';
import { openDraft, saveDraft, type OpenedDraft } from '../lib/applicationDrafts';
import {
  createOneApplication,
  type FiledApplication,
  type FilingCreated,
} from '../lib/oneApplication';
import {
  applyOnline,
  asOpened,
  ATTESTATION,
  getMyIntakeAges,
  openOwnDraft,
  saveOwnDraft,
} from '../lib/onlineApplication';
import { createSnapApplication, getIntakeAges } from '../lib/snapApplications';
import type { SnapIntakeAges } from '../lib/snapApplications';
import { useBeforeUnload } from '../record/useBeforeUnload';
import { today, type Draft } from './draft';
import { fromIssue, signingErrors, validateStep } from './errors';
import { toOneRequest, toRequest } from './request';
import { restore, toSave } from './saved';
import { formOf, initialState, IntakeContext } from './useIntake';
import type { Failure, Filed, Intake, IntakeState, SaveFailure, Signing, Slot } from './useIntake';

function failureOf(error: unknown): Failure {
  const status = error instanceof ApiError ? error.status : 0;
  if (status === 401) return 'signedOut';
  if (status === 403) return 'forbidden';
  // The same draft key reused for different answers: it was already recorded (#127).
  if (status === 409) return 'conflict';
  if (status === 429) {
    const numbers =
      error instanceof ApiError && error.issues.some((i) => i.type === 'too_many_numbers');
    return numbers ? 'tooManyNumbers' : 'tooMany';
  }
  // Any other 4xx was refused. No answer, or a 5xx from a server or proxy, proves nothing — but a
  // retry sends the same key, so it cannot record a second application.
  return status >= 400 && status < 500 ? 'rejected' : 'unknown';
}

function saveFailureOf(error: unknown): SaveFailure {
  const status = error instanceof ApiError ? error.status : 0;
  if (status === 401) return 'signedOut';
  if (status === 403) return 'forbidden';
  if (status === 409) {
    const another =
      error instanceof ApiError && error.issues.some((i) => i.type === 'another_draft');
    return another ? 'another' : 'stale';
  }
  // Filed or thrown away since; or, for a version it never had, no longer there.
  if (status === 410 || status === 404) return 'gone';
  // A hidden Social Security number was changed in part: it can only be kept or typed in full.
  if (status === 422 && error instanceof ApiError && error.issues.some((i) => i.type === 'masked'))
    return 'masked';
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

interface Filing {
  filed: Filed[];
  linked: boolean | null;
}

async function file(
  slot: Slot,
  draft: Draft,
  ages: SnapIntakeAges | null,
  signing: Signing,
  language: string,
  token: string,
): Promise<Filing> {
  if (draft.form === 'snap') {
    const created = await createSnapApplication(toRequest(draft, ages), token);
    return {
      filed: [{ kind: 'snap', applicationId: created.application_id, waiting: [] }],
      linked: null,
    };
  }
  const request = toOneRequest(draft, ages);
  const filedFrom = (created: FilingCreated): Filed[] =>
    created.applications.map((a) => ({
      kind: a.kind,
      applicationId: a.application_id,
      waiting: waitingOn(draft, a),
    }));
  if (slot !== 'online') {
    return { filed: filedFrom(await createOneApplication(request, token)), linked: null };
  }
  const signature = {
    name: signing.name,
    attested: true as const,
    attestation: ATTESTATION,
    language: language === 'es' ? ('es' as const) : ('en' as const),
  };
  const created = await applyOnline({ ...request, signature }, token);
  return { filed: filedFrom(created), linked: created.linked };
}

/**
 * Holds the applications being entered, in memory only: one of each form. It sits above the routes so that the
 * browser's Back button doesn't lose it, and is keyed by user (see App) so that signing out, or
 * the idle lock, erases it. The request isn't a TanStack mutation because its cache would keep
 * a copy of the household after submission.
 */
export function IntakeProvider({ children }: { children: ReactNode }) {
  const forms = { snap: useForm('snap'), one: useForm('one'), online: useForm('online') };
  return <IntakeContext.Provider value={forms}>{children}</IntakeContext.Provider>;
}

function useForm(slot: Slot): Intake {
  const { i18n } = useTranslation();
  const { user } = useAuth();
  const [state, setState] = useState<IntakeState>(() => initialState(slot));
  const { draft, dirty, submitting, saving, step, reviewed, signing } = state;
  const token = user?.access_token ?? '';
  const form = formOf(slot);
  const online = slot === 'online';

  const on = draft.application_date;
  const dateIsRight = !validateStep(draft, 'people', null).some((e) => e.id === 'application_date');
  const found = useQuery({
    queryKey: ['intake-ages', slot, on],
    queryFn: () => (online ? getMyIntakeAges : getIntakeAges)(on, user?.access_token as string),
    // Not for an untouched empty form; a draft taken up again needs them before anything is typed,
    // or every question would be asked of everyone.
    enabled: !!user && (dirty || !!state.saved) && dateIsRight,
    retry: false,
    staleTime: Infinity,
  });
  const ages = found.data?.ages ?? null;

  useBeforeUnload(dirty);

  async function submit() {
    if (submitting || saving) return;
    const unsigned = online ? signingErrors(signing) : [];
    if (unsigned.length) {
      setState((s) => ({ ...s, errors: unsigned, failure: null }));
      return;
    }
    setState((s) => ({ ...s, submitting: true, errors: [], failure: null }));
    try {
      const { filed, linked } = await file(slot, draft, ages, signing, i18n.language, token);
      setState({ ...initialState(slot), filed, linked });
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
    // Filed online, it is dated the day it is received (online-application.md), never the day it
    // was saved: what the form checks against has to be that day too.
    if (online) restored.draft = { ...restored.draft, application_date: today() };
    const saved = { version: opened.version, savedAt: opened.saved_at };
    setState({ ...initialState(slot), ...restored, saved });
    return true;
  }

  async function save(over = false) {
    if (saving || submitting) return;
    setState((s) => ({ ...s, saving: true, saveFailure: null }));
    try {
      const key = draft.submission_key;
      const opened = () => (online ? openOwnDraft(token) : openDraft(key, token));
      const at = over ? (await opened()).version : (state.saved?.version ?? 0);
      const save = toSave(draft, step, reviewed, at);
      const done = online
        ? await saveOwnDraft(key, { version: at, content: save.content }, token)
        : await saveDraft(key, save, token);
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
      const opened = online
        ? asOpened(await openOwnDraft(token))
        : await openDraft(draft.submission_key, token);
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
    setSigning: (next) => setState((s) => ({ ...s, signing: next })),
    goTo: (step, errors = []) =>
      setState((s) => ({
        ...s,
        step,
        errors,
        failure: null,
        reviewed: s.reviewed || step === 'review',
      })),
    submit,
    reset: () => setState(initialState(slot)),
  };
}
