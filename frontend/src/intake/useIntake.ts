import { createContext, useContext } from 'react';

import type { OpenedDraft } from '../lib/applicationDrafts';
import type { SnapIntakeAges } from '../lib/snapApplications';
import type { FiledApplication } from '../lib/oneApplication';
import { emptyDraft, type Draft, type FormKind, type Step } from './draft';
import type { FieldError } from './errors';

/** Why a submission failed, as a key under `intake.failure`. */
export type Failure = 'signedOut' | 'forbidden' | 'rejected' | 'conflict' | 'unknown';

/** Why saving to finish later failed (#42), as a key under `intake.saveFailure`. `stale`: someone
 * saved it since it was opened; `gone`: it was filed or thrown away since. */
export type SaveFailure = 'stale' | 'gone' | 'signedOut' | 'forbidden' | 'unknown';

/** An application that was opened, and what its program can't count yet: the translation keys of
 * what it is and why, with nothing about whose it is. */
export interface Filed {
  kind: FiledApplication['kind'];
  applicationId: string;
  waiting: { what: string; why: string }[];
}

export interface IntakeState {
  draft: Draft;
  /** Whether anything has been entered that leaving the page would lose. */
  dirty: boolean;
  step: Step;
  /** Whether the review has been reached, so that a changed step can go straight back to it. */
  reviewed: boolean;
  errors: FieldError[];
  failure: Failure | null;
  submitting: boolean;
  /** Set once the API has recorded the application; the draft is gone by then. One for SNAP, and
   * one for each program and person in the application for several programs. */
  filed: Filed[] | null;
  /** The latest save to finish later, if it was saved (#42). */
  saved: { version: number; savedAt: string } | null;
  saving: boolean;
  saveFailure: SaveFailure | null;
}

export const initialState = (form: FormKind): IntakeState => ({
  draft: emptyDraft(form),
  dirty: false,
  step: 'people',
  reviewed: false,
  errors: [],
  failure: null,
  submitting: false,
  filed: null,
  saved: null,
  saving: false,
  saveFailure: null,
});

export interface Intake extends IntakeState {
  /** Whom to ask what. Null until it is known, or if it can't be: then everyone is asked. */
  ages: SnapIntakeAges | null;
  setDraft: (draft: Draft) => void;
  goTo: (step: Step, errors?: FieldError[]) => void;
  submit: () => Promise<void>;
  reset: () => void;
  /** Save it to finish later; `over`: over whatever someone else saved since. */
  save: (over?: boolean) => Promise<void>;
  /** Take up what was saved, in place of what is in the form. False if this form can't read it. */
  resume: (opened: OpenedDraft) => boolean;
  /** Open again what is saved now, dropping what was typed since. */
  reopen: () => Promise<void>;
}

export const IntakeContext = createContext<Record<FormKind, Intake> | null>(null);
/** Which of the two forms the page is. */
export const FormContext = createContext<FormKind>('snap');

/** One of the two forms, from outside it: the list of unfinished applications resumes either. */
export function useIntakeOf(form: FormKind): Intake {
  const ctx = useContext(IntakeContext);
  if (!ctx) throw new Error('useIntakeOf must be used inside <IntakeProvider>');
  return ctx[form];
}

export function useIntake(): Intake {
  const form = useContext(FormContext);
  const ctx = useContext(IntakeContext);
  if (!ctx) throw new Error('useIntake must be used inside <IntakeProvider>');
  return ctx[form];
}
