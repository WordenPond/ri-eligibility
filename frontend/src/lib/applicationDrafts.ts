/** Typed client for applications saved to finish later (#42): docs/architecture/application-drafts.md.
 * What comes back holds people's names and answers: read it with usePrivateQuery, or keep it in
 * the intake form's own state, never in a shared cache. */
import { apiGet, apiPost, apiPut } from './api';

export type DraftForm = 'snap' | 'one';

export interface DraftName {
  given_name: string;
  family_name: string;
}

export interface DraftSummary {
  submission_key: string;
  form: DraftForm;
  version: number;
  application_date: string | null;
  names: DraftName[];
  created_at: string;
  saved_at: string;
  saved_by_you: boolean;
}

export interface OpenedDraft extends DraftSummary {
  content: Record<string, unknown>;
}

export interface DraftSave {
  form: DraftForm;
  /** The version it was opened at, or 0 if it was never saved. */
  version: number;
  application_date: string | null;
  names: DraftName[];
  content: Record<string, unknown>;
}

export interface DraftSaved {
  submission_key: string;
  version: number;
  saved_at: string;
}

const path = (key: string) => `/v1/application-drafts/${key}`;

export const listDrafts = (token: string): Promise<{ drafts: DraftSummary[] }> =>
  apiGet('/v1/application-drafts', undefined, token);

export const openDraft = (key: string, token: string): Promise<OpenedDraft> =>
  apiGet(path(key), undefined, token);

export const saveDraft = (key: string, draft: DraftSave, token: string): Promise<DraftSaved> =>
  apiPut(path(key), draft, token);

export const discardDraft = (key: string, token: string): Promise<void> =>
  apiPost(`${path(key)}/discard`, {}, token);
