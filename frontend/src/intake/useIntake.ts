import { createContext, useContext } from 'react';

import type { OpenedDraft } from '../lib/applicationDrafts';
import type { SnapIntakeAges } from '../lib/snapApplications';
import type { FiledApplication } from '../lib/oneApplication';
import type { Signer } from '../lib/onlineApplication';
import { emptyDraft, type Draft, type FormKind, type Step } from './draft';
import type { FieldError } from './errors';

/** Why a submission failed, as a key under `intake.failure`. `tooMany`: this sign-in filed as many
 * applications online as it may today. */
export type Failure = 'signedOut' | 'forbidden' | 'rejected' | 'conflict' | 'tooMany' | 'unknown';

/** Why saving to finish later failed (#42), as a key under `intake.saveFailure`. `stale`: someone
 * saved it since it was opened; `gone`: it was filed or thrown away since; `another`: an applicant
 * has another application saved, and may keep one at a time. */
export type SaveFailure = 'stale' | 'gone' | 'another' | 'signedOut' | 'forbidden' | 'unknown';

/** Which form's state: the SNAP application or the one for several programs, as staff enter
 * them, or the one for several programs as an applicant fills it in and signs it themself. */
export type Slot = FormKind | 'online';

export const formOf = (slot: Slot): FormKind => (slot === 'online' ? 'one' : slot);

/** How whoever files online signs: their name typed, and the attestation agreed to. */
export interface Signing {
  name: string;
  attested: boolean;
}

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
  /** Online only: the signature, never saved with the draft. */
  signing: Signing;
  /** Online only: whom a sign-in that may be either said it signs as (`useSigner`). */
  signedAs: Signer | null;
  /** Online only, once filed: whether My records now shows the applicant. */
  linked: boolean | null;
  /** Online only, once filed: who signed it. */
  filedAs: Signer | null;
}

export const initialState = (slot: Slot): IntakeState => ({
  draft: emptyDraft(formOf(slot)),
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
  signing: { name: '', attested: false },
  signedAs: null,
  linked: null,
  filedAs: null,
});

export interface Intake extends IntakeState {
  /** Whom to ask what. Null until it is known, or if it can't be: then everyone is asked. */
  ages: SnapIntakeAges | null;
  setDraft: (draft: Draft) => void;
  goTo: (step: Step, errors?: FieldError[]) => void;
  setSigning: (signing: Signing) => void;
  setSignedAs: (signer: Signer | null) => void;
  submit: (signer: Signer) => Promise<void>;
  reset: () => void;
  /** Save it to finish later; `over`: over whatever someone else saved since. */
  save: (over?: boolean) => Promise<void>;
  /** Take up what was saved, in place of what is in the form. False if this form can't read it. */
  resume: (opened: OpenedDraft) => boolean;
  /** Open again what is saved now, dropping what was typed since. */
  reopen: () => Promise<void>;
}

export const IntakeContext = createContext<Record<Slot, Intake> | null>(null);
/** Which of the forms the page is. */
export const FormContext = createContext<Slot>('snap');

/** Whether the page is the applicant's own, filed online. */
export const useOnline = (): boolean => useContext(FormContext) === 'online';

/** One of the forms, from outside it: the list of unfinished applications resumes either of the
 * staff's, and the applicant's page its own. */
export function useIntakeOf(form: Slot): Intake {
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
