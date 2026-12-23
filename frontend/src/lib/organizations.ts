/** Typed client for organizations and who belongs to them (#20): the navigator and counselor
 * agencies whose members share the applications they save to finish later. Only account
 * administrators (`account:manage`) may use it; it holds no case data. */
import { apiGet, apiPatch, apiPost } from './api';

export interface Organization {
  id: string;
  code: string;
  name: string;
  active: boolean;
  deactivated_at: string | null;
  members: number;
}

export interface Member {
  id: string;
  subject: string;
  username: string | null;
  started_at: string;
  ended_at: string | null;
}

export interface KnownUser {
  subject: string;
  username: string | null;
  organization: { id: string; name: string } | null;
}

const ORGS = '/v1/organizations';
const org = (id: string) => `${ORGS}/${encodeURIComponent(id)}`;

export const listOrganizations = (token: string): Promise<{ organizations: Organization[] }> =>
  apiGet(ORGS, undefined, token);

export const createOrganization = (
  body: { code: string; name: string },
  token: string,
): Promise<Organization> => apiPost(ORGS, body, token);

export const renameOrganization = (
  id: string,
  name: string,
  token: string,
): Promise<Organization> => apiPatch(org(id), { name }, token);

export const deactivateOrganization = (id: string, token: string): Promise<Organization> =>
  apiPost(`${org(id)}/deactivate`, {}, token);

export const listMembers = (id: string, token: string): Promise<{ members: Member[] }> =>
  apiGet(`${org(id)}/members`, undefined, token);

/** Adds someone who has signed in. Refused as `already_member` while they belong anywhere; the
 * issue then names that organization, so the membership there can be ended first. */
export const addMember = (id: string, subject: string, token: string): Promise<Member> =>
  apiPost(`${org(id)}/members`, { subject }, token);

export const endMembership = (id: string, membership: string, token: string): Promise<Member> =>
  apiPost(`${org(id)}/members/${encodeURIComponent(membership)}/end`, {}, token);

export const findUsers = (q: string, token: string): Promise<{ users: KnownUser[] }> =>
  apiGet(`/v1/users?q=${encodeURIComponent(q)}`, undefined, token);
