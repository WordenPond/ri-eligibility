/** Typed client for applying online (#20, #42): docs/architecture/apply-online.md. An applicant, or
 * a representative for someone who named them, files the one application, signed, and may save one
 * to finish later that nobody else sees. What a draft holds is people's answers: keep it in the form's own state, never in a shared
 * cache. */
import { apiGet, apiPost, apiPut } from './api';
import type { OpenedDraft } from './applicationDrafts';
import type { FilingCreated, OneApplicationRequest } from './oneApplication';
import type { SnapIntakeAges } from './snapApplications';

/** Who signs: the applicant, or someone who may sign for them. */
export type Signer = 'applicant' | 'representative';

/** The wording of the attestation the form shows each, by the day it was first shown. Its words
 * are `applyOnline.sign.attestation` and `applyOnline.sign.representative.attestation` in each
 * language; a changed wording is a new one here and in the API (`Attestation`,
 * app/schemas/online_application.py). */
export const ATTESTATIONS = {
  applicant: '2026-12-22',
  representative: '2026-12-29-rep',
} as const;

export interface Signature {
  name: string;
  attested: true;
  attestation: (typeof ATTESTATIONS)[Signer];
  language: 'en' | 'es';
}

export interface OnlineApplicationRequest extends OneApplicationRequest {
  signature: Signature;
}

export interface FiledOnline extends FilingCreated {
  /** Whether My records now shows the applicant: only when they are new on record. */
  linked: boolean;
}

export interface OwnDraft {
  submission_key: string;
  version: number;
  saved_at: string;
  content: Record<string, unknown>;
}

export type OwnDraftSaved = Omit<OwnDraft, 'content'>;

const DRAFT = '/v1/me/application-draft';

export const applyOnline = (
  request: OnlineApplicationRequest,
  token: string,
): Promise<FiledOnline> => apiPost('/v1/me/applications', request, token);

export const getMyIntakeAges = (on: string, token: string): Promise<{ ages: SnapIntakeAges }> =>
  apiGet(`/v1/me/intake-ages?on=${encodeURIComponent(on)}`, undefined, token);

export const openOwnDraft = (token: string): Promise<OwnDraft> => apiGet(DRAFT, undefined, token);

export const saveOwnDraft = (
  key: string,
  save: { version: number; content: Record<string, unknown> },
  token: string,
): Promise<OwnDraftSaved> => apiPut(`${DRAFT}/${key}`, save, token);

export const discardOwnDraft = (key: string, token: string): Promise<void> =>
  apiPost(`${DRAFT}/${key}/discard`, {}, token);

/** An applicant's own draft, shaped as a worker's opened draft, so the form takes it up the same
 * way. */
export const asOpened = (own: OwnDraft): OpenedDraft => ({
  ...own,
  form: 'one',
  application_date: null,
  names: [],
  created_at: own.saved_at,
  saved_by_you: true,
});
