import { createContext, useContext } from 'react';

import type { SnapIntakeAges } from '../lib/snapApplications';
import { emptyDraft, type Draft, type Step } from './draft';
import type { FieldError } from './errors';

/** Why a submission failed, as a key under `intake.failure`. */
export type Failure = 'signedOut' | 'forbidden' | 'rejected' | 'conflict' | 'unknown';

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
  /** Set once the API has recorded the application; the draft is gone by then. */
  applicationId: string | null;
}

export const initialState = (): IntakeState => ({
  draft: emptyDraft(),
  dirty: false,
  step: 'people',
  reviewed: false,
  errors: [],
  failure: null,
  submitting: false,
  applicationId: null,
});

export interface Intake extends IntakeState {
  /** Whom to ask what. Null until it is known, or if it can't be: then everyone is asked. */
  ages: SnapIntakeAges | null;
  setDraft: (draft: Draft) => void;
  goTo: (step: Step, errors?: FieldError[]) => void;
  submit: () => Promise<void>;
  reset: () => void;
}

export const IntakeContext = createContext<Intake | null>(null);

export function useIntake(): Intake {
  const ctx = useContext(IntakeContext);
  if (!ctx) throw new Error('useIntake must be used inside <IntakeProvider>');
  return ctx;
}
