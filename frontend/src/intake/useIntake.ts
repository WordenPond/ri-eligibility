import { createContext, useContext } from 'react';

import type { SnapIntakeAges } from '../lib/snapApplications';
import type { FiledApplication } from '../lib/oneApplication';
import { emptyDraft, type Draft, type FormKind, type Step } from './draft';
import type { FieldError } from './errors';

/** Why a submission failed, as a key under `intake.failure`. */
export type Failure = 'signedOut' | 'forbidden' | 'rejected' | 'conflict' | 'unknown';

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
});

export interface Intake extends IntakeState {
  /** Whom to ask what. Null until it is known, or if it can't be: then everyone is asked. */
  ages: SnapIntakeAges | null;
  setDraft: (draft: Draft) => void;
  goTo: (step: Step, errors?: FieldError[]) => void;
  submit: () => Promise<void>;
  reset: () => void;
}

export const IntakeContext = createContext<Record<FormKind, Intake> | null>(null);
/** Which of the two forms the page is. */
export const FormContext = createContext<FormKind>('snap');

export function useIntake(): Intake {
  const form = useContext(FormContext);
  const ctx = useContext(IntakeContext);
  if (!ctx) throw new Error('useIntake must be used inside <IntakeProvider>');
  return ctx[form];
}
