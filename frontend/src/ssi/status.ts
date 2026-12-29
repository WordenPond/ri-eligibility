/**
 * Citizenship or immigration status, as the Medicaid programs ask it (#43): of everyone applying
 * and nobody else (42 CFR 435.907(e)). Someone who isn't a citizen is also asked since when, which
 * a permanent resident's five years are counted from, and what can shorten them (8 U.S.C. 1613).
 */
import type { StatusSaid } from '../lib/ssiApplications';
import { CITIZENSHIP_STATUSES } from '../lib/snapApplications';
import type { YesNo } from '../intake/draft';

const CITIZENS: readonly string[] = ['us_citizen', 'us_national'];
const RESIDENT = 'lawful_permanent_resident';

export interface StatusDraft {
  citizenship_status: string;
  /** These may be left open. */
  status_since: string;
  prior_status: string;
  military_connection: YesNo;
}

export const emptyStatus = (): StatusDraft => ({
  citizenship_status: '',
  status_since: '',
  prior_status: '',
  military_connection: '',
});

export const isNoncitizen = (status: string) => !!status && !CITIZENS.includes(status);
export const isResident = (status: string) => status === RESIDENT;

/** What a permanent resident can have held before. */
export const PRIOR_STATUSES = CITIZENSHIP_STATUSES.filter((s) => isNoncitizen(s) && !isResident(s));

/** What was said, without an answer to a question that is no longer asked. */
export function statusRequest(said: StatusDraft): StatusSaid {
  const { citizenship_status, status_since, prior_status, military_connection } = said;
  if (!isNoncitizen(citizenship_status)) return { citizenship_status };
  return {
    citizenship_status,
    ...(status_since && { status_since }),
    ...(isResident(citizenship_status) && prior_status && { prior_status }),
    military_connection: military_connection === 'yes',
  };
}
