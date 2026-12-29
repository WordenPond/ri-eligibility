/** Typed client for what was asked for to decide an EAD or LTSS application, and the day it came
 * (#366): docs/architecture/complete-applications.md. */
import { apiGet, apiPost } from './api';

export const ITEMS = [
  'identity_or_status',
  'income',
  'resources',
  'coverage',
  'health',
  'form',
] as const;
export type Item = (typeof ITEMS)[number];

export interface InformationRequest {
  id: string;
  /** Whom it concerns; null for everyone applying. */
  person_id: string | null;
  item: Item;
  asked_on: string;
  received_on: string | null;
}

export interface InformationRequests {
  requests: InformationRequest[];
}

export interface NewRequest {
  item: Item;
  asked_on: string;
  received_on?: string;
  person_id?: string;
}

const pathOf = (application: string): string =>
  `/v1/medicaid/applications/${encodeURIComponent(application)}/requests`;

export const getRequests = (application: string, token: string): Promise<InformationRequests> =>
  apiGet(pathOf(application), undefined, token);

export const recordRequest = (
  application: string,
  body: NewRequest,
  token: string,
): Promise<InformationRequests> => apiPost(pathOf(application), body, token);

export const recordReceived = (
  application: string,
  id: string,
  received_on: string,
  token: string,
): Promise<InformationRequests> =>
  apiPost(`${pathOf(application)}/${encodeURIComponent(id)}/received`, { received_on }, token);

/** It was recorded in error. Its history is kept. */
export const retractRequest = (
  application: string,
  id: string,
  token: string,
): Promise<InformationRequests> =>
  apiPost(`${pathOf(application)}/${encodeURIComponent(id)}/retraction`, {}, token);
