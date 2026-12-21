/** An application saved to finish later, and opened again (#42):
 * docs/architecture/application-drafts.md. The API keeps what the form holds as it is, encrypted,
 * and never reads it; only the form does, here. */
import type { DraftSave, OpenedDraft } from '../lib/applicationDrafts';
import { emptyDraft, stepsOf, STEPS, type Draft, type FormKind, type Step } from './draft';

/** Which shape of the form's state a save holds. A later shape reads this one or says why not. */
export const FORMAT = 1;

const DATE = /^\d{4}-\d{2}-\d{2}$/;

/** What a save sends: everything typed, where the worker was, and the names and date the list
 * of unfinished applications shows. */
export function toSave(draft: Draft, step: Step, reviewed: boolean, version: number): DraftSave {
  const date = draft.application_date;
  return {
    form: draft.form,
    version,
    application_date: DATE.test(date) && !Number.isNaN(Date.parse(date)) ? date : null,
    names: draft.people.map(({ given_name, family_name }) => ({ given_name, family_name })),
    content: { format: FORMAT, draft, step, reviewed },
  };
}

export interface Restored {
  draft: Draft;
  step: Step;
  reviewed: boolean;
}

const isObject = (value: unknown): value is Record<string, unknown> =>
  typeof value === 'object' && value !== null && !Array.isArray(value);

/** The form's state again, or null if the save isn't one this form can read. What a later
 * version of the form added and the save doesn't have starts empty, as in a new application. */
export function restore(form: FormKind, opened: OpenedDraft): Restored | null {
  const { content } = opened;
  if (opened.form !== form || content.format !== FORMAT || !isObject(content.draft)) return null;
  const saved = content.draft as Partial<Draft>;
  if (saved.form !== form || !Array.isArray(saved.people) || !saved.people.length) return null;
  // The key is the draft's: filing with it closes the draft, and files it once.
  const draft: Draft = { ...emptyDraft(form), ...saved, submission_key: opened.submission_key };
  const at = content.step as Step;
  const step = STEPS.includes(at) && stepsOf(draft).includes(at) ? at : 'people';
  return { draft, step, reviewed: content.reviewed === true };
}
