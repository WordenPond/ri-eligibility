/** Typed client for the National Accuracy Clearinghouse (#37): docs/architecture/nac.md. */
import { apiGet, apiPost } from './api';
import type { Source } from './determinations';

export type NacEvent = 'application' | 'recertification' | 'member_add';
export type NacWaiting = 'ssn' | 'identity' | 'residency';
export type NacResolution = 'not_duplicate' | 'duplicate';

export interface NacMatch {
  match_id: string;
  /** The months the other State approved them for. */
  months: string[];
  /** The other State flagged them vulnerable: protect what is shared (7 CFR 272.18(c)(9)). */
  vulnerable: boolean;
  initiated_on: string;
  resolution: NacResolution | null;
  resolved_on: string | null;
  shared_on: string | null;
  /** The household was given the notice of match results. */
  notice_given_on: string | null;
}

export interface NacPerson {
  person_id: string;
  event: NacEvent;
  /** Null: not queried yet. */
  queried_on: string | null;
  /** What has to be verified before this person can be queried. */
  waiting_for: NacWaiting[];
  matches: NacMatch[];
}

export interface Nac {
  people: NacPerson[];
}

export const getNac = (applicationId: string, token: string): Promise<Nac> =>
  apiGet(`/v1/snap/applications/${encodeURIComponent(applicationId)}/nac`, undefined, token);

/** Queries the NAC about everyone who can be and hasn't been (7 CFR 272.18(c)(2)). */
export const queryNac = (applicationId: string, token: string): Promise<Nac> =>
  apiPost(`/v1/snap/applications/${encodeURIComponent(applicationId)}/nac/query`, {}, token);

/** How a match was resolved, shared with the other State at once (7 CFR 272.18(c)(3)(iv)). */
export const resolveNacMatch = (
  applicationId: string,
  personId: string,
  matchId: string,
  body: { resolution: NacResolution; resolved_on: string },
  token: string,
): Promise<Nac> =>
  apiPost(
    `/v1/snap/applications/${encodeURIComponent(applicationId)}/nac/people/` +
      `${encodeURIComponent(personId)}/matches/${encodeURIComponent(matchId)}/resolution`,
    body,
    token,
  );

export interface NacNotice {
  application_id: string;
  person_id: string;
  match_id: string;
  language: string;
  wording_version: number;
  /** Nobody has reviewed the wording yet. */
  draft: boolean;
  /** Recorded as given to the household; until then it is dated today. */
  given: boolean;
  dated: string;
  /** The last day to answer. */
  respond_by: string;
  addressee: string;
  title: string;
  disclaimers: string[];
  sections: {
    id: string;
    heading: string;
    passages: {
      text: string;
      items: string[];
      lines: { label: string; value: string }[];
      sources: Source[];
    }[];
  }[];
  contacts: { label: string; name: string | null; phone: string }[];
}

/** The notice of match results, in English or Spanish (7 CFR 272.18(c)(3)(iii)(A)). */
export const getNacNotice = (
  applicationId: string,
  personId: string,
  matchId: string,
  language: string,
  token: string,
): Promise<NacNotice> =>
  apiGet(
    `/v1/snap/applications/${encodeURIComponent(applicationId)}/nac/people/` +
      `${encodeURIComponent(personId)}/matches/${encodeURIComponent(matchId)}/notice` +
      `?language=${language}`,
    undefined,
    token,
  );

/** The household was given the notice of match results today: its days to answer start. */
export const recordNacNoticeGiven = (
  applicationId: string,
  personId: string,
  matchId: string,
  token: string,
): Promise<Nac> =>
  apiPost(
    `/v1/snap/applications/${encodeURIComponent(applicationId)}/nac/people/` +
      `${encodeURIComponent(personId)}/matches/${encodeURIComponent(matchId)}/notice/given`,
    {},
    token,
  );
