/** Sign-ins linked to people (#20): docs/architecture/account-links.md. A worker gives a code;
 * signed in, the person types it and sees their own records. What comes back holds names: read it
 * with usePrivateQuery. */
import { apiGet, apiPost } from './api';
import type { DeliveryMethod, Notice, NoticeKind } from './determinations';
import type { Case } from './people';

export type LinkKind = 'self' | 'representative';

export interface AccountLink {
  link_id: string;
  person_id: string;
  kind: LinkKind;
  /** The designation a representative acts under. */
  representative: string | null;
  issued_at: string;
  expires_at: string;
  linked: boolean;
  linked_at: string | null;
  ended_at: string | null;
}

/** The code exists only in this answer. */
export interface IssuedLink extends AccountLink {
  code: string;
}

export interface MyPerson {
  person_id: string;
  kind: LinkKind;
  given_name: string | null;
  family_name: string | null;
}

const url = (personId: string) => `/v1/people/${encodeURIComponent(personId)}/account-links`;

export const listLinks = (personId: string, token: string): Promise<{ links: AccountLink[] }> =>
  apiGet(url(personId), undefined, token);

export const issueLink = (
  personId: string,
  kind: LinkKind,
  representative: string | null,
  token: string,
): Promise<IssuedLink> => apiPost(url(personId), { kind, representative }, token);

export const endLink = (personId: string, linkId: string, token: string): Promise<AccountLink> =>
  apiPost(`${url(personId)}/${encodeURIComponent(linkId)}/end`, {}, token);

export const claimLink = (code: string, token: string): Promise<MyPerson> =>
  apiPost('/v1/me/account-links', { code }, token);

export const myPeople = (token: string): Promise<{ people: MyPerson[] }> =>
  apiGet('/v1/me/people', undefined, token);

export const myCase = (personId: string, token: string): Promise<Case> =>
  apiGet(`/v1/me/people/${encodeURIComponent(personId)}`, undefined, token);

/** A notice given about someone (#42): only notices recorded as given are listed. */
export interface MyNotice {
  notice_id: string;
  determination_id: string;
  program: string;
  kind: NoticeKind;
  language: string;
  method: DeliveryMethod;
  given_on: string;
  effective_on: string | null;
  /** The copy given to an authorized representative. */
  copy_for_representative: boolean;
  demo: boolean;
}

const mine = (personId: string) => `/v1/me/people/${encodeURIComponent(personId)}/notices`;

export const myNotices = (personId: string, token: string): Promise<{ notices: MyNotice[] }> =>
  apiGet(mine(personId), undefined, token);

/** The notice in the words and language it was given in. */
export const myNotice = (
  personId: string,
  noticeId: string,
  token: string,
): Promise<{ given: MyNotice; notice: Notice }> =>
  apiGet(`${mine(personId)}/${encodeURIComponent(noticeId)}`, undefined, token);
